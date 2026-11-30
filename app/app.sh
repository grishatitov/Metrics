#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
export PATH="/opt/metrics-tools/bin:$PATH"

usage() {
  cat <<'EOF'
bash app/app.sh list
bash app/app.sh start <metric> [limit]
bash app/app.sh start example
bash app/app.sh jobs
bash app/app.sh status <job>
bash app/app.sh stop <job> [lines]
bash app/app.sh restart <job>
bash app/app.sh logs <job> [lines]
EOF
}

kube() { kubectl --context metrics -n app "$@"; }

list() { printf '%s\n' glue mmlu gsm8k truthfulqa gaia-validation human-eval arc-agi felm; }

chart_for() {
  case "$1" in
    glue|mmlu|gsm8k|truthfulqa) printf '%s\n' lm-evaluation ;;
    gaia-validation|human-eval) printf '%s\n' inspect-evals ;;
    arc-agi|felm|example) printf '%s\n' "$1" ;;
    *) echo "Неизвестная метрика: $1" >&2; return 2 ;;
  esac
}

validate_job_name() {
  if [[ ! $1 =~ ^[a-z0-9-]+-[0-9]{14}-[0-9]+$ ]]; then
    echo 'Укажите полное имя прогона из вывода start или run.' >&2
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
    echo 'Для бенчмарка limit должен быть положительным целым числом. Пример запускается без limit.' >&2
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
  printf 'Журнал: bash app/app.sh logs %s\n' "$job"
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
  start) [[ $# -ge 2 && $# -le 3 ]] || { usage >&2; exit 2; }; start "$2" "${3:-}" ;;
  jobs) [[ $# -eq 1 ]] || { usage >&2; exit 2; }; list_jobs ;;
  status) [[ $# -eq 2 ]] || { usage >&2; exit 2; }; status "$2" ;;
  stop) [[ $# -ge 2 && $# -le 3 ]] || { usage >&2; exit 2; }; stop "$2" "${3:-}" ;;
  restart) [[ $# -eq 2 ]] || { usage >&2; exit 2; }; restart "$2" ;;
  logs) [[ $# -ge 2 && $# -le 3 ]] || { usage >&2; exit 2; }; logs "$2" "${3:-}" ;;
  list) list ;;
  help|-h|--help) usage ;;
  *) usage >&2; exit 2 ;;
esac
