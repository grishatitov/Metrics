import hashlib
import os
import signal
import stat
from pathlib import Path

PROC = Path("/proc")
RUNTIME = Path("/tmp")


def lock_directory():
    project = hashlib.sha256(os.fsencode(Path.cwd())).hexdigest()
    directory = RUNTIME / f"metrics-experiment-{os.getuid()}-{project}"
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise RuntimeError(f"Недоступен служебный каталог эксперимента — {directory}")
    return directory


def worker_state(process, root):
    try:
        if (process / "cwd").readlink() != Path.cwd():
            return None
        args = (process / "cmdline").read_bytes().split(b"\0")
        command = args[args.index(b"-m") + 1:]
        if len(command) >= 3 and command[0] == b"scripts.experiment.runner" and command[1].isdigit():
            path = Path(os.fsdecode(command[2])).resolve()
            if path.parent.parent == root.resolve() and (path.name == "state.json" or path.match("state-*.json")):
                return path
    except (OSError, ValueError):
        pass
    return None


def workers(root):
    return sorted(int(process.name) for process in PROC.iterdir()
                  if process.name.isdecimal() and worker_state(process, root))


def stop_worker(pid, root):
    try:
        # A pidfd stays bound to the same process even if the numeric PID is reused.
        fd = os.pidfd_open(pid)
        try:
            path = worker_state(PROC / str(pid), root)
            if path is None:
                return False
            # Workers started by earlier versions write a marker in this directory.
            if not path.parent.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
            signal.pidfd_send_signal(fd, signal.SIGTERM)
            return True
        finally:
            os.close(fd)
    except ProcessLookupError:
        return False
