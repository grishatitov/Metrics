FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN pip install --no-cache-dir 'inspect-ai==0.3.278' 'openai==3.4.0' 'agent-client-protocol==0.12.1'
COPY runner.py arc_agi.py /app/
RUN LLAMA_SERVER_API_KEY=local python - <<'PY'
import json
from tempfile import TemporaryDirectory

import httpx2
from inspect_ai import Task, eval
from inspect_ai.dataset import Sample

from arc_agi import solve_grids, exact_grids
from runner import LlamaContextClient

async def respond(request):
    prompt = json.loads(await request.aread())["messages"][-1]["content"]
    if 'Test input: ["999"]' in prompt:
        return httpx2.Response(400, json={"error": {
            "code": 400,
            "type": "exceed_context_size_error",
            "message": "request (8467 tokens) exceeds the available context size (8192 tokens)",
            "n_prompt_tokens": 8467,
            "n_ctx": 8192,
        }})
    return httpx2.Response(200, json={
        "id": "build-check", "object": "chat.completion", "created": 0, "model": "build-check",
        "choices": [{
            "index": 0, "message": {"role": "assistant", "content": '["7"]'}, "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13},
    })

client = LlamaContextClient(transport=httpx2.MockTransport(respond))
with TemporaryDirectory() as log_dir:
    task = Task(
        dataset=[Sample(id=row, input=json.dumps({"demonstrations": [], "test_inputs": [[row]]}),
                        target='[["7"]]') for row in ("1", "999", "2")],
        solver=solve_grids(), scorer=exact_grids(),
    )
    log = eval(task, model="openai-api/llama-server/build-check", model_base_url="http://127.0.0.1:8080/v1",
               model_args={"http_client": client}, display="none", log_dir=log_dir,
               fail_on_error=True, max_samples=1, max_retries=0)[0]
    assert log.status == "success" and log.results.total_samples == 3
    assert log.results.scores[0].metrics["accuracy"].value == 2 / 3
    overflow = next(sample for sample in log.samples if sample.id == "999")
    assert json.loads(overflow.output.completion) == [[None, None, None]]
PY
RUN python -c 'from urllib.request import urlretrieve; urlretrieve("https://github.com/fchollet/ARC-AGI/archive/refs/tags/v1.0.2.tar.gz", "/tmp/arc-agi.tar.gz")' \
    && mkdir /app/arc-agi-data \
    && tar -xzf /tmp/arc-agi.tar.gz -C /app/arc-agi-data --strip-components=1 \
        ARC-AGI-1.0.2/data/evaluation ARC-AGI-1.0.2/LICENSE \
    && rm /tmp/arc-agi.tar.gz \
    && python -c 'from arc_agi import arc_agi; assert len(arc_agi().dataset) == 400'
USER 1000:1000
