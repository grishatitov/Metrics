import os
import subprocess
from pathlib import Path
from shutil import which

from scripts.cluster.lifecycle import mini, start_minikube, terraform
from scripts.common import DEVNULL, PROFILE, output, run


def check_buildx():
    docker_config = Path(os.environ.get("DOCKER_CONFIG") or Path.home() / ".docker")
    activity = Path(os.environ.get("BUILDX_CONFIG") or docker_config / "buildx") / "activity"
    while not activity.exists() and not activity.is_symlink():
        activity = activity.parent
    if not activity.is_dir() or not os.access(activity, os.W_OK):
        raise RuntimeError(f"Docker Buildx не может писать в {activity}. "
                           "Проверьте режим монтирования Ubuntu и свободное место на диске Windows.")


def ansible(playbook, *args):
    directory = Path.cwd() / "ansible"
    local_temp = os.environ.get("ANSIBLE_LOCAL_TEMP") or "/tmp"
    remote_temp = os.environ.get("ANSIBLE_REMOTE_TMP") or os.environ.get("ANSIBLE_REMOTE_TEMP") or "/tmp"
    if not all(os.access(path, os.W_OK) for path in (local_temp, remote_temp)):
        raise RuntimeError(f"Ansible не может писать во временные каталоги {local_temp} и {remote_temp}. "
                           "Проверьте режим монтирования и свободное место.")
    env = {**os.environ, "ANSIBLE_LOCAL_TEMP": local_temp, "ANSIBLE_REMOTE_TMP": remote_temp}
    # Ansible can start from a Linux directory even when the stand lives on a Windows mount.
    run("ansible-playbook", "-i", directory / "inventory.ini", directory / playbook, *args, cwd="/", env=env)


def configure_host():
    sudo = which("sudo")
    if not sudo:
        raise RuntimeError("Установите sudo для подготовки стенда.")
    sudo_rs = "sudo-rs" in output(sudo, "--version", stderr=subprocess.STDOUT)
    packages = []
    if not which("ansible-playbook"):
        packages.append("ansible-core")
    if sudo_rs and not os.access("/usr/bin/sudo.ws", os.X_OK):
        packages.append("sudo")
    if packages:
        run(sudo, "apt-get", "update", "--error-on=any")
        run(sudo, "apt-get", "-o", "DPkg::Lock::Timeout=600", "install", "-y", *packages)
    if sudo_rs:
        sudo = "/usr/bin/sudo.ws"
    probe = run(sudo, "-n", "-k", "true", check=False, stderr=DEVNULL)
    become = ["--ask-become-pass"] if probe.returncode else []
    ansible("host.yml", "-e", f"ansible_become_exe={sudo}", *become)


def provision_cluster():
    terraform("init", "-input=false")
    gpu = terraform("output", "-raw", "gpu", check=False,
                    stdout=subprocess.PIPE, stderr=DEVNULL, encoding="utf-8").stdout.rstrip("\n")
    if gpu in ("true", "false"):
        os.environ["TF_VAR_gpu"] = os.environ.get("TF_VAR_gpu") or gpu

    def containers_exist(*names):
        return run("docker", "container", "inspect", *names, check=False,
                   stdout=DEVNULL, stderr=DEVNULL).returncode == 0

    if containers_exist(PROFILE) and gpu and os.environ.get("TF_VAR_gpu", "true") != gpu:
        raise RuntimeError("Для смены режима GPU пересоздайте профиль через ./cluster.sh delete и затем up.")
    recreate = []
    if containers_exist(PROFILE, f"{PROFILE}-m02", f"{PROFILE}-m03"):
        if mini("status", check=False, stdout=DEVNULL).returncode:
            start_minikube()
    elif terraform("output", "-json", "nodes", check=False, stdout=DEVNULL, stderr=DEVNULL).returncode == 0:
        recreate = ["-replace=terraform_data.cluster"]
    terraform("apply", "-input=false", "-auto-approve", *recreate)


def up():
    if os.geteuid() == 0:
        raise RuntimeError("Запустите ./cluster.sh up от обычного пользователя Ubuntu.")
    check_buildx()
    configure_host()
    provision_cluster()
    ansible("platform.yml")
