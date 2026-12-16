import json
import os
from pathlib import Path
from urllib.request import urlopen

import httpx2
from inspect_ai import eval

from arc_agi import ARC_DATASET, ARC_PROTOCOL, ARC_TRIALS, arc_agi


OUTPUT = Path("/output")


class LlamaContextClient(httpx2.AsyncClient):
    async def send(self, request, **kwargs):
        response = await super().send(request, **kwargs)
        if response.status_code != 400 or not request.url.path.endswith("/chat/completions"):
            return response
        try:
            body = json.loads(await response.aread())
        except ValueError:
            return response
        error = body.get("error") if isinstance(body, dict) else None
        if not isinstance(error, dict) or error.get("type") != "exceed_context_size_error":
            return response

        # Report llama.cpp context overflow using the code Inspect expects.
        error["code"] = "context_length_exceeded"
        headers = response.headers.copy()
        for name in ("Content-Length", "Content-Encoding", "Transfer-Encoding"):
            headers.pop(name, None)
        return httpx2.Response(400, json=body, headers=headers, request=request)


def save_json(name, value):
    temporary = OUTPUT / (name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(OUTPUT / name)


def main():
    limit = int(os.environ["LIMIT"]) if os.environ.get("LIMIT") else None
    llama_url = os.environ["LLAMA_URL"].rstrip("/")
    with urlopen(llama_url + "/v1/models", timeout=30) as response:
        model = json.load(response)["data"][0]
    save_json("run.json", {"metric": "arc-agi", "limit": limit, "model": model})

    task = arc_agi()
    save_json("protocol.json", {
        "protocol": ARC_PROTOCOL,
        "eligible": len(task.dataset),
        "dataset": ARC_DATASET,
        "trials_per_input": ARC_TRIALS,
        "split": "public-evaluation",
        "scoring": "all-test-grids-exact",
    })
    os.environ["LLAMA_SERVER_API_KEY"] = "local"
    logs = eval(
        task, model=f"openai-api/llama-server/{model['id']}", model_base_url=llama_url + "/v1",
        model_args={"http_client": LlamaContextClient()},
        limit=limit, log_dir=str(OUTPUT / "inspect"), log_format="eval",
        max_tokens=1024, max_samples=1, max_connections=1, fail_on_error=True,
    )
    if not logs or logs[0].status != "success" or logs[0].results is None:
        raise RuntimeError("Прогон ARC-AGI завершился без итоговых оценок. См. каталог inspect.")
    save_json("inspect-summary.json", {
        "results": logs[0].results.model_dump(mode="json", include={"total_samples", "completed_samples", "scores"}),
    })


if __name__ == "__main__":
    main()
