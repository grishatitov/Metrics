import json
import os
from pathlib import Path
from urllib.request import urlopen

import httpx
import httpx2
from inspect_ai import eval
from inspect_ai.agent import react
from inspect_ai.tool import ToolError, bash, python, tool
from inspect_ai.util import SandboxEnvironmentSpec
from inspect_evals.gaia import gaia
from inspect_evals.humaneval import humaneval
from k8s_sandbox import K8sSandboxEnvironmentConfig

OUTPUT = Path("/output")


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


def save_json(name, value):
    temporary = OUTPUT / (name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(OUTPUT / name)


def main():
    metric = os.environ["METRIC"]
    limit = int(os.environ["LIMIT"]) if os.environ.get("LIMIT") else None
    llama_url = os.environ["LLAMA_URL"].rstrip("/")
    with urlopen(llama_url + "/v1/models", timeout=30) as response:
        model = json.load(response)["data"][0]
    save_json("run.json", {"metric": metric, "limit": limit, "model": model})

    sandbox = SandboxEnvironmentSpec("k8s", K8sSandboxEnvironmentConfig(chart="/app/sandbox", values=None))
    if metric == "gaia-validation":
        agent = react(tools=[bash(timeout=30), python(timeout=30), searxng_search()], truncation="auto")
        task = gaia(split="validation", solver=agent, sandbox=sandbox)
        protocol = "gaia-validation-searxng"
        options = {
            "model_args": {"emulate_tools": True, "http_client": LlamaChatClient()},
            "temperature": 0,
            "message_limit": 30,
            "max_tool_output": 2400,
            "max_retries": 2,
            "timeout": 180,
        }
    elif metric == "human-eval":
        task = humaneval()
        protocol = "human-eval-inspect"
        options = {}
    else:
        raise ValueError(f"Неизвестная задача Inspect Evals: {metric}")

    if temperature := os.environ.get("METRICS_TEMPERATURE"):
        options["temperature"] = float(temperature)
    os.environ["LLAMA_SERVER_API_KEY"] = "local"
    save_json("protocol.json", {"protocol": protocol, "eligible": len(task.dataset)})
    logs = eval(
        task, model=f"openai-api/llama-server/{model['id']}", model_base_url=llama_url + "/v1",
        sandbox=sandbox, limit=limit, log_dir=str(OUTPUT / "inspect"), log_format="eval",
        max_tokens=1024, max_samples=1, max_connections=1, fail_on_error=True, **options,
    )
    if not logs or logs[0].status != "success" or logs[0].results is None:
        raise RuntimeError("Inspect завершился без итоговых оценок. См. каталог inspect.")
    save_json("inspect-summary.json", {
        "results": logs[0].results.model_dump(mode="json", include={"total_samples", "completed_samples", "scores"}),
    })


if __name__ == "__main__":
    main()
