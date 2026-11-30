FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
ARG LM_EVAL_REF=ad8737ae7fad24cf64e50fc7fc31397bff586b9e
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git jq \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.8.0 \
    && pip install --no-cache-dir "lm-eval[api] @ git+https://github.com/EleutherAI/lm-evaluation-harness.git@$LM_EVAL_REF"
USER 1000:1000
