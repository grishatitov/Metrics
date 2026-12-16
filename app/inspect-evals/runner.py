import asyncio
import json
import os
from pathlib import Path
from urllib.request import urlopen

import httpx
import httpx2
from inspect_ai import eval
from inspect_ai.agent import as_solver, react
from inspect_ai.scorer import CORRECT
from inspect_ai.solver import Generate, Solver, TaskState, solver
from inspect_ai.tool import ToolError, bash, python, tool
from inspect_ai.util import SandboxEnvironmentSpec
from inspect_evals.gaia import gaia
from inspect_evals.humaneval import humaneval
from k8s_sandbox import K8sSandboxEnvironmentConfig

OUTPUT = Path("/output")
GAIA_SCORER = "gaia_scorer"


class LlamaChatClient(httpx2.AsyncClient):
    async def send(self, request, **kwargs):
        chat = request.method == "POST" and request.url.path.endswith("/chat/completions")
        if chat:
            payload = json.loads(await request.aread())
            messages = payload["messages"]
            system = [message for message in messages if message["role"] == "system"]
            if system and system != messages[:1]:
                # Qwen's chat template accepts only one system message at the start.
                content = [message["content"] for message in system]
                if all(isinstance(part, str) for part in content):
                    merged = "\n\n".join(content)
                else:
                    merged = [
                        block
                        for part in content
                        for block in ([{"type": "text", "text": part}] if isinstance(part, str) else part)
                    ]
                payload["messages"] = [
                    {"role": "system", "content": merged},
                    *(message for message in messages if message["role"] != "system"),
                ]
                headers = request.headers.copy()
                headers.pop("Content-Length", None)
                request = httpx2.Request(
                    request.method, request.url, json=payload, headers=headers, extensions=request.extensions,
                )
        response = await super().send(request, **kwargs)
        if not chat or response.status_code != 400:
            return response

        try:
            body = json.loads(await response.aread())
        except ValueError:
            return response
        error = body.get("error") if isinstance(body, dict) else None
        if not isinstance(error, dict) or error.get("type") != "exceed_context_size_error":
            return response

        # Inspect recognises this code and lets ReAct trim the conversation.
        error["code"] = "context_length_exceeded"
        headers = response.headers.copy()
        for name in ("Content-Length", "Content-Encoding", "Transfer-Encoding"):
            headers.pop(name, None)
        return httpx2.Response(400, json=body, headers=headers, request=request)


@tool
def searxng_search():
    async def execute(query: str) -> str:
        """Search the web and return titles, links, and short excerpts.

        Args:
            query: Keywords or a question to search for.
        """
        query = query.strip()
        if not query or len(query) > 512:
            raise ToolError("Use a search query between 1 and 512 characters.")
        url = os.environ["SEARXNG_URL"].rstrip("/") + "/search"
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.get(url, params={"q": query, "format": "json"})
                response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ToolError("SearXNG could not complete the search.") from error
        results = [
            f"{row['title']}\n{row['url']}\n{str(row.get('content') or '')[:600]}"
            for row in data.get("results", [])[:5]
            if row.get("title") and row.get("url")
        ]
        return "\n\n".join(results) or "No search results found."

    return execute


@solver
def gaia_watchdog(delegate: Solver, timeout_seconds: float) -> Solver:
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        print(f"GAIA — начало задачи {state.sample_id}", flush=True)
        deadline = asyncio.timeout(timeout_seconds)
        try:
            async with deadline:
                result = await delegate(state, generate)
        except TimeoutError:
            if not deadline.expired():
                raise
        if deadline.expired():
            raise RuntimeError(f"GAIA — задача {state.sample_id} превысила {timeout_seconds} с")
        print(f"GAIA — решение задачи {state.sample_id} завершено", flush=True)
        return result

    return solve


def save_json(name, value):
    temporary = OUTPUT / (name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(OUTPUT / name)


def inspect_summary(log, metric):
    if log is None or log.status != "success" or log.results is None:
        raise RuntimeError("Inspect завершился без итоговых оценок. См. каталог inspect.")
    results = log.results.model_dump(mode="json", include={"total_samples", "completed_samples", "scores"})
    if metric == "gaia-validation":
        samples = log.samples or []
        scored = [
            sample.scores[GAIA_SCORER]
            for sample in samples
            if sample.error is None and sample.scores and GAIA_SCORER in sample.scores
        ]
        total = results["total_samples"]
        if not total:
            raise RuntimeError("В прогоне GAIA нет задач для оценки.")
        results["failed_samples"] = sum(sample.error is not None for sample in samples)
        results["scored_samples"] = len(scored)
        gaia_score = next((score for score in results["scores"] if score["name"] == GAIA_SCORER), None)
        if gaia_score is None:
            gaia_score = {"name": GAIA_SCORER, "metrics": {}}
            results["scores"].append(gaia_score)
        accuracy = gaia_score["metrics"].setdefault("accuracy", {"name": "accuracy"})
        accuracy["value"] = sum(score.value == CORRECT for score in scored) / total
    return {"results": results}


def main():
    metric = os.environ["METRIC"]
    limit = int(os.environ["LIMIT"]) if os.environ.get("LIMIT") else None
    llama_url = os.environ["LLAMA_URL"].rstrip("/")
    with urlopen(llama_url + "/v1/models", timeout=30) as response:
        model = json.load(response)["data"][0]
    save_json("run.json", {"metric": metric, "limit": limit, "model": model})

    sandbox = SandboxEnvironmentSpec("k8s", K8sSandboxEnvironmentConfig(chart="/app/sandbox", values=None))
    if metric == "gaia-validation":
        sample_timeout = int(os.environ["GAIA_SAMPLE_TIMEOUT_SECONDS"])
        agent = react(tools=[bash(timeout=30), python(timeout=30), searxng_search()], truncation="auto")
        task = gaia(split="validation", solver=gaia_watchdog(as_solver(agent), sample_timeout), sandbox=sandbox)
        protocol = {
            "protocol": "gaia-validation-searxng",
            "sample_timeout_seconds": sample_timeout,
            "sample_retries": 1,
        }
        options = {
            "model_args": {"emulate_tools": True, "http_client": LlamaChatClient()},
            "temperature": 0,
            "message_limit": 30,
            "max_tool_output": 2400,
            "max_retries": 2,
            "timeout": 180,
            "retry_on_error": protocol["sample_retries"],
            "fail_on_error": False,
            "score_on_error": False,
        }
    elif metric == "human-eval":
        task = humaneval()
        protocol = {"protocol": "human-eval-inspect"}
        options = {"fail_on_error": True}
    else:
        raise ValueError(f"Неизвестная задача Inspect Evals: {metric}")

    if temperature := os.environ.get("METRICS_TEMPERATURE"):
        options["temperature"] = float(temperature)
    os.environ["LLAMA_SERVER_API_KEY"] = "local"
    save_json("protocol.json", {**protocol, "eligible": len(task.dataset)})
    logs = eval(
        task, model=f"openai-api/llama-server/{model['id']}", model_base_url=llama_url + "/v1",
        sandbox=sandbox, limit=limit, log_dir=str(OUTPUT / "inspect"), log_format="eval",
        max_tokens=1024, max_samples=1, max_connections=1, **options,
    )
    save_json("inspect-summary.json", inspect_summary(logs[0] if logs else None, metric))


if __name__ == "__main__":
    main()
