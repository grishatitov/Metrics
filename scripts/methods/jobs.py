import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from scripts.common import UsageError, kube, kube_output, run

RESULTS = Path("volumes/app/results")
RUN_NAME = re.compile(r"[a-z0-9-]+-[0-9]{14}-[0-9]+")
EXPERIMENT_ANNOTATION = "metrics.local/experiment"
EXPERIMENT_MARKER = ".experiment"


@dataclass(frozen=True)
class Settings:
    method: str
    limit: str = ""
    device: str = ""
    temperature: str = ""
    experiment: str = ""
    deadline: str = ""


@contextmanager
def locked_runs():
    directory = Path.home() / ".cache/metrics/methods"
    directory.mkdir(parents=True, exist_ok=True)
    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def validate_job_name(job):
    if not RUN_NAME.fullmatch(job):
        raise UsageError("Укажите полное имя прогона из вывода ./methods.sh jobs.")


def job_data(job):
    return json.loads(kube_output("-n", "app", "--request-timeout=15s", "get", f"job/{job}", "-o", "json"))


def job_settings(job):
    validate_job_name(job)
    return settings_from_job(job, job_data(job))


def settings_from_job(job, data):
    method = data["metadata"].get("labels", {}).get("benchmark")
    if method != job.rsplit("-", 2)[0]:
        raise UsageError(f"Job {job} не относится к прогонам стенда.")
    spec = data["spec"]
    container = spec["template"]["spec"]["containers"][0]
    env = {item["name"]: item.get("value", "") for item in container.get("env", [])}
    experiment = data["metadata"].get("annotations", {}).get(EXPERIMENT_ANNOTATION, env.get("METRICS_EXPERIMENT", ""))
    return Settings(method, env.get("LIMIT", ""), env.get("METRICS_AUX_DEVICE", ""),
                    env.get("METRICS_TEMPERATURE", ""), experiment,
                    str(spec.get("activeDeadlineSeconds") or ""))


def stop_job(job):
    conditions = job_data(job).get("status", {}).get("conditions", [])
    if any(item["status"] == "True" and item["type"] in ("Complete", "Failed") for item in conditions):
        print(f"Job {job} уже завершён.")
        return
    kube("-n", "app", "--request-timeout=15s", "patch", f"job/{job}", "--type=merge",
         "--patch", '{"spec":{"suspend":true}}')
    pods = kube_output("-n", "app", "--request-timeout=15s", "get", "pods",
                       "-l", f"batch.kubernetes.io/job-name={job}",
                       "--field-selector=status.phase!=Succeeded,status.phase!=Failed", "-o", "name").split()
    if pods:
        kube("-n", "app", "wait", "--for=delete", "--timeout=120s", *pods)


def status(job):
    validate_job_name(job)
    kube("-n", "app", "get", f"job/{job}", "-o", "wide")


def list_jobs():
    kube("-n", "app", "get", "jobs", "--selector=benchmark", "--sort-by=.metadata.creationTimestamp")


def validate_log_lines(lines):
    if lines and not re.fullmatch(r"[1-9][0-9]*", lines):
        raise UsageError("Число строк должно быть положительным целым числом.")


def print_logs(job, lines, *options):
    if re.fullmatch(r"swe-bench-lite(-gold)?-[0-9]{14}-[0-9]+", job):
        with (RESULTS / job / "harness.log").open("rb") as stream:
            if lines:
                sys.stdout.buffer.writelines(deque(stream, maxlen=int(lines)))
            else:
                shutil.copyfileobj(stream, sys.stdout.buffer)
    else:
        kube("-n", "app", "logs", f"--tail={lines or '-1'}", *options, f"job/{job}")


def logs(job, lines=""):
    validate_job_name(job)
    validate_log_lines(lines)
    print_logs(job, lines, "-f", "--pod-running-timeout=5m")


def stop(job, lines=""):
    validate_log_lines(lines)
    job_settings(job)
    try:
        print_logs(job, lines, "--pod-running-timeout=1s", "--request-timeout=10s")
    except (OSError, subprocess.CalledProcessError):
        print(f"Не удалось прочитать журнал {job} перед остановкой.", file=sys.stderr)
    stop_job(job)


def clear_results():
    results = Path.cwd().resolve() / RESULTS
    if any(directory.is_symlink() for directory in (Path("volumes"), RESULTS.parent, results)) or (
        results.exists() and not results.is_dir()
    ):
        raise RuntimeError("Ожидается обычный каталог volumes/app/results.")
    kube("-n", "app", "delete", "jobs", "--selector=benchmark", "--cascade=foreground",
         "--ignore-not-found", "--wait=true", "--timeout=120s")
    if results.exists():
        for path in results.iterdir():
            if RUN_NAME.fullmatch(path.name) and not path.is_symlink() and path.is_dir():
                run("rm", "-rf", "--one-file-system", "--", path)
    print("Прогоны и их результаты удалены. Таблицы Grafana обновятся после сбора данных.")
