"""Subprocess helpers for the stand command-line tools."""

import subprocess
import sys

PROFILE = "metrics"
DEVNULL = subprocess.DEVNULL


class UsageError(ValueError):
    pass


def run(*args, check=True, **options):
    return subprocess.run(args, check=check, **options)


def output(*args, **options):
    return run(*args, stdout=subprocess.PIPE, encoding="utf-8", **options).stdout.rstrip("\n")


def kube(*args):
    return run("kubectl", "--context", PROFILE, *args)


def kube_output(*args, **options):
    return output("kubectl", "--context", PROFILE, *args, **options)


def cli(main):
    try:
        code = main(sys.argv[1:])
    except subprocess.CalledProcessError as error:
        code = error.returncode if error.returncode > 0 else 128 - error.returncode
    except UsageError as error:
        print(error, file=sys.stderr)
        code = 2
    except (OSError, ValueError, RuntimeError) as error:
        print(error, file=sys.stderr)
        code = 1
    except KeyboardInterrupt:
        code = 130
    raise SystemExit(code)
