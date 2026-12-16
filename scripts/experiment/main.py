"""Command-line entry point for the evaluation experiment."""

import argparse
from scripts.common import cli


def main(argv):
    parser = argparse.ArgumentParser(
        description="Последовательный эксперимент оценки моделей",
        usage=("experiment.sh run [модель] [имя-прогона] [температура] [лимит]\n"
               "       experiment.sh {stop,status} [модель] [имя-прогона]\n"
               "       experiment.sh {clear,distilation}"),
        epilog="Температура по умолчанию — 0. Имя прогона — полное имя Job.",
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

    from scripts.methods.jobs import RUN_NAME
    from scripts.models.llama import model_ids

    model = targets.pop(0) if targets and targets[0] in model_ids() else None
    name = targets.pop(0) if targets and RUN_NAME.fullmatch(targets[0]) else None
    if args.action != "run":
        if targets:
            parser.error("Укажите модель из ./models.sh list и полное имя Job из ./methods.sh jobs.")
        return execute(args.action, model, name, None)

    from scripts.methods.runs import POSITIVE_INTEGER, TEMPERATURE

    if len(targets) > 2:
        parser.error("Укажите модель из ./models.sh list и полное имя Job из ./methods.sh jobs.")
    temperature = targets[0] if targets else "0"
    limit_text = targets[1] if len(targets) == 2 else ""
    if not TEMPERATURE.fullmatch(temperature):
        parser.error("Температура должна быть неотрицательным числом.")
    if limit_text and not POSITIVE_INTEGER.fullmatch(limit_text):
        parser.error("Лимит должен быть положительным целым числом.")
    if "." in temperature:
        temperature = temperature.rstrip("0").rstrip(".")
    try:
        limit = int(limit_text) if limit_text else None
    except ValueError:
        parser.error("Лимит должен быть положительным целым числом.")
    return execute("run", model, name, limit, temperature=temperature)


if __name__ == "__main__":
    cli(main)
