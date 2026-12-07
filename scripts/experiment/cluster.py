"""Kubernetes commands and experiment job lifecycle."""

import json
import subprocess
import time
from datetime import datetime

from scripts.methods.jobs import RUN_NAME, settings_from_job

CONTEXT = 8192


def command(*args, capture=False, env=None):
    # The controller handles Ctrl+C and stops the active job after the current command.
    return subprocess.run(args, check=True, text=True, encoding="utf-8",
                          stdout=subprocess.PIPE if capture else None, env=env,
                          start_new_session=True).stdout


def kube(*args):
    return command("kubectl", "--context", "metrics", "--request-timeout=90s", *args, capture=True)


def job_info(name):
    data = kube("-n", "app", "get", f"job/{name}", "--ignore-not-found", "-o", "json")
    return json.loads(data) if data else None


def job_result(job):
    for condition in job.get("status", {}).get("conditions", []):
        if condition["status"] == "True" and condition["type"] in ("Complete", "Failed", "Suspended"):
            return condition


def stop_active_job(name):
    command("./methods.sh", "stop", name, "20")


def wait_for_job(record, job, stop_requested, replace):
    name = record["job"]
    while job:
        if condition := job_result(job):
            start = job["status"].get("startTime") or job["metadata"]["creationTimestamp"]
            result = condition["type"]
            if result == "Failed" and condition.get("reason") == "DeadlineExceeded":
                result = "DeadlineExceeded"
            record.update(result=result, started_at=timestamp(start),
                          ended_at=timestamp(condition["lastTransitionTime"]))
            return
        if (replace or stop_requested()) and not job["spec"].get("suspend"):
            stop_active_job(name)
        time.sleep(5)
        job = job_info(name)
    raise RuntimeError(f"Job {name} не найден.")


def timestamp(date):
    return datetime.fromisoformat(date.replace("Z", "+00:00")).timestamp()


def benchmark_jobs():
    jobs = json.loads(kube("--request-timeout=5s", "-n", "app", "get", "jobs", "-l", "benchmark", "-o", "json"))
    return jobs["items"]


def is_running(job):
    return not job["spec"].get("suspend") and not job_result(job)


def running_jobs():
    return [job for job in benchmark_jobs() if is_running(job)]


def is_experiment_job(job):
    name = job["metadata"]["name"]
    method = job["metadata"].get("labels", {}).get("benchmark")
    return bool(RUN_NAME.fullmatch(name) and method == name.rsplit("-", 2)[0]
                and settings_from_job(name, job).experiment)


def running_experiment_jobs():
    return [job["metadata"]["name"] for job in running_jobs() if is_experiment_job(job)]


def require_idle():
    active = [job["metadata"]["name"] for job in running_jobs()]
    if active:
        raise RuntimeError("Дождитесь окончания других прогонов — " + ", ".join(active))


def ensure_model(model, switch):
    if switch:
        # A stopped deployment can already have the requested arguments.
        command("./models.sh", "run", model)
    info = json.loads(kube("-n", "llm", "get", "deployment/llama", "-o", "json"))
    args = next(c["args"] for c in info["spec"]["template"]["spec"]["containers"] if c["name"] == "llama")
    arguments = set(zip(args, args[1:]))
    for flag, value in (("--alias", model), ("--ctx-size", str(CONTEXT)), ("--parallel", "1")):
        if (flag, value) not in arguments:
            raise RuntimeError(f"В llama.cpp ожидается {flag} {value}. Обновите стенд через ./cluster.sh up.")
    if ("-ngl", "0") in arguments:
        raise RuntimeError("Эксперимент требует запущенного GPU-профиля стенда.")
    if (info["spec"]["replicas"] != 1 or info["status"].get("readyReplicas") != 1
            or info["status"].get("observedGeneration") != info["metadata"]["generation"]):
        raise RuntimeError("llama.cpp не готов. Проверьте ./models.sh status.")
