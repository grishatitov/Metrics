#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"

case "${1:-help}" in
  run) shift; exec bash app/app.sh start "$@" ;;
  models) [[ $# -eq 1 ]] || exit 2; exec bash models.sh list ;;
  *) exec bash app/app.sh "$@" ;;
esac
