#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
export PATH="/opt/metrics-tools/bin:$PATH"
readonly CATALOG=k8s/llm/models.yaml

usage() {
  cat <<'EOF'
./models.sh list
./models.sh run <модель>
./models.sh stop
./models.sh status
EOF
}

kube() { kubectl --context metrics -n llm "$@"; }

upgrade() {
  helm --kube-context metrics -n llm upgrade llm k8s/llm \
    --reuse-values --atomic --wait --timeout 20m "$@"
}

run() {
  local model=$1 quantization weights
  if ! awk -v model="$model" '$1 == model ":" {found=1} END {exit !found}' "$CATALOG"; then
    printf 'Модель %s отсутствует в каталоге. См. ./models.sh list.\n' "$model" >&2
    return 2
  fi
  quantization=$(awk '$1 == "quantization:" {print $2; exit}' k8s/llm/values.yaml)
  weights="volumes/llm/llama/$model-$quantization.gguf"
  if [[ ! -s $weights ]]; then
    printf 'Файл %s отсутствует или пуст. Выполните ./cluster.sh up.\n' "$weights" >&2
    return 1
  fi
  upgrade --set llama.replicas=1 \
    --set-string "llama.model.name=$model,llama.model.quantization=$quantization"
  printf 'llama.cpp готов. Модель — %s.\n' "$model"
}

stop() {
  upgrade --set llama.replicas=0
  kube wait --for=delete pod -l app=llama --timeout=5m
  printf 'llama.cpp остановлен.\n'
}

status() {
  local model state replicas ready
  model=$(kube get service/llama -o 'jsonpath={.metadata.annotations.metrics\.io/model}')
  state=$(kube get deployment/llama -o 'jsonpath={.spec.replicas}{"|"}{.status.readyReplicas}')
  IFS='|' read -r replicas ready <<< "$state"
  printf 'Выбранная модель — %s\nГотовых реплик — %s/%s\n' "$model" "${ready:-0}" "$replicas"
  if [[ $replicas == 0 ]]; then
    printf 'llama.cpp остановлен.\n'
  elif [[ ${ready:-0} == 0 ]]; then
    printf 'llama.cpp пока не готов принимать запросы.\n'
  elif ! kube logs deployment/llama -c llama --pod-running-timeout=2s 2>/dev/null \
    | grep -E 'CUDA[0-9]+(_Mapped)?[[:space:]]+model buffer size'; then
    printf 'В журнале нет сведений о весах в памяти CUDA.\n'
  fi
}

case "${1:-help}:$#" in
  list:1) cat "$CATALOG" ;;
  run:2) run "$2" ;;
  stop:1) stop ;;
  status:1) status ;;
  help:0|help:1|-h:1|--help:1) usage ;;
  *) usage >&2; exit 2 ;;
esac
