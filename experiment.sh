#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
export PATH="/opt/metrics-tools/bin:$PATH"
exec python3 -B -m scripts.experiment.main "$@"
