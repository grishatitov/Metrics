import sys

from scripts.common import cli
from scripts.methods import jobs, runs
from scripts.models.main import main as models

USAGE = """./models.sh list
./methods.sh list
./methods.sh run <метод> [лимит]
./methods.sh run <semantic-entropy|reasoner-rank> [лимит] [cpu|gpu]
./methods.sh run example
./methods.sh jobs
./methods.sh status <имя-прогона>
./methods.sh stop <имя-прогона> [число-строк]
./methods.sh restart <имя-прогона>
./methods.sh logs <имя-прогона> [число-строк]
./methods.sh clear"""


def main(args):
    match args:
        case ["run" | "start", method, *options] if len(options) <= 2:
            with jobs.locked_runs():
                runs.start(runs.cli_settings(method, *options))
        case ["clear"]:
            with jobs.locked_runs():
                jobs.clear_results()
        case ["jobs"]:
            jobs.list_jobs()
        case ["status", job]:
            jobs.status(job)
        case ["stop", job, *lines] if len(lines) <= 1:
            jobs.stop(job, *lines)
        case ["restart", job]:
            with jobs.locked_runs():
                runs.restart(job)
        case ["logs", job, *lines] if len(lines) <= 1:
            jobs.logs(job, *lines)
        case ["list", *_]:
            runs.list_methods()
        case ["models"]:
            return models(["list"])
        case [] | ["help" | "-h" | "--help", *_]:
            print(USAGE)
        case _:
            print(USAGE, file=sys.stderr)
            return 2


if __name__ == "__main__":
    cli(main)
