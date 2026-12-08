import fcntl
import os
import subprocess
import sys

from scripts.common import UsageError
from scripts.methods.jobs import settings_from_job
from .checkpoints import ROOT, checkpoints, clear_results, load_plan, migrate_checkpoints, read_json, save_state, stop_marker
from .cluster import job_info, job_result, running_experiment_jobs, stop_active_job
from .locking import lock_directory, stop_worker, workers
from .metrics import METHODS, RESULTS
from .runner import describe_step


def current_step(state):
    if state["active"]:
        return state["active"]
    if state["next"] < len(state["plan"]):
        return state["plan"][state["next"]]
    return None


def show_checkpoint(path, state, model=None):
    plan = state["plan"]
    steps = lambda items: sum(model is None or step["model"] == model for step in items)
    print(f'{state["status"]}, завершено {steps(plan[:state["next"]])}/{steps(plan)}')
    step = current_step(state)
    if step and (model is None or step["model"] == model):
        print(describe_step(step, state.get("limits", {}).get(step["method"])))
        if state["active"]:
            print(f'Job — {state["active"]["job"]}')
    if state.get("error"):
        print(f'Последняя ошибка — {state["error"]}')
    log = path.with_suffix(".log")
    if log.is_file():
        print(f"Журнал — {log}")


def named_job(name):
    for path, state in checkpoints():
        active = state["active"]
        if active and active["job"] == name:
            return path, state, active
    for pattern in (f"*/{name}/resources.json", f"*/runs/{name}/resources.json"):
        for archive in ROOT.glob(pattern):
            return None, None, read_json(archive)

    job = job_info(name)
    if not job:
        raise UsageError(f"Прогон {name} не найден.")
    settings = settings_from_job(name, job)
    if settings.method not in METHODS:
        raise UsageError(f"Метод {settings.method} не входит в эксперимент.")
    metadata = RESULTS / name / "run.json"
    model = read_json(metadata).get("model") if metadata.is_file() else None
    if isinstance(model, dict):
        model = model.get("id")
    return None, None, {
        "job": name, "model": model, "method": settings.method, "temperature": settings.temperature or "default",
        "limit": int(settings.limit) if settings.limit else None, "device": settings.device or "cpu",
        "result": live_result(job),
    }


def live_result(job):
    if job is None:
        return None
    if condition := job_result(job):
        return "DeadlineExceeded" if condition.get("reason") == "DeadlineExceeded" else condition["type"]
    return "Suspended" if job["spec"].get("suspend") else "Running"


def check_model(record, model):
    if model is not None and record.get("model") != model:
        owner = record.get("model") or "неизвестна"
        raise UsageError(f'Модель прогона {record["job"]} — {owner}.')


def status(model, name):
    if name:
        _, state, record = named_job(name)
        check_model(record, model)
        result = record.get("result")
        if state and result is None:
            try:
                result = live_result(job_info(name))
            except (OSError, subprocess.SubprocessError):
                result = None
        result = result or (state["status"] if state else "неизвестен")
        print(f"{name} — {result}")
        print(describe_step(record, record.get("limit")))
        return
    matches = [(path, state) for path, state in checkpoints()
               if model is None or any(step["model"] == model for step in state["plan"])]
    for path, state in matches:
        show_checkpoint(path, state, model)
    if not matches:
        if model is None:
            pids = workers(ROOT)
            if pids:
                print(f"Эксперимент ещё выполняется (PID {', '.join(map(str, pids))}). Файл состояния отсутствует.")
                return
            try:
                jobs = running_experiment_jobs()
            except (OSError, subprocess.SubprocessError):
                jobs = []
            if jobs:
                print("Активные задания эксперимента без файла состояния — " + ", ".join(jobs))
                return
        print("Прогоны не найдены.")


def stop(model, name, *, busy):
    if name:
        path, state, record = named_job(name)
        check_model(record, model)
        if state is None:
            if record.get("result") == "Running":
                stop_active_job(name)
            else:
                print(f'Прогон {name} — {record["result"]}.')
            return True
        candidates = [(path, state)]
    else:
        candidates = checkpoints()
    stopped = False
    for path, state in candidates:
        step = current_step(state)
        if not step or (model is not None and step["model"] != model) or (name and step.get("result")):
            continue
        if busy:
            if state["status"] not in ("running", "collecting"):
                continue
            marker = stop_marker(path) if "checkpoint" in state else path.parent / "stop"
            marker.touch()
            print(f"Запрошена остановка {path.parent.name}.")
        else:
            active = state["active"]
            if not active and state["status"] not in ("running", "collecting"):
                continue
            if active and "result" not in active and live_result(job_info(active["job"])) == "Running":
                stop_active_job(active["job"])
            save_state(path, state, "paused")
            show_checkpoint(path, state, model)
        stopped = True
    return stopped


def stop_experiment(model, name, busy):
    if stop(model, name, busy=busy):
        return
    if model is None and name is None:
        pids = [pid for pid in workers(ROOT) if stop_worker(pid, ROOT)]
        if pids:
            print(f'Запрошена остановка эксперимента (PID {", ".join(map(str, pids))}).')
            return
        if not busy:
            jobs = running_experiment_jobs()
            for job in jobs:
                stop_active_job(job)
                print(f"Остановлен экспериментальный прогон {job}.")
            if jobs:
                return
        elif not list(checkpoints()):
            print("Команда запуска ещё выполняется. Повторите остановку через несколько секунд.")
            return
    print("Активные прогоны не найдены.")


def start_background(path, state, previous, lock_fd):
    log = path.with_suffix(".log")
    with log.open("ab") as stream:
        stop_marker(path).unlink(missing_ok=True)
        state.pop("error", None)
        save_state(path, state, "running")
        try:
            # The worker inherits the locked descriptor and holds it until exit.
            process = subprocess.Popen(
                [sys.executable, "-Bu", "-m", "scripts.experiment.runner", str(lock_fd), str(path), previous or ""],
                stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                start_new_session=True, pass_fds=(lock_fd,),
            )
        except OSError as error:
            state["error"] = str(error)
            save_state(path, state, "failed")
            raise
    print(f"Эксперимент запущен в фоне (PID {process.pid}). Прогресс — ./experiment.sh status")


def execute(action, model, name, limit, *, temperature="0"):
    if action == "status":
        status(model, name)
        return

    lock = os.open(lock_directory(), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if action == "clear":
                raise RuntimeError("Остановите эксперимент через ./experiment.sh stop и дождитесь его завершения.") from None
            if action != "stop":
                raise RuntimeError("Эксперимент уже запускается или выполняется. См. ./experiment.sh status.") from None
            stop_experiment(model, name, busy=True)
            return
        # Also recognize a worker started before the lock was moved out of the results directory.
        pids = workers(ROOT)
        if action == "stop":
            stop_experiment(model, name, busy=bool(pids))
            return
        if pids:
            raise RuntimeError(f'Эксперимент ещё выполняется (PID {", ".join(map(str, pids))}). См. ./experiment.sh stop.')
        if action == "clear":
            count = clear_results()
            print(f"Результаты и состояние эксперимента очищены. Удалено исходных каталогов — {count}.")
            return

        source = named_job(name)[2] if name else None
        migrate_checkpoints()
        path, state = load_plan(model, limit, source, temperature=temperature)
        path.parent.mkdir(parents=True, exist_ok=True)
        previous = name if source and source.get("result") in (None, "Running") and not state["active"] else None
        start_background(path, state, previous, lock)
    finally:
        os.close(lock)
