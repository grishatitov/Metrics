FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN pip install --no-cache-dir 'inspect-ai==0.3.278'
COPY runner.py arc_agi.py /app/
RUN python -c 'from urllib.request import urlretrieve; urlretrieve("https://github.com/fchollet/ARC-AGI/archive/refs/tags/v1.0.2.tar.gz", "/tmp/arc-agi.tar.gz")' \
    && mkdir /app/arc-agi-data \
    && tar -xzf /tmp/arc-agi.tar.gz -C /app/arc-agi-data --strip-components=1 \
        ARC-AGI-1.0.2/data/evaluation ARC-AGI-1.0.2/LICENSE \
    && rm /tmp/arc-agi.tar.gz \
    && python -c 'from arc_agi import arc_agi; import runner; assert len(arc_agi().dataset) == 400'
USER 1000:1000
