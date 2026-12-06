FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1

FROM base AS sandbox
RUN apt-get update \
    && apt-get install -y --no-install-recommends poppler-utils unzip \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir numpy openpyxl pandas pillow python-docx sympy
USER 1000:1000

FROM base AS runner
WORKDIR /app
ARG HELM_VERSION=v3.19.0
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && cd /tmp \
    && archive="helm-$HELM_VERSION-linux-amd64.tar.gz" \
    && curl --fail --location --retry 3 --remote-name "https://get.helm.sh/$archive" \
    && curl --fail --location --retry 3 --remote-name "https://get.helm.sh/$archive.sha256" \
    && printf '%s  %s\n' "$(cat "$archive.sha256")" "$archive" | sha256sum --check - \
    && tar -xzf "$archive" -C /usr/local/bin --strip-components=1 linux-amd64/helm \
    && rm "$archive" "$archive.sha256"
RUN pip install --no-cache-dir 'inspect-ai==0.3.278' 'inspect-evals[gaia]==0.26.0' \
        'inspect-k8s-sandbox==0.14.0' 'openai==3.4.0' 'agent-client-protocol==0.12.1'
COPY runner.py /app/
COPY sandbox /app/sandbox
RUN LLAMA_SERVER_API_KEY=local python - <<'PY'
import json
from tempfile import TemporaryDirectory

import httpx2
from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.model import ChatMessageSystem, ChatMessageUser

from runner import LlamaChatClient

async def respond(request):
    messages = json.loads(await request.aread())["messages"]
    assert [message["role"] for message in messages] == ["system", "user"]
    assert messages[0]["content"] == "First instruction.\n\nSecond instruction."
    if messages[1]["content"] == "overflow":
        return httpx2.Response(400, json={"error": {
            "code": 400,
            "type": "exceed_context_size_error",
            "message": "Request exceeds the available context size.",
        }})
    return httpx2.Response(200, json={
        "id": "build-check",
        "object": "chat.completion",
        "created": 0,
        "model": "build-check",
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": "ok"},
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    })

client = LlamaChatClient(transport=httpx2.MockTransport(respond))
with TemporaryDirectory() as log_dir:
    task = Task(dataset=[Sample(id=message, input=[
        ChatMessageSystem(content="First instruction."),
        ChatMessageSystem(content="Second instruction."),
        ChatMessageUser(content=message),
    ], target="ok") for message in ("ping", "overflow")])
    logs = eval(
        task, model="openai-api/llama-server/build-check", model_base_url="http://127.0.0.1:8080/v1",
        model_args={"emulate_tools": True, "http_client": client}, display="none",
        log_dir=log_dir, fail_on_error=True, max_retries=0, timeout=5,
    )
    assert logs[0].status == "success"
    reasons = {sample.id: sample.output.stop_reason for sample in logs[0].samples}
    assert reasons == {"ping": "stop", "overflow": "model_length"}, reasons
PY
USER 1000:1000
