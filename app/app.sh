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
./methods.sh run <semantic-entropy|reasoner-rank> [лимит] [cpu|gpu]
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

list() {
  printf '%s\n' glue mmlu gsm8k truthfulqa gaia-validation human-eval arc-agi felm \
    semantic-entropy reasoner-rank
}

chart_for() {
  case "$1" in
    glue|mmlu|gsm8k|truthfulqa) printf '%s\n' lm-evaluation ;;
    gaia-validation|human-eval) printf '%s\n' inspect-evals ;;
    arc-agi|felm|example|reasoner-rank) printf '%s\n' "$1" ;;
    semantic-entropy) printf '%s\n' sematic-entropy ;;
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
  local job=$1 config metric prefix
  validate_job_name "$job" || return
  config=$(kube get "job/$job" -o jsonpath='{.metadata.labels.benchmark}{"|"}{.spec.template.spec.containers[0].env[?(@.name=="LIMIT")].value}{"|"}{.spec.template.spec.containers[0].env[?(@.name=="METRICS_AUX_DEVICE")].value}') || return
  metric=${config%%|*}
  prefix=${job%-*}
  if [[ -z $metric || ${prefix%-*} != "$metric" ]]; then
    echo "Job $job не относится к прогонам стенда." >&2
    return 2
  fi
  printf '%s\n' "$config"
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
  local metric=$1 limit=$2 device=$3 previous=${4:-} chart job manifest wsl_volume gpu_info gpu_node gpu_slots image image_id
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
  case "$metric" in
    semantic-entropy|reasoner-rank)
      device=${device:-cpu}
      case "$device" in
        cpu|gpu) options+=(--set-string "auxDevice=$device") ;;
        *) echo 'Устройство дополнительных моделей должно быть cpu или gpu.' >&2; return 2 ;;
      esac
      ;;
    *)
      if [[ -n $device ]]; then
        echo 'Выбор устройства доступен для semantic-entropy и reasoner-rank.' >&2
        return 2
      fi
      ;;
  esac
  if [[ $device == gpu ]]; then
    gpu_info=$(kubectl --context metrics get nodes -l platform.node=llms \
      -o 'jsonpath={.items[0].metadata.name}{"|"}{.items[0].status.allocatable.nvidia\.com/gpu}') || return
    IFS='|' read -r gpu_node gpu_slots <<< "$gpu_info"
    if [[ -z $gpu_node ]]; then
      echo 'В профиле metrics не найден узел llms.' >&2
      return 2
    fi
    wsl_volume=$(kubectl --context metrics -n llm get deployment/llama \
      -o jsonpath='{.spec.template.spec.volumes[?(@.name=="wsl-dxg")].name}') || return
    if [[ $wsl_volume == wsl-dxg ]]; then
      options+=(--set wslGPU=true)
    else
      if [[ ! $gpu_slots =~ ^[0-9]+$ ]] || (( gpu_slots < 2 )); then
        echo 'Для совместного запуска с llama.cpp нужны два ресурса GPU на llms. Обновите GPU-профиль командой ./cluster.sh up.' >&2
        return 2
      fi
    fi
    image="metrics-$metric:cuda"
    options+=(--set-string "gpuImage=$image")
  fi
  if [[ $metric == reasoner-rank ]]; then
    options+=(--set-file "modelCatalog=k8s/llm/models.yaml")
  fi
  job="$metric-$(date -u +%Y%m%d%H%M%S)-$RANDOM"
  manifest=$(helm template "$job" "app/$chart" --namespace app "${options[@]}") || return
  if [[ $device == gpu ]]; then
    docker build --tag "$image" --build-arg TORCH_VARIANT=cu126 "app/$chart" >&2 || return
    image_id=$(docker image inspect --format '{{.Id}}' "$image") || return
    if [[ $image_id != "$(docker exec "$gpu_node" docker image inspect --format '{{.Id}}' "$image" 2>/dev/null)" ]]; then
      docker image save "$image" | docker exec -i "$gpu_node" docker image load >&2 || return
    fi
  fi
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

start_from_cli() {
  local metric=$1 limit=${2:-} device=${3:-}
  if [[ $limit == cpu || $limit == gpu ]] && [[ $# -eq 2 ]]; then
    device=$limit
    limit=
  fi
  if [[ $metric == semantic-entropy || $metric == reasoner-rank ]]; then
    device=${device:-${METRICS_AUX_DEVICE:-cpu}}
  fi
  with_run_lock start "$metric" "$limit" "$device"
}

restart() {
  local config metric limit device
  config=$(job_settings "$1") || return
  IFS='|' read -r metric limit device <<< "$config"
  start "$metric" "$limit" "$device" "$1"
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
  start) [[ $# -ge 2 && $# -le 4 ]] || { usage >&2; exit 2; }; shift; start_from_cli "$@" ;;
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
