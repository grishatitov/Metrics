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
import asyncio
import json
from collections import Counter
from tempfile import TemporaryDirectory

import httpx2
from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.model import ChatMessageSystem, ChatMessageUser, ModelOutput
from inspect_ai.scorer import CORRECT, INCORRECT, Score, accuracy, scorer
from inspect_ai.solver import solver

from runner import LlamaChatClient, gaia_watchdog, inspect_summary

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

attempts = Counter()


@scorer(metrics=[accuracy()])
def gaia_scorer():
    async def score(state, target):
        return Score(value=CORRECT if state.output.completion == target.text else INCORRECT)

    return score


@solver
def stalled_sample():
    async def solve(state, generate):
        attempts[state.sample_id] += 1
        if state.sample_id == "blocked" or (state.sample_id == "recoverable" and attempts[state.sample_id] == 1):
            await asyncio.Event().wait()
        state.output = ModelOutput.from_content(str(state.model), "ok")
        return state

    return solve

with TemporaryDirectory() as log_dir:
    task = Task(
        dataset=[
            Sample(id="recoverable", input="recoverable", target="ok"),
            Sample(id="blocked", input="blocked", target="ok"),
            Sample(id="next", input="next", target="wrong"),
        ],
        solver=gaia_watchdog(stalled_sample(), 0.1),
        scorer=gaia_scorer(),
    )
    log = eval(task, model="mockllm/model", display="none", log_dir=log_dir, max_samples=1,
               retry_on_error=1, fail_on_error=False, score_on_error=False)[0]
    samples = {sample.id: sample for sample in log.samples}
    assert log.status == "success"
    assert attempts == {"recoverable": 2, "blocked": 2, "next": 1}, attempts
    assert samples["blocked"].error and not samples["blocked"].scores
    assert "blocked" in samples["blocked"].error.message
    assert samples["recoverable"].scores and samples["next"].scores
    results = inspect_summary(log, "gaia-validation")["results"]
    assert results["total_samples"] == 3 and results["scored_samples"] == 2 and results["failed_samples"] == 1
    assert results["scores"][0]["metrics"]["accuracy"]["value"] == 1 / 3
PY
USER 1000:1000
