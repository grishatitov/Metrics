import json
import subprocess
import sys

from scripts.common import DEVNULL, UsageError, kube_output, output, run


def gpu_target():
    nodes = json.loads(kube_output("get", "nodes", "-l", "platform.node=llms", "-o", "json"))["items"]
    if not nodes:
        raise UsageError("В профиле metrics не найден узел llms.")
    node = nodes[0]
    deployment = json.loads(kube_output("-n", "llm", "get", "deployment/llama", "-o", "json"))
    volumes = deployment["spec"]["template"]["spec"].get("volumes", [])
    wsl = any(volume["name"] == "wsl-dxg" for volume in volumes)
    slots = str(node.get("status", {}).get("allocatable", {}).get("nvidia.com/gpu", ""))
    if not wsl and (not slots.isascii() or not slots.isdigit() or int(slots) < 2):
        raise UsageError("Для совместного запуска с llama.cpp нужны два ресурса GPU на llms. "
                         "Обновите GPU-профиль командой ./cluster.sh up.")
    return node["metadata"]["name"], wsl


def prepare_image(chart, image, node):
    run("docker", "build", "--tag", image, "--build-arg", "TORCH_VARIANT=cu126", f"app/{chart}", stdout=sys.stderr)
    image_id = output("docker", "image", "inspect", "--format", "{{.Id}}", image)
    node_image = output("docker", "exec", node, "docker", "image", "inspect", "--format", "{{.Id}}", image,
                        check=False, stderr=DEVNULL)
    if image_id == node_image:
        return

    save = ["docker", "image", "save", image]
    with subprocess.Popen(save, stdout=subprocess.PIPE) as process:
        try:
            run("docker", "exec", "-i", node, "docker", "image", "load", stdin=process.stdout, stdout=sys.stderr)
        finally:
            process.stdout.close()
        if code := process.wait():
            raise subprocess.CalledProcessError(code, save)
