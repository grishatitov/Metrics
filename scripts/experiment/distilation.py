"""Build CSV tables from the archived experiment runs."""

import csv
import json
import math
import re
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


def measurements(run, folder):
    start, end = run["started_at"], run["ended_at"]
    responses = read_json(folder / "samples.json")["responses"]
    groups = ("llama", "job", "sandbox") if run["method"] in SANDBOX_METHODS else ("llama", "job")
    ram = defaultdict(float)
    cpu = []
    for group in groups:
        group_ram = run_samples(responses, f"{group}_ram_bytes", start, end)
        for timestamp, value in group_ram.items():
            ram[timestamp] += value
        seconds = run["metrics"].get(f"{group}_cpu_seconds")
        if seconds is not None:
            cpu.append(seconds)
    vram = run_samples(responses, "gpu_vram_bytes", start, end)
    gpu = run_samples(responses, "gpu_utilization_percent", start, end)
    duration = end - start
    return (
        max(vram.values()) / BYTES_PER_MIB if vram else None,
        max(ram.values()) / BYTES_PER_MIB if ram else None,
        sum(cpu) * 100 / (duration + SCRAPE_GRACE) if cpu else None,
        mean(gpu.values()) if gpu else None,
        duration,
    )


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
        resources = measurements(run, folder)
        tables[model].append(format_row(method, temperature, scores, resources))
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
