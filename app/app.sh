#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
export PATH="/opt/metrics-tools/bin:$PATH"
readonly RUN_NAME='^[a-z0-9-]+-[0-9]{14}-[0-9]+$'

usage() {
  cat <<'EOF'
./methods.sh models
./methods.sh list
./methods.sh run <метод> [лимит]
./methods.sh run example
./methods.sh jobs
./methods.sh status <имя-прогона>
./methods.sh stop <имя-прогона> [число-строк]
./methods.sh restart <имя-прогона>
./methods.sh logs <имя-прогона> [число-строк]
./methods.sh clear
EOF
}

kube() { kubectl --context metrics -n app "$@"; }

with_run_lock() (
  local lock_dir="$HOME/.cache/metrics/methods"
  mkdir -p -- "$lock_dir" || return
  exec 9<"$lock_dir" || return
  flock --exclusive 9 || return
  "$@"
)

list() { printf '%s\n' glue mmlu gsm8k truthfulqa gaia-validation human-eval arc-agi felm; }

chart_for() {
  case "$1" in
    glue|mmlu|gsm8k|truthfulqa) printf '%s\n' lm-evaluation ;;
    gaia-validation|human-eval) printf '%s\n' inspect-evals ;;
    arc-agi|felm|example) printf '%s\n' "$1" ;;
    *) echo "Неизвестный метод: $1" >&2; return 2 ;;
  esac
}

validate_job_name() {
  if [[ ! $1 =~ $RUN_NAME ]]; then
    echo 'Укажите полное имя прогона из вывода ./methods.sh jobs.' >&2
    return 2
  fi
}

job_settings() {
  local job=$1 config metric limit prefix
  validate_job_name "$job" || return
  config=$(kube get "job/$job" -o jsonpath='{.metadata.labels.benchmark}{" "}{.spec.template.spec.containers[0].env[?(@.name=="LIMIT")].value}') || return
  read -r metric limit <<< "$config"
  prefix=${job%-*}
  if [[ -z $metric || ${prefix%-*} != "$metric" ]]; then
    echo "Job $job не относится к прогонам стенда." >&2
    return 2
  fi
  printf '%s %s\n' "$metric" "$limit"
}

stop_job() {
  local job=$1 conditions active
  local -a pods=()
  conditions=$(kube get "job/$job" -o jsonpath='{range .status.conditions[?(@.status=="True")]}{.type}{" "}{end}') || return
  if [[ " $conditions " == *' Complete '* || " $conditions " == *' Failed '* ]]; then
    echo "Job $job уже завершён."
    return
  fi
  kube patch "job/$job" --type=merge --patch '{"spec":{"suspend":true}}' || return
  active=$(kube get pods -l "batch.kubernetes.io/job-name=$job" \
    --field-selector='status.phase!=Succeeded,status.phase!=Failed' -o name) || return
  if [[ -n $active ]]; then
    mapfile -t pods <<< "$active"
    kube wait --for=delete --timeout=120s "${pods[@]}"
  fi
}

status() {
  local job=$1
  validate_job_name "$job" || return
  kube get "job/$job" -o wide
}

list_jobs() {
  kube get jobs --selector=benchmark --sort-by=.metadata.creationTimestamp
}

clear_results() {
  local results_dir path
  results_dir="$(pwd -P)/volumes/app/results"
  if [[ -L volumes || -L volumes/app || -L $results_dir || ( -e $results_dir && ! -d $results_dir ) ]]; then
    echo 'Ожидается обычный каталог volumes/app/results.' >&2
    return 1
  fi

  kube delete jobs --selector=benchmark --cascade=foreground \
    --ignore-not-found --wait=true --timeout=120s || return

  for path in "$results_dir"/*; do
    if [[ -d $path && ! -L $path && ${path##*/} =~ $RUN_NAME ]]; then
      rm -rf --one-file-system -- "$path" || return
    fi
  done
  echo 'Прогоны и их результаты удалены. Таблицы Grafana обновятся после сбора данных.'
}

stop() {
  local job=$1 lines=${2:-}
  validate_log_lines "$lines" || return
  job_settings "$job" >/dev/null || return
  if ! print_logs "$job" "$lines" --pod-running-timeout=1s; then
    echo "Не удалось прочитать журнал $job перед остановкой." >&2
  fi
  stop_job "$job"
}

start() {
  local metric=$1 limit=${2:-} previous=${3:-} chart job manifest
  local -a options=()
  chart=$(chart_for "$metric") || return
  if [[ -n $limit && ( ! $limit =~ ^[1-9][0-9]*$ || $metric == example ) ]]; then
    echo 'Лимит метода должен быть положительным целым числом. Пример запускается без лимита.' >&2
    return 2
  fi
  if [[ $metric == gaia-validation ]]; then
    kube get secret gaia-token >/dev/null || {
      echo 'Настройте токен GAIA по инструкции в app/inspect-evals/README.md.' >&2
      return 2
    }
  fi
  if [[ $metric != example ]]; then
    options+=(--set-string "metric=$metric,limit=$limit")
  fi
  job="$metric-$(date -u +%Y%m%d%H%M%S)-$RANDOM"
  manifest=$(helm template "$job" "app/$chart" --namespace app "${options[@]}") || return
  if [[ -n $previous ]]; then
    stop_job "$previous" || return
  fi
  if [[ $metric != example ]]; then
    mkdir -m 0777 -- "volumes/app/results/$job" || return
  fi
  printf '%s\n' "$manifest" | kube create -f - || return
  if [[ $metric != example ]]; then
    printf 'Результаты: volumes/app/results/%s\n' "$job"
  fi
  printf 'Журнал: ./methods.sh logs %s\n' "$job"
}

restart() {
  local config metric limit
  config=$(job_settings "$1") || return
  read -r metric limit <<< "$config"
  start "$metric" "$limit" "$1"
}

validate_log_lines() {
  local lines=$1
  if [[ -n $lines && ! $lines =~ ^[1-9][0-9]*$ ]]; then
    echo 'Число строк должно быть положительным целым числом.' >&2
    return 2
  fi
}

print_logs() {
  local job=$1 lines=$2
  shift 2
  if [[ $job =~ ^swe-bench-lite(-gold)?-[0-9]{14}-[0-9]+$ ]]; then
    if [[ -n $lines ]]; then
      tail -n "$lines" -- "volumes/app/results/$job/harness.log"
    else
      cat -- "volumes/app/results/$job/harness.log"
    fi
  else
    kube logs --tail="${lines:--1}" "$@" "job/$job"
  fi
}

logs() {
  local job=$1 lines=${2:-}
  validate_job_name "$job" || return
  validate_log_lines "$lines" || return
  print_logs "$job" "$lines" -f --pod-running-timeout=5m
}

case "${1:-help}" in
  start) [[ $# -ge 2 && $# -le 3 ]] || { usage >&2; exit 2; }; with_run_lock start "$2" "${3:-}" ;;
  clear) [[ $# -eq 1 ]] || { usage >&2; exit 2; }; with_run_lock clear_results ;;
  jobs) [[ $# -eq 1 ]] || { usage >&2; exit 2; }; list_jobs ;;
  status) [[ $# -eq 2 ]] || { usage >&2; exit 2; }; status "$2" ;;
  stop) [[ $# -ge 2 && $# -le 3 ]] || { usage >&2; exit 2; }; stop "$2" "${3:-}" ;;
  restart) [[ $# -eq 2 ]] || { usage >&2; exit 2; }; with_run_lock restart "$2" ;;
  logs) [[ $# -ge 2 && $# -le 3 ]] || { usage >&2; exit 2; }; logs "$2" "${3:-}" ;;
  list) list ;;
  help|-h|--help) usage ;;
  *) usage >&2; exit 2 ;;
esac
