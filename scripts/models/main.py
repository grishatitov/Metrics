import sys

from scripts.common import cli
from scripts.models.llama import CATALOG, start, status, stop

USAGE = """./models.sh list
./models.sh run <модель>
./models.sh stop
./models.sh status"""


def main(args):
    match args:
        case ["list"]:
            sys.stdout.write(CATALOG.read_text(encoding="utf-8"))
        case ["run", model]:
            return start(model)
        case ["stop"]:
            stop()
        case ["status"]:
            status()
        case [] | ["help" | "-h" | "--help"]:
            print(USAGE)
        case _:
            print(USAGE, file=sys.stderr)
            return 2


if __name__ == "__main__":
    cli(main)
