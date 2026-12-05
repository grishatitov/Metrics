import os
import signal
import subprocess
import time
from pathlib import Path
from shutil import which

from scripts.common import DEVNULL, PROFILE, output, run

PID_FILE = Path("volumes/proxy/.ports.pid")
LOG_FILE = Path("volumes/proxy/.ports.log")
CERTIFICATE = Path("volumes/proxy/tls/tls.crt")
LOOPBACK = "127.0.0.1"
GRAFANA = "metrics-grafana.local"


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def forward_pid():
    if not PID_FILE.is_file():
        return None
    lines = PID_FILE.read_text(encoding="utf-8").splitlines()
    value = lines[0].strip() if lines else ""
    if not value.isascii() or not value.isdigit() or len(value) > 10:
        return None
    pid = int(value)
    if not 0 < pid < 2**31 or not alive(pid):
        return None
    args = output("ps", "-p", str(pid), "-o", "args=", check=False)
    if f"kubectl --context {PROFILE} -n proxy port-forward" in args:
        return pid
    return None


def forward_start(address):
    with LOG_FILE.open("wb") as log:
        process = subprocess.Popen(
            ["nohup", "kubectl", "--context", PROFILE, "-n", "proxy", "port-forward",
             "--address", address, "service/ingress-nginx-controller", "8443:443"],
            stdin=DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        )
    for _ in range(20):
        if process.poll() is not None:
            break
        if "Forwarding from" in LOG_FILE.read_text(encoding="utf-8", errors="replace"):
            PID_FILE.write_text(f"{process.pid}\n", encoding="utf-8")
            return
        time.sleep(1)
    if process.poll() is None:
        process.terminate()
    raise RuntimeError(LOG_FILE.read_text(encoding="utf-8", errors="replace").strip()
                       or f"Не удалось открыть проброс. Журнал — {LOG_FILE}")


def probe_https(client, address, *options, quiet=False):
    return run(client, "--fail", "--silent", "--show-error", "--noproxy", "*",
               "--connect-timeout", "2", "--max-time", "5", "--resolve", f"{GRAFANA}:8443:{address}",
               *options, f"https://{GRAFANA}:8443/login", check=False,
               stdout=DEVNULL, stderr=DEVNULL if quiet else None).returncode == 0


def windows_web():
    address = LOOPBACK
    cert = output("wslpath", "-w", CERTIFICATE.absolute())
    options = ("--cacert", cert, "--retry", "2", "--retry-connrefused", "--retry-delay", "1")
    if not probe_https("curl.exe", address, *options, quiet=True):
        if which("wslinfo") and output("wslinfo", "--networking-mode", check=False, stderr=DEVNULL) == "nat":
            interfaces = output("ip", "-4", "-o", "addr", "show", "dev", "eth0", "scope", "global").splitlines()
            address = interfaces[0].split()[3].partition("/")[0] if interfaces else ""
            if address and not probe_https("curl.exe", address, "--cacert", cert, quiet=True):
                close()
                forward_start(f"{LOOPBACK},{address}")
        if not address or not probe_https("curl.exe", address, *options):
            raise RuntimeError("HTTPS отвечает в WSL, но недоступен из Windows. Проверьте сеть WSL по README.md.")
    script = Path.cwd() / "ansible/roles/host/files/windows-hosts.ps1"
    result = run("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                 output("wslpath", "-w", script), "-Address", address, check=False)
    if result.returncode:
        raise RuntimeError("Записи в Windows hosts не обновлены. Повторите ports open и подтвердите запрос UAC.")


def open_https():
    if forward_pid() is None:
        forward_start(LOOPBACK)
    if not probe_https("curl", LOOPBACK, "--cacert", CERTIFICATE):
        raise RuntimeError(f"Ingress не ответил через HTTPS. Журнал — {LOG_FILE}")
    if os.environ.get("WSL_DISTRO_NAME") and which("powershell.exe"):
        windows_web()
    print(f"https://metrics-llama.local:8443/\nhttps://metrics-jaeger.local:8443/\nhttps://{GRAFANA}:8443/")


def close():
    pid = forward_pid()
    if pid is not None:
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        for _ in range(20):
            if not alive(pid):
                break
            time.sleep(0.1)
    PID_FILE.unlink(missing_ok=True)
