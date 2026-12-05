FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
ARG LM_EVAL_REF=ad8737ae7fad24cf64e50fc7fc31397bff586b9e
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git jq \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.8.0 \
    && pip install --no-cache-dir "lm-eval[api] @ git+https://github.com/EleutherAI/lm-evaluation-harness.git@$LM_EVAL_REF"

# Forward the requested temperature for loglikelihood and generation.
RUN python - <<'PY'
from importlib.metadata import distribution

path = distribution("lm-eval").locate_file("lm_eval/models/gguf.py")
source = path.read_text(encoding="utf-8")
before = '            "temperature": 0,\n            "max_tokens": 1,'
after = '            "temperature": self.temperature,\n            "max_tokens": 1,'
if source.count(before) != 1:
    raise SystemExit("GGUF loglikelihood request has changed; review its temperature setting")
path.write_text(source.replace(before, after), encoding="utf-8")
PY
USER 1000:1000
