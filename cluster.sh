#!/usr/bin/env bash
set -euo pipefail
script_path=$0
if [[ $script_path != /* ]]; then
  script_path=$PWD/$script_path
fi
if ! cd / || ! cd -P -e -- "$(dirname -- "$script_path")"; then
  echo 'Каталог проекта недоступен. Перейдите в него заново по абсолютному пути.' >&2
  exit 1
fi

export PATH="/opt/metrics-tools/bin:$PATH"
exec python3 -B -m scripts.cluster.main "$@"
