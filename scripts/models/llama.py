import re
import sys
from pathlib import Path

from scripts.common import DEVNULL, PROFILE, kube, kube_output, run

CATALOG = Path("k8s/llm/models.yaml")


def upgrade(*settings):
    run("helm", "--kube-context", PROFILE, "-n", "llm", "upgrade", "llm", "k8s/llm",
        "--reuse-values", "--atomic", "--wait", "--timeout", "20m", *settings)


def start(model):
    if model not in model_ids():
        print(f"Модель {model} отсутствует в каталоге. См. ./models.sh list.", file=sys.stderr)
        return 2
    values = Path("k8s/llm/values.yaml").read_text(encoding="utf-8")
    quantization = re.search(r"^\s*quantization:\s+(\S+)", values, re.MULTILINE)
    if not quantization:
        raise RuntimeError("Укажите quantization в k8s/llm/values.yaml.")
    quantization = quantization[1]
    weights = Path("volumes/llm/llama") / f"{model}-{quantization}.gguf"
    if not weights.is_file() or weights.stat().st_size == 0:
        raise RuntimeError(f"Файл {weights} отсутствует или пуст. Выполните ./cluster.sh up.")
    upgrade("--set", "llama.replicas=1",
            "--set-string", f"llama.model.name={model},llama.model.quantization={quantization}")
    print(f"llama.cpp готов. Модель — {model}.")


def model_ids():
    return [line.partition(":")[0].strip() for line in CATALOG.read_text(encoding="utf-8").splitlines()
            if ":" in line and not line.lstrip().startswith("#")]


def stop():
    upgrade("--set", "llama.replicas=0")
    kube("-n", "llm", "wait", "--for=delete", "pod", "-l", "app=llama", "--timeout=5m")
    print("llama.cpp остановлен.")


def status():
    model = kube_output("-n", "llm", "get", "service/llama",
                        "-o", r"jsonpath={.metadata.annotations.metrics\.io/model}")
    state = kube_output("-n", "llm", "get", "deployment/llama",
                        "-o", 'jsonpath={.spec.replicas}{"|"}{.status.readyReplicas}')
    replicas, _, ready = state.partition("|")
    print(f"Выбранная модель — {model}\nГотовых реплик — {ready or '0'}/{replicas}")
    if replicas == "0":
        print("llama.cpp остановлен.")
    elif not ready or ready == "0":
        print("llama.cpp пока не готов принимать запросы.")
    else:
        logs = kube_output("-n", "llm", "logs", "deployment/llama", "-c", "llama",
                           "--pod-running-timeout=2s", check=False, stderr=DEVNULL)
        matches = [line for line in logs.splitlines()
                   if re.search(r"CUDA[0-9]+(_Mapped)?\s+model buffer size", line)]
        print("\n".join(matches) or "В журнале нет сведений о весах в памяти CUDA.")
