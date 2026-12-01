FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN pip install --no-cache-dir 'inspect-ai==0.3.278' 'openai==3.4.0' 'agent-client-protocol==0.12.1'
COPY runner.py arc_agi.py /app/
RUN LLAMA_SERVER_API_KEY=local python - <<'PY'
from tempfile import TemporaryDirectory

from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.model import ModelOutput, get_model

import runner

get_model("openai-api/llama-server/build-check", base_url="http://127.0.0.1:8080/v1")
mock_model = get_model("mockllm/model", custom_outputs=[ModelOutput.from_content("mockllm/model", "ok")])
with TemporaryDirectory() as log_dir:
    task = Task(dataset=[Sample(input="ping", target="ok")])
    logs = eval(task, model=mock_model, display="none", log_dir=log_dir, fail_on_error=True)
    assert logs[0].status == "success"
PY
RUN python -c 'from urllib.request import urlretrieve; urlretrieve("https://github.com/fchollet/ARC-AGI/archive/refs/tags/v1.0.2.tar.gz", "/tmp/arc-agi.tar.gz")' \
    && mkdir /app/arc-agi-data \
    && tar -xzf /tmp/arc-agi.tar.gz -C /app/arc-agi-data --strip-components=1 \
        ARC-AGI-1.0.2/data/evaluation ARC-AGI-1.0.2/LICENSE \
    && rm /tmp/arc-agi.tar.gz \
    && python -c 'from arc_agi import arc_agi; assert len(arc_agi().dataset) == 400'
USER 1000:1000
