"""Command-line entry point for the evaluation experiment."""

import argparse
import re

from scripts.common import cli


def main(argv):
    parser = argparse.ArgumentParser(
        description="Последовательный эксперимент оценки моделей",
        usage=("experiment.sh {run,stop,status} [модель] [имя-прогона] [лимит]\n"
               "       experiment.sh {clear,distilation}"),
        epilog="Лимит доступен для run. Имя прогона — полное имя Job.",
    )
    parser.add_argument("action", choices=("run", "stop", "status", "clear", "distilation"))
    parser.add_argument("targets", nargs="*", metavar="аргумент")
    args = parser.parse_args(argv)
    targets = args.targets
    if args.action == "distilation":
        if targets:
            parser.error("Команда distilation выполняется без аргументов.")
        from .distilation import export_tables

        return export_tables()

    from .control import execute

    if args.action == "clear":
        if targets:
            parser.error("Команда clear выполняется без аргументов.")
        return execute("clear", None, None, None)

    limit = None
    if args.action == "run" and targets and re.fullmatch(r"[+-]?[0-9]+", targets[-1]):
        try:
            limit = int(targets.pop())
        except ValueError:
            parser.error("Лимит должен быть положительным целым числом.")
        if limit < 1:
            parser.error("Лимит должен быть положительным целым числом.")

    from scripts.methods.jobs import RUN_NAME
    from scripts.models.llama import model_ids

    model = targets.pop(0) if targets and targets[0] in model_ids() else None
    if len(targets) > 1 or (targets and not RUN_NAME.fullmatch(targets[0])):
        parser.error("Укажите модель из ./models.sh list и полное имя Job из ./methods.sh jobs.")
    execute(args.action, model, targets[0] if targets else None, limit)


if __name__ == "__main__":
    cli(main)
