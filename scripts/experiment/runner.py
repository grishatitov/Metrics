import os
import secrets
import signal
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from scripts.common import cli
from .checkpoints import read_json, save_state, stop_marker, write_json
from .cluster import (
    CONTEXT, command, ensure_model, job_info, job_result, kube, require_idle, stop_active_job, wait_for_job,
)
from .metrics import (
    RESULTS, collect_resources, experiment_evaluation, experiment_scores, prometheus,
)

def start_job(path, state, step, limit):
    method = step["method"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    name = f"{method}-{stamp}-{secrets.randbelow(10**8)}"
    deadline = state["deadline_seconds"]
    record = {**step, "checkpoint": state["checkpoint"], "job": name,
              "context_tokens": CONTEXT, "limit": limit, "deadline_seconds": deadline}
    if "repeat_of" in state:
        record["repeat_of"] = state["repeat_of"]
    state["active"] = record
    save_state(path, state, "running")

    print(f'[{state["next"] + 1}/{len(state["plan"])}] {describe_step(step, limit)}', flush=True)
    args = ["./methods.sh", "run", method]
    if limit is not None:
        args.append(str(limit))
    temperature = step["temperature"]
    command(*args, env={
        **os.environ, "METRICS_TEMPERATURE": "" if temperature == "default" else temperature,
        "METRICS_AUX_DEVICE": step.get("device", "cpu"),
        "METRICS_JOB_NAME": name, "METRICS_EXPERIMENT": state["checkpoint"],
        "METRICS_JOB_DEADLINE_SECONDS": str(deadline or ""),
    })
    return record


def archive_run(root, record):
    model_folder = root / record["model"]
    directory = model_folder / record["job"]
    legacy = model_folder / "runs" / record["job"]
    if not directory.exists() and legacy.is_dir():
        directory = legacy
    directory.mkdir(parents=True, exist_ok=True)
    result = record["result"]
    result_path = directory / "result.json"
    if result == "Complete" and not result_path.exists():
        method, model = record["method"], record["model"]
        report = experiment_evaluation(RESULTS / record["job"], method, model)
        if experiment_scores(method, report["evaluations"].get(model, [])):
            write_json(result_path, report)
        else:
            result = "MissingScore"
    summary, samples = collect_resources(record)
    write_json(directory / "samples.json", samples)
    write_json(directory / "resources.json", {**record, "result": result, "metrics": summary})
    return result


def job_error(record, result):
    name = record["job"]
    if result == "MissingScore":
        return f"В прогоне {name} отсутствует основная оценка. Проверьте {RESULTS / name}."
    if result == "DeadlineExceeded":
        message = "Превышен лимит времени задания."
    else:
        message = f'Не завершился метод {record["method"]}.'
    return f"{message} Журнал прогона — ./methods.sh logs {name}"


def run(path, state, previous=None):
    plan = state["plan"]
    stop_file = stop_marker(path)
    interrupted = False

    def request_stop(*_):
        nonlocal interrupted
        interrupted = True

    def stop_requested():
        return interrupted or stop_file.exists() or not path.is_file()

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, request_stop)

    selected_model = None
    check_gaia = any(step["method"] == "gaia-validation" for step in plan[state["next"]:])
    try:
        if state["next"] < len(plan) and not stop_requested():
            prometheus("query", query="up")
        if previous and not stop_requested():
            job = job_info(previous)
            if job and not job_result(job) and not job["spec"].get("suspend"):
                stop_active_job(previous)
        while state["next"] < len(plan):
            step = plan[state["next"]]
            limit = state["limits"].get(step["method"])
            active = state["active"]
            job = job_info(active["job"]) if active and "result" not in active else None

            if not active or ("result" not in active and not job):
                if stop_requested():
                    break
                if check_gaia:
                    kube("-n", "app", "get", "secret/gaia-token", "-o", "name")
                    check_gaia = False
                require_idle()
                model = step["model"]
                ensure_model(model, switch=selected_model != model)
                selected_model = model
                if stop_requested():
                    break
                active = start_job(path, state, step, limit)
                job = job_info(active["job"])

            replace = active.get("limit") != limit
            if "result" not in active:
                if replace:
                    print(f'Заменяю задание {active["job"]} для нового лимита {limit}.', flush=True)
                wait_for_job(active, job, stop_requested, replace)
                if not path.is_file():
                    return
                save_state(path, state, "collecting")

            if not path.is_file():
                return
            record = {**active, "result": "Superseded"} if replace else active
            result = archive_run(path.parent.parent, record)
            state["active"] = None
            if result == "Complete":
                state["next"] += 1
            elif result == "Suspended":
                break
            elif result != "Superseded":
                raise RuntimeError(job_error(active, result))
            if not path.is_file():
                return
            save_state(path, state, "running")
            if stop_requested():
                break
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        if path.is_file():
            state["error"] = str(error)
            save_state(path, state, "paused" if stop_requested() else "failed")
        raise
    if path.is_file():
        save_state(path, state, "complete" if state["next"] == len(plan) else "paused")


def describe_step(step, limit):
    sample = f"лимит {limit}" if limit is not None else "полная выборка"
    model = step["model"] or "модель неизвестна"
    temperature = "по умолчанию" if step["temperature"] == "default" else step["temperature"]
    return f'{model}, T={temperature}, {step["method"]} ({sample})'


def main(argv):
    lock_fd, filename, previous = argv
    path = Path(filename)
    try:
        try:
            state = read_json(path)
        except FileNotFoundError:
            return
        run(path, state, previous or None)
    finally:
        os.close(int(lock_fd))


if __name__ == "__main__":
    cli(main)
