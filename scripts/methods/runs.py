import json
import os
import re
import secrets
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from scripts.common import DEVNULL, PROFILE, UsageError, kube, kube_output, output, run
from scripts.methods import gpu, jobs

CATALOG = Path("app/methods.yml")
AUX_MODELS = {"semantic-entropy", "reasoner-rank"}
POSITIVE_INTEGER = re.compile(r"[1-9][0-9]*")
TEMPERATURE = re.compile(r"([01](\.[0-9]+)?|2(\.0+)?)")


def catalog():
    methods = {}
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) >= 2 and re.fullmatch(r"[a-z0-9-]+:", fields[0]):
            methods.setdefault(fields[0][:-1], fields[1])
    return methods


def list_methods():
    for name in catalog():
        if name != "example":
            print(name)


def cli_settings(method, *options):
    limit = options[0] if options else ""
    device = options[1] if len(options) == 2 else ""
    if len(options) == 1 and limit in ("cpu", "gpu"):
        limit, device = "", limit
    if method in AUX_MODELS:
        device = device or os.environ.get("METRICS_AUX_DEVICE") or "cpu"
    return jobs.Settings(method, limit, device, os.environ.get("METRICS_TEMPERATURE", ""),
                         os.environ.get("METRICS_EXPERIMENT", ""), os.environ.get("METRICS_JOB_DEADLINE_SECONDS", ""))


def validate(settings):
    if settings.limit and (not POSITIVE_INTEGER.fullmatch(settings.limit) or settings.method == "example"):
        raise UsageError("Лимит метода должен быть положительным целым числом. Пример запускается без лимита.")
    if settings.deadline and not re.fullmatch(r"[1-9][0-9]{0,8}", settings.deadline):
        raise UsageError("Лимит времени задания должен быть целым положительным числом секунд.")
    if settings.method != "example" and settings.temperature and not TEMPERATURE.fullmatch(settings.temperature):
        raise UsageError("METRICS_TEMPERATURE должна быть числом от 0 до 2 с десятичной точкой.")
    if settings.method in AUX_MODELS and settings.device not in ("cpu", "gpu"):
        raise UsageError("Устройство дополнительных моделей должно быть cpu или gpu.")
    if settings.method not in AUX_MODELS and settings.device:
        raise UsageError("Выбор устройства доступен для semantic-entropy и reasoner-rank.")


def helm_options(settings):
    options = []
    if settings.method != "example":
        options += ["--set-string", f"metric={settings.method},limit={settings.limit}"]
        if settings.temperature:
            options += ["--set-string", f"temperature={settings.temperature}"]
        if settings.experiment:
            options += ["--set-string", f"experiment={settings.experiment}"]
    if settings.method in AUX_MODELS:
        options += ["--set-string", f"auxDevice={settings.device}"]
    if settings.method == "reasoner-rank":
        options += ["--set-file", "modelCatalog=k8s/llm/models.yaml"]
    return options


def start(settings, previous=None):
    method = settings.method
    chart = catalog().get(method)
    if not chart:
        raise UsageError(f"Неизвестный метод: {method}")
    if method in AUX_MODELS and not settings.device:
        settings = replace(settings, device="cpu")
    validate(settings)
    if method == "gaia-validation":
        token = run("kubectl", "--context", PROFILE, "-n", "app", "get", "secret", "gaia-token",
                    stdout=DEVNULL, check=False)
        if token.returncode:
            raise UsageError("Настройте токен GAIA по инструкции в app/inspect-evals/README.md.")

    options = helm_options(settings)
    if settings.device == "gpu":
        node, wsl = gpu.gpu_target()
        image = f"metrics-{method}:cuda"
        if wsl:
            options += ["--set", "wslGPU=true"]
        options += ["--set-string", f"gpuImage={image}"]

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    job = os.environ.get("METRICS_JOB_NAME") or f"{method}-{stamp}-{secrets.randbelow(32768)}"
    jobs.validate_job_name(job)
    if job.rsplit("-", 2)[0] != method:
        raise UsageError(f"Имя прогона {job} должно начинаться с {method}.")
    manifest = output("helm", "template", job, f"app/{chart}", "--namespace", "app", *options) + "\n"
    patch = {}
    if settings.deadline:
        patch["spec"] = {"activeDeadlineSeconds": int(settings.deadline)}
    if settings.experiment:
        patch["metadata"] = {"annotations": {jobs.EXPERIMENT_ANNOTATION: settings.experiment}}
    if patch:
        manifest = kube_output("-n", "app", "patch", "--local", "-f", "-", "--type=merge", "-o", "yaml",
                               "--patch", json.dumps(patch), input=manifest) + "\n"
    if settings.device == "gpu":
        gpu.prepare_image(chart, image, node)
    if previous:
        jobs.stop_job(previous)
    if method != "example":
        directory = jobs.RESULTS / job
        run("mkdir", "-m", "0777", "--", directory)
        if settings.experiment:
            (directory / jobs.EXPERIMENT_MARKER).write_text(settings.experiment + "\n", encoding="utf-8")
    run("kubectl", "--context", PROFILE, "-n", "app", "create", "-f", "-", input=manifest, encoding="utf-8")
    if method != "example":
        print(f"Результаты: {jobs.RESULTS.as_posix()}/{job}")
    print(f"Журнал: ./methods.sh logs {job}")


def restart(job):
    start(jobs.job_settings(job), previous=job)
