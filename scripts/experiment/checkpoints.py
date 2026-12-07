import json
import shutil
import subprocess
from datetime import datetime, timezone
from itertools import product
from pathlib import Path

from scripts.methods.jobs import EXPERIMENT_MARKER, RESULTS, RUN_NAME
from scripts.models.llama import model_ids
from .cluster import benchmark_jobs, command, is_experiment_job, is_running
from .metrics import METHODS

ROOT = Path("volumes/app/experiments")
TEMPERATURES = ("0", "0.5", "1", "1.5", "2")
SAMPLE_DEADLINE = 3600


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def save_state(path, state, status):
    state["status"] = status
    write_json(path, state)


def checkpoints():
    for path in sorted([*ROOT.glob("*/state.json"), *ROOT.glob("*/state-*.json")]):
        try:
            state = read_json(path)
        except FileNotFoundError:
            continue
        yield path, state


def results_directory(path):
    directory = Path.cwd().resolve() / path
    if directory.resolve() != directory or (directory.exists() and not directory.is_dir()):
        raise RuntimeError(f"Ожидается обычный каталог {path}.")
    return directory


def saved_job_names(directory):
    archives = (*directory.glob("*/*"), *directory.glob("*/runs/*"))
    names = {path.name for path in archives
             if RUN_NAME.fullmatch(path.name) and path.is_dir() and path.resolve() == path}
    for path in (*directory.glob("*/state.json"), *directory.glob("*/state-*.json")):
        if path.resolve() != path:
            continue
        try:
            state = read_json(path)
        except (FileNotFoundError, ValueError):
            continue
        active = state.get("active") if isinstance(state, dict) else None
        if isinstance(active, dict) and isinstance(active.get("job"), str):
            names.add(active["job"])
    return names


def clear_results():
    directory = results_directory(ROOT)
    results = results_directory(RESULTS)
    raw = {path.name: path for path in results.glob("*")
           if RUN_NAME.fullmatch(path.name) and path.is_dir() and path.resolve() == path}
    names = saved_job_names(directory)
    for name, path in raw.items():
        marker = path / EXPERIMENT_MARKER
        if marker.is_file() and not marker.is_symlink():
            names.add(name)
    if raw:
        try:
            jobs = benchmark_jobs()
        except (OSError, subprocess.SubprocessError):
            jobs = []
            if raw.keys() - names:
                print("Метаданные Job недоступны. Удаляются каталоги, привязанные к эксперименту по локальным файлам.")
        for job in jobs:
            name = job["metadata"]["name"]
            if name not in raw:
                continue
            if is_experiment_job(job):
                names.add(name)
            if name in names and is_running(job):
                raise RuntimeError(f"Прогон {name} ещё выполняется. Остановите его через ./methods.sh stop {name}.")

    matched = raw.keys() & names
    for name in sorted(matched):
        shutil.rmtree(raw[name])
    for path in directory.glob("*"):
        if path.name in (".gitkeep", ".lock"):
            continue
        if path.is_dir() and not path.is_symlink():
            if not path.resolve().is_relative_to(directory):
                raise RuntimeError(f"Путь за пределами каталога эксперимента — {path}")
            shutil.rmtree(path)
        else:
            path.unlink()
    return len(matched)


def stop_marker(path):
    return path.with_suffix(".stop")


def stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")


def new_state_path(model):
    folder = ROOT / model
    path = folder / "state.json"
    return folder / f"state-{stamp()}.json" if path.exists() else path


def move_archives(folder, state, models):
    active = state["active"] or {}
    root = ROOT.resolve()
    for source in (folder, folder / "runs"):
        if not source.is_dir() or source.is_symlink():
            continue
        for archive in source.iterdir():
            if not RUN_NAME.fullmatch(archive.name) or archive.is_symlink() or not archive.is_dir():
                continue
            resources = archive / "resources.json"
            try:
                record = read_json(resources) if resources.is_file() else {}
            except (OSError, ValueError):
                continue
            if not record and archive.name == active.get("job"):
                record = active
            model = record.get("model")
            if model not in models:
                continue
            target = ROOT / model / archive.name
            if (archive == target or target.exists() or not archive.resolve().is_relative_to(root)
                    or not target.resolve().is_relative_to(root)):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            archive.rename(target)


def migrate_checkpoints():
    models = set(model_ids())
    saved = sorted(checkpoints(), key=lambda item: (item[0].parent.name != "default", item[0].name))
    for path, state in saved:
        folder = path.parent
        model = state["plan"][0]["model"]
        if folder.name in models or model not in models or folder.is_symlink():
            continue
        move_archives(folder, state, models)
        target = new_state_path(model)
        state.setdefault("scope", folder.name)
        state.setdefault("checkpoint", folder.name)
        write_json(path, state)
        target.parent.mkdir(parents=True, exist_ok=True)
        path.rename(target)
        if (folder / "stop").is_file():
            (folder / "stop").rename(stop_marker(target))
        for directory in (folder / "runs", folder):
            if directory.is_dir() and not directory.is_symlink() and not any(directory.iterdir()):
                directory.rmdir()


def create_plan(model):
    models = [model] if model else model_ids()
    methods = command("./methods.sh", "list", capture=True).splitlines()
    return [{"model": name, "temperature": temperature, "method": method}
            for name, temperature, method in product(models, TEMPERATURES, methods)]


def validate_plan(plan, repeat):
    if repeat:
        if len(plan) != 1 or plan[0]["method"] not in METHODS:
            raise RuntimeError("Для повтора нужен один известный метод оценки.")
        return
    combinations = [(step["model"], step["temperature"], step["method"]) for step in plan]
    models = dict.fromkeys(model for model, _, _ in combinations)
    methods = dict.fromkeys(method for _, _, method in combinations)
    if not models or methods.keys() != METHODS or combinations != list(product(models, TEMPERATURES, methods)):
        raise RuntimeError("В плане ожидаются все методы и температуры для каждой выбранной модели.")


def load_plan(model, limit, source=None):
    if source:
        model = model or source["model"]
        if model not in model_ids():
            raise RuntimeError("Модель исходного прогона неизвестна. Укажите модель из ./models.sh list.")
        scope = f'repeat-{source["job"]}-{model}'
        limit = source.get("limit") if limit is None else limit
    else:
        scope = f"model-{model}" if model else "default"
    requested = dict.fromkeys(sorted(METHODS), limit) if limit is not None else {}
    saved = [(path, state) for path, state in checkpoints() if state.get("scope", path.parent.name) == scope]
    path, state = max(saved, key=lambda item: (item[0].stat().st_mtime_ns, item[0].name),
                      default=(None, None))
    if state is None or state["next"] == len(state["plan"]) or (
        state["next"] and limit is not None and state.get("limits", {}) != requested
    ):
        if source:
            plan = [{"model": model, "method": source["method"], "temperature": source["temperature"],
                     "device": source.get("device", "cpu")}]
        else:
            plan = create_plan(model)
        validate_plan(plan, source is not None)
        path = new_state_path(plan[0]["model"])
        state = {"plan": plan, "next": 0, "active": None, "scope": scope, "limits": requested,
                 "checkpoint": f"experiment-{stamp()}"}
        if source:
            state["repeat_of"] = source["job"]
    elif limit is not None:
        state["limits"] = requested
    validate_plan(state["plan"], state.get("repeat_of"))
    state.setdefault("limits", {})
    state.setdefault("checkpoint", path.parent.name)
    state["deadline_seconds"] = SAMPLE_DEADLINE if state["limits"] else None
    return path, state
