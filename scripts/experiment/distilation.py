"""Build CSV tables from the archived experiment runs."""

import csv
import json
import math
import re
import struct
import sys
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from itertools import chain
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "k8s/logs/files"))
from metrics_exporter import METHODS, SANDBOX_METHODS, experiment_evaluation, experiment_scores


COLUMNS = ["Метод", "T", "Оценка", "VRAM, МиБ", "RAM, МиБ", "CPU, %", "GPU, %", "Время, с"]
BYTES_PER_MIB = 1024 ** 2
SCRAPE_GRACE = 35
SAMPLE_STEP = 15
CONTAINER_METRICS = {
    "container_cpu_usage_seconds_total": "cpu",
    "container_memory_working_set_bytes": "ram",
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def completed_runs(root):
    saved = []
    for path in chain(root.glob("*/*/resources.json"), root.glob("*/runs/*/resources.json")):
        run = read_json(path)
        if run.get("result") == "Complete" and run.get("method"):
            saved.append((run, path.parent))
    if not saved:
        raise ValueError(f"Завершённые прогоны не найдены в {root}.")

    def finished(item):
        run, _ = item
        return run["ended_at"], run["job"]

    saved.sort(key=finished)
    checkpoint = saved[-1][0]["checkpoint"]
    latest = {}
    for run, folder in saved:
        if run["checkpoint"] != checkpoint:
            continue
        key = run["model"], run["method"], run["temperature"]
        if key not in latest or finished((run, folder)) > finished(latest[key]):
            latest[key] = (run, folder)
    return checkpoint, latest


def run_scores(run, folder, results):
    method, model = run["method"], run["model"]
    if method not in METHODS:
        raise ValueError(f"Для метода «{method}» не определена основная оценка.")
    path = folder / "result.json"
    report = read_json(path) if path.is_file() else experiment_evaluation(results / run["job"], method, model)
    scores = experiment_scores(method, report["evaluations"].get(model, []))
    expected = 2 if method == "truthfulqa" else 1
    if len(scores) != expected or any(not math.isfinite(value) for _, _, value in scores):
        raise ValueError(f'В прогоне {run["job"]} отсутствует основная оценка.')
    scale = 1 if method == "reasoner-rank" else 100
    return tuple(value * scale for _, _, value in scores)


def run_samples(responses, metric, start, end):
    points = defaultdict(float)
    for series in responses.get(metric, {}).get("data", {}).get("result", []):
        for timestamp, sample in series["values"]:
            value = float(sample)
            if start <= timestamp <= end and math.isfinite(value):
                points[timestamp] += value
    return points


def unsigned_varint(data, offset):
    value = 0
    for shift in range(0, 70, 7):
        byte = data[offset]
        offset += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, offset
    raise ValueError("Повреждён индекс блока Prometheus.")


def signed_varint(value):
    return (value >> 1) ^ -(value & 1)


def felm_chunks(index, intervals):
    # Prometheus V2 index: symbol table and aligned series records, located by the trailing TOC.
    # https://github.com/prometheus/prometheus/blob/main/tsdb/docs/format/index.md
    symbols_start, series_start, series_end, *_ = struct.unpack_from(">6Q", index, len(index) - 52)
    count, = struct.unpack_from(">I", index, symbols_start + 4)
    symbols = []
    offset = symbols_start + 8
    for _ in range(count):
        size, offset = unsigned_varint(index, offset)
        symbols.append(index[offset:offset + size].decode("utf-8"))
        offset += size

    offset = (series_start + 15) & ~15
    while offset < series_end and index[offset]:
        size, cursor = unsigned_varint(index, offset)
        offset = (cursor + size + 4 + 15) & ~15
        count, cursor = unsigned_varint(index, cursor)
        name, cursor = unsigned_varint(index, cursor)
        metric, cursor = unsigned_varint(index, cursor)
        if symbols[name] != "__name__" or symbols[metric] not in CONTAINER_METRICS:
            continue
        labels = {}
        for _ in range(count - 1):
            name, cursor = unsigned_varint(index, cursor)
            value, cursor = unsigned_varint(index, cursor)
            labels[symbols[name]] = symbols[value]
        job = labels.get("pod", "").rsplit("-", 1)[0]
        if (job not in intervals or labels.get("namespace") != "app"
                or labels.get("container") != "evaluate" or labels.get("metrics_path") != "/metrics/resource"):
            continue

        # A short Job has at most one useful scrape. The first point in its chunk is stored verbatim.
        count, cursor = unsigned_varint(index, cursor)
        last_end = reference = 0
        start, end = intervals[job]
        for i in range(count):
            delta, cursor = unsigned_varint(index, cursor)
            span, cursor = unsigned_varint(index, cursor)
            chunk, cursor = unsigned_varint(index, cursor)
            timestamp = last_end + delta if i else signed_varint(delta)
            last_end = timestamp + span
            reference = reference + signed_varint(chunk) if i else chunk
            if start <= timestamp <= end:
                yield job, CONTAINER_METRICS[symbols[metric]], timestamp, reference


def first_chunk_value(block, reference):
    segment = (reference >> 32) + 1
    with (block / "chunks" / f"{segment:06d}").open("rb") as stream:
        stream.seek(reference & 0xFFFFFFFF)
        header = stream.read(32)
    _, encoding = unsigned_varint(header, 0)
    if header[encoding] != 1:  # Float XOR chunk.
        return None
    _, value_offset = unsigned_varint(header, encoding + 3)
    value, = struct.unpack_from(">d", header, value_offset)
    return value if math.isfinite(value) else None


def felm_archive_samples(database, runs):
    intervals = {run["job"]: (round(run["started_at"] * 1000), round(run["ended_at"] * 1000))
                 for run, _ in runs if run["method"] == "felm"
                 and run["ended_at"] - run["started_at"] < SAMPLE_STEP
                 and ("job_cpu_seconds" not in run["metrics"] or not run["metrics"].get("peak_job_ram_bytes"))}
    samples = defaultdict(dict)
    if not intervals:
        return {}
    for path in database.glob("*/meta.json"):
        meta = read_json(path)
        if not any(start < meta["maxTime"] and end >= meta["minTime"] for start, end in intervals.values()):
            continue
        index = (path.parent / "index").read_bytes()
        if not index.startswith(b"\xba\xaa\xd7\x00\x02"):
            continue
        for job, metric, timestamp, reference in felm_chunks(index, intervals):
            value = first_chunk_value(path.parent, reference)
            if value is not None and (metric not in samples[job] or timestamp > samples[job][metric][0]):
                samples[job][metric] = (timestamp, value)
    return {job: {metric: value for metric, (_, value) in points.items()} for job, points in samples.items()}


def measurements(run, folder, container):
    start, end = run["started_at"], run["ended_at"]
    responses = read_json(folder / "samples.json")["responses"]
    groups = ("llama", "job", "sandbox") if run["method"] in SANDBOX_METHODS else ("llama", "job")
    ram = defaultdict(float)
    cpu = []
    job_ram = run_samples(responses, "job_ram_bytes", start, end)
    metrics = run["metrics"]
    for group in groups:
        group_ram = job_ram if group == "job" else run_samples(responses, f"{group}_ram_bytes", start, end)
        for timestamp, value in group_ram.items():
            ram[timestamp] += value
        seconds = metrics.get(f"{group}_cpu_seconds")
        if seconds is not None:
            cpu.append(seconds)
    vram = run_samples(responses, "gpu_vram_bytes", start, end)
    gpu = run_samples(responses, "gpu_utilization_percent", start, end)
    duration = end - start
    extra_ram = container.get("ram") if not any(job_ram.values()) else None
    extra_cpu = container.get("cpu") if "job_cpu_seconds" not in metrics else None
    ram_peak = max(ram.values(), default=None)
    if extra_ram is not None:
        ram_peak = (ram_peak or 0) + extra_ram
    if extra_cpu is not None:
        cpu.append(extra_cpu)
    return (
        max(vram.values()) / BYTES_PER_MIB if vram else None,
        ram_peak / BYTES_PER_MIB if ram_peak is not None else None,
        sum(cpu) * 100 / (duration + SCRAPE_GRACE) if cpu else None,
        mean(gpu.values()) if gpu else None,
        duration,
    ), extra_ram is not None or extra_cpu is not None


def numeric(value):
    if value is None:
        return ""
    return str(Decimal(str(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)).replace(".", ",")


def format_row(method, temperature, scores, resources):
    return [method, str(temperature).replace(".", ","), " / ".join(map(numeric, scores)), *map(numeric, resources)]


def average(values):
    return tuple(mean(measured) if (measured := [x for x in column if x is not None]) else None
                 for column in zip(*values))


def build_tables(volumes):
    checkpoint, runs = completed_runs(volumes / "app/experiments")
    container_samples = felm_archive_samples(volumes / "logs/prometheus/prometheus-db", runs.values())
    tables = defaultdict(list)
    scores_by_case, resources_by_case = defaultdict(list), defaultdict(list)
    methods = dict.fromkeys(method for _, method, _ in runs)
    positions = {method: index for index, method in enumerate(methods)}

    def order(key):
        _, method, temperature = key
        return positions[method], float(temperature) if temperature != "default" else math.inf

    for key in sorted(runs, key=order):
        model, method, temperature = key
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", model):
            raise ValueError(f"Некорректное имя модели «{model}».")
        run, folder = runs[key]
        scores = run_scores(run, folder, volumes / "app/results")
        resources, recovered = measurements(run, folder, container_samples.get(run["job"], {}))
        label = method + ("*" if recovered else "")
        tables[model].append(format_row(label, temperature, scores, resources))
        scores_by_case[method, temperature].append(scores)
        resources_by_case[method, temperature].append(resources)

    tables["среднее"] = [format_row(method, temperature, average(scores),
                                    average(resources_by_case[method, temperature]))
                         for (method, temperature), scores in scores_by_case.items()]
    return checkpoint, tables


def export_tables(volumes=Path("volumes"), result_dir=Path("result")):
    checkpoint, tables = build_tables(volumes)
    target = result_dir / "distilation"
    target.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target) as staging:
        for name, rows in tables.items():
            with (Path(staging) / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream, delimiter=";")
                writer.writerow(COLUMNS)
                writer.writerows(rows)
        for name in tables:
            filename = f"{name}.csv"
            (Path(staging) / filename).replace(target / filename)
    print(f"Эксперимент — {checkpoint}. Экспортировано таблиц — {len(tables)}. Каталог — {target}")
