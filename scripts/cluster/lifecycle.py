import re
from pathlib import Path
from shutil import which

from scripts.cluster import ports
from scripts.common import DEVNULL, PROFILE, kube, kube_output, output, run


def mini(*args, **options):
    return run("minikube", "--profile", PROFILE, *args, **options)


def terraform(*args, **options):
    return run("terraform", "-chdir=terraform", *args, **options)


def start_minikube():
    mini("start", "--mount", "--mount-string", f"{Path.cwd() / 'volumes'}:/volumes", "--wait-timeout", "20m")


def start():
    if run("docker", "container", "inspect", PROFILE, check=False, stdout=DEVNULL).returncode:
        raise RuntimeError("Профиль metrics отсутствует. Выполните ./cluster.sh up.")
    start_minikube()


def stop():
    ports.close()
    mini("stop")


def status():
    mini("status")
    kube("get", "nodes", "-L", "platform.node")
    kube("get", "pods,ingress,pvc", "-A")
    kube("get", "pv")
    print("\nПамять модели llama.cpp на CUDA0", flush=True)
    logs = kube_output("-n", "llm", "logs", "deployment/llama", "-c", "llama",
                       "--pod-running-timeout=2s", check=False, stderr=DEVNULL)
    matches = [line for line in logs.splitlines() if re.search(r"CUDA0.*model buffer size", line)]
    print("\n".join(matches) or "В журнале нет сведений о буфере модели на CUDA0.")


def delete():
    if not all(which(tool) for tool in ("terraform", "minikube")):
        raise RuntimeError("Для удаления профиля нужны Terraform и Minikube.")
    try:
        confirmation = input("Для удаления профиля введите metrics: ")
    except EOFError:
        return 1
    if confirmation.strip() != PROFILE:
        return 1
    ports.close()
    containers = output("docker", "ps", "-aq", "--filter", f"name=^/{PROFILE}-llama-gpu$",
                        "--filter", f"label=metrics.profile={PROFILE}").split()
    if containers:
        run("docker", "rm", "--force", *containers)
    mini("delete")
    terraform("init", "-input=false")
    terraform("destroy", "-input=false", "-auto-approve")
