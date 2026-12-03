FROM python:3.12-slim
ARG TORCH_VARIANT=cpu
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN pip install --no-cache-dir --index-url "https://download.pytorch.org/whl/$TORCH_VARIANT" "torch==2.8.0+$TORCH_VARIANT" \
    && pip install --no-cache-dir 'datasets==4.4.1' 'transformers==5.18.0' 'scikit-learn==1.7.2'
COPY method_runtime.py runner.py /app/
RUN python -c 'import runner'
USER 1000:1000
