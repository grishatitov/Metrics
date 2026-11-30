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
        'inspect-k8s-sandbox==0.14.0'
COPY runner.py /app/
COPY sandbox /app/sandbox
RUN python -c 'import runner'
USER 1000:1000
