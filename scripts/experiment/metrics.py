import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode

from .cluster import command, kube

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "k8s/logs/files"))
from metrics_exporter import METHODS as METHODS
from metrics_exporter import experiment_evaluation as experiment_evaluation
from metrics_exporter import experiment_score as experiment_score

RESULTS = Path("volumes/app/results")
SCRAPE_GRACE = 35
PROMETHEUS = "/api/v1/namespaces/logs/services/logs-prometheus:9090/proxy/api/v1"


def prometheus(endpoint, **parameters):
    reply = json.loads(kube("get", "--raw", f"{PROMETHEUS}/{endpoint}?{urlencode(parameters)}"))
    if reply.get("status") != "success":
        raise RuntimeError(f"Prometheus: {reply.get('error', 'ошибка запроса')}")
    return reply


def collect_resources(record):
    start, end = record["started_at"], record["ended_at"]
    pod = f'namespace="app",pod=~"{record["job"]}-[a-z0-9]+"'
    resource = 'metrics_path="/metrics/resource"'
    queries = {}
    counters = {
        "input_tokens": 'llamacpp:prompt_tokens_total{namespace="llm"}',
        "generated_tokens": 'llamacpp:tokens_predicted_total{namespace="llm"}',
    }
    for group, selector in (("job", pod), ("llama", 'namespace="llm"'),
                            ("sandbox", 'namespace="app-sandbox"')):
        cpu = f'pod_cpu_usage_seconds_total{{{resource},{selector}}}'
        counters[f"{group}_cpu_seconds"] = cpu
        queries[f"{group}_cpu_cores"] = f"sum(rate({cpu}[1m]))"
        queries[f"{group}_ram_bytes"] = f'sum(pod_memory_working_set_bytes{{{resource},{selector}}})'
    queries.update({
        "gpu_vram_bytes": "max(metrics_gpu_memory_used_bytes)",
        "gpu_utilization_percent": "max(metrics_gpu_utilization_percent)",
        "gpu_temperature_celsius": "max(metrics_gpu_temperature_celsius)",
        "gpu_power_watts": "sum(metrics_gpu_power_watts)",
        "input_tokens_per_second": 'sum(llamacpp:prompt_tokens_seconds{namespace="llm"})',
        "generated_tokens_per_second": 'sum(llamacpp:predicted_tokens_seconds{namespace="llm"})',
        "llama_requests": 'sum(llamacpp:requests_processing{namespace="llm"})',
        "llama_queued_requests": 'sum(llamacpp:requests_deferred{namespace="llm"})',
        "draft_tokens_per_second": 'sum(rate(llamacpp:spec_decode_num_draft_tokens_total{namespace="llm"}[1m]))',
        "accepted_draft_tokens_per_second": 'sum(rate(llamacpp:spec_decode_num_accepted_tokens_total{namespace="llm"}[1m]))',
        "network_rx_bytes_per_second": 'sum(rate(node_network_receive_bytes_total{device=~"eth.*|en.*"}[1m]))',
        "network_tx_bytes_per_second": 'sum(rate(node_network_transmit_bytes_total{device=~"eth.*|en.*"}[1m]))',
        "ssd_read_bytes_per_second": 'sum(rate(node_disk_read_bytes_total{device=~"sd[a-z]+|vd[a-z]+|nvme[0-9]+n[0-9]+"}[1m]))',
        "ssd_write_bytes_per_second": 'sum(rate(node_disk_written_bytes_total{device=~"sd[a-z]+|vd[a-z]+|nvme[0-9]+n[0-9]+"}[1m]))',
        "cache_bytes": 'max(metrics_volume_size_bytes{path="app/cache"})',
    })
    # Include the first scrape after completion before the next method uses llama.cpp.
    sample_end = end + SCRAPE_GRACE
    time.sleep(max(0, sample_end - time.time()))
    window = max(1, math.ceil(sample_end - start))
    step = max(15, math.ceil((sample_end - start) / 4000))
    counter_queries = {name: f"sum(increase({query}[{window}s]))" for name, query in counters.items()}
    for name in ("input_tokens", "generated_tokens"):
        counter = counters[name]
        # A scrape immediately before the job supplies a baseline even for short jobs.
        delta = f"sum(({counter} @ {sample_end:.3f} - {counter} @ {start:.3f}) >= 0)"
        counter_queries[name] = f"{delta} or {counter_queries[name]}"

    def run_query(item):
        name, query = item
        if name in counter_queries:
            return name, prometheus("query", query=query, time=sample_end)
        return name, prometheus("query_range", query=query, start=start, end=sample_end, step=step)

    with ThreadPoolExecutor(max_workers=4) as pool:
        readings = dict(pool.map(run_query, (queries | counter_queries).items()))
    summary = {"duration_seconds": round(end - start, 3)}
    for name, response in readings.items():
        points = [float(point[1]) for row in response["data"]["result"]
                  for point in (row["values"] if "values" in row else [row["value"]])
                  if math.isfinite(float(point[1]))]
        if points:
            summary[name if name in counters else f"peak_{name}"] = max(points)
    if (RESULTS / record["job"]).is_dir():
        size = command("du", "-sB1", "--", str(RESULTS / record["job"]), capture=True)
        summary["results_disk_bytes"] = int(size.split()[0])

    return summary, {"range_queries": queries, "counters": counter_queries, "responses": readings}
