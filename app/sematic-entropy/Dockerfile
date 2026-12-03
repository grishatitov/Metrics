FROM python:3.12-slim AS authors
ADD https://zenodo.org/records/10964366/files/jlko/semantic_uncertainty-v.1.0.0.zip?download=1 /tmp/semantic-uncertainty.zip
COPY build_author_module.py /tmp/
RUN python /tmp/build_author_module.py

FROM python:3.12-slim
ARG TORCH_VARIANT=cpu
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN pip install --no-cache-dir --index-url "https://download.pytorch.org/whl/$TORCH_VARIANT" "torch==2.8.0+$TORCH_VARIANT" \
    && pip install --no-cache-dir 'datasets==4.4.1' 'transformers==5.18.0' numpy sentencepiece protobuf
COPY --from=authors /opt/semantic-uncertainty/ /app/
COPY method_runtime.py runner.py /app/
RUN python -c 'import runner; from author_entropy import cluster_assignment_entropy; assert cluster_assignment_entropy([0, 0]) == 0'
USER 1000:1000
