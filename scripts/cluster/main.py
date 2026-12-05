import sys

from scripts.cluster import lifecycle, ports, provision
from scripts.common import cli

USAGE = """./cluster.sh up          развернуть стенд с GPU
./cluster.sh start       запустить существующий профиль Minikube
./cluster.sh stop        остановить профиль
./cluster.sh restart     перезапустить профиль
./cluster.sh status      показать состояние стенда и загрузку модели в CUDA0
./cluster.sh ports open  открыть локальный HTTPS на 127.0.0.1:8443
./cluster.sh ports close закрыть проброс
./cluster.sh delete      удалить профиль metrics с подтверждением, сохранив volumes/"""


def main(args):
    match args:
        case ["up", *_]:
            provision.up()
        case ["start", *_]:
            lifecycle.start()
        case ["stop", *_]:
            lifecycle.stop()
        case ["restart", *_]:
            lifecycle.stop()
            lifecycle.start()
        case ["status", *_]:
            lifecycle.status()
        case ["ports", "open"]:
            ports.open_https()
        case ["ports", "close"]:
            ports.close()
        case ["delete", *_]:
            return lifecycle.delete()
        case [] | ["help" | "-h" | "--help", *_]:
            print(USAGE)
        case _:
            print(USAGE, file=sys.stderr)
            return 2


if __name__ == "__main__":
    cli(main)
