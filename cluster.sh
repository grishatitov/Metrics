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
readonly PROJECT_DIR="$PWD"
export PATH="/opt/metrics-tools/bin:$PATH"
PROFILE=metrics
PORTS_PID=volumes/proxy/.ports.pid
PORTS_LOG=volumes/proxy/.ports.log

usage() {
  cat <<'EOF'
./cluster.sh up             установить зависимости, выделить ресурсы и развернуть стенд с GPU
bash cluster.sh start       запустить существующий профиль Minikube
bash cluster.sh stop        остановить профиль
bash cluster.sh restart     перезапустить профиль
bash cluster.sh status      показать состояние стенда и загрузку модели в CUDA0
bash cluster.sh ports open  открыть локальный HTTPS 127.0.0.1:8443
bash cluster.sh ports close закрыть проброс
bash cluster.sh delete      удалить профиль metrics с подтверждением, сохранив volumes/
EOF
}

kube() { kubectl --context "$PROFILE" "$@"; }
mini() { minikube --profile "$PROFILE" "$@"; }
tf() { terraform -chdir=terraform "$@"; }
run_ansible() (
  local playbook=$1
  shift
  export ANSIBLE_LOCAL_TEMP="${ANSIBLE_LOCAL_TEMP:-/tmp}"
  export ANSIBLE_REMOTE_TMP="${ANSIBLE_REMOTE_TMP:-${ANSIBLE_REMOTE_TEMP:-/tmp}}"
  if [[ ! -w $ANSIBLE_LOCAL_TEMP || ! -w $ANSIBLE_REMOTE_TMP ]]; then
    printf 'Ansible не может писать во временные каталоги: %s и %s. Проверьте режим монтирования и свободное место.\n' \
      "$ANSIBLE_LOCAL_TEMP" "$ANSIBLE_REMOTE_TMP" >&2
    return 1
  fi
  # Ansible при старте вызывает getcwd(). Запускаем его из каталога Linux.
  cd /
  exec ansible-playbook -i "$PROJECT_DIR/ansible/inventory.ini" \
    "$PROJECT_DIR/ansible/$playbook" "$@"
)
start_minikube() {
  mini start --mount --mount-string "$PWD/volumes:/volumes" --wait-timeout 20m
}

start() {
  if ! docker container inspect "$PROFILE" >/dev/null; then
    echo 'Профиль metrics отсутствует. Выполните bash cluster.sh up.' >&2
    return 1
  fi
  start_minikube
}

stop() {
  ports close
  mini stop
}

up() {
  if (( EUID == 0 )); then
    echo 'Запустите bash cluster.sh up от обычного пользователя Ubuntu.' >&2
    return 1
  fi
  local sudo_exe sudo_version
  local buildx_dir="${BUILDX_CONFIG:-${DOCKER_CONFIG:-$HOME/.docker}/buildx}/activity"
  # Проверяем ближайший существующий каталог, в том числе при первом запуске.
  while [[ ! -e $buildx_dir && ! -L $buildx_dir ]]; do
    buildx_dir=$(dirname -- "$buildx_dir")
  done
  if [[ ! -d $buildx_dir || ! -w $buildx_dir ]]; then
    printf 'Docker Buildx не может писать в %s. Проверьте режим монтирования Ubuntu и свободное место на диске Windows.\n' \
      "$buildx_dir" >&2
    return 1
  fi
  sudo_exe=$(command -v sudo)
  sudo_version=$("$sudo_exe" --version 2>&1)
  local -a packages=() become=()
  if ! command -v ansible-playbook >/dev/null; then
    packages+=(ansible-core)
  fi
  if [[ $sudo_version == *sudo-rs* && ! -x /usr/bin/sudo.ws ]]; then
    packages+=(sudo)
  fi
  if ((${#packages[@]})); then
    "$sudo_exe" apt-get update --error-on=any
    "$sudo_exe" apt-get -o DPkg::Lock::Timeout=600 install -y "${packages[@]}"
  fi

  # В некоторых версиях Ansible become не распознаёт приглашение sudo-rs.
  if [[ $sudo_version == *sudo-rs* ]]; then
    sudo_exe=/usr/bin/sudo.ws
  fi
  "$sudo_exe" -n -k true 2>/dev/null || become+=(--ask-become-pass)
  run_ansible host.yml -e "ansible_become_exe=$sudo_exe" "${become[@]}"
  tf init -input=false
  local -a recreate=()
  local current_gpu
  current_gpu=$(tf output -raw gpu 2>/dev/null || true)
  if [[ $current_gpu == true || $current_gpu == false ]]; then
    export TF_VAR_gpu="${TF_VAR_gpu:-$current_gpu}"
  fi

  if docker container inspect "$PROFILE" >/dev/null 2>&1 &&
     [[ -n $current_gpu && ${TF_VAR_gpu:-true} != "$current_gpu" ]]; then
    echo 'Для смены режима GPU пересоздайте профиль через bash cluster.sh delete и затем up.' >&2
    return 1
  fi

  if docker container inspect "$PROFILE" "${PROFILE}-m02" "${PROFILE}-m03" >/dev/null 2>&1; then
    if ! mini status >/dev/null; then start_minikube; fi
  elif tf output -json nodes >/dev/null 2>&1; then
    # Профиль могли удалить отдельно от Terraform.
    recreate=(-replace=terraform_data.cluster)
  fi

  tf apply -input=false -auto-approve "${recreate[@]}"
  run_ansible platform.yml
}

forward_start() {
  local pid
  nohup kubectl --context "$PROFILE" -n proxy port-forward --address "$1" \
    service/ingress-nginx-controller 8443:443 >"$PORTS_LOG" 2>&1 </dev/null &
  pid=$!
  for _ in {1..20}; do
    if grep -q 'Forwarding from' "$PORTS_LOG" && kill -0 "$pid" 2>/dev/null; then
      printf '%s\n' "$pid" >"$PORTS_PID"
      return
    fi
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
  done
  kill "$pid" 2>/dev/null || true
  cat "$PORTS_LOG" >&2
  return 1
}

probe_https() {
  local client=$1 address=$2
  shift 2
  "$client" --fail --silent --show-error --noproxy '*' --connect-timeout 2 --max-time 5 \
    --resolve "metrics-grafana.local:8443:$address" "$@" \
    https://metrics-grafana.local:8443/login >/dev/null
}

windows_web() {
  local address=127.0.0.1 cert
  cert=$(wslpath -w "$PWD/volumes/proxy/tls/tls.crt")
  local -a options=(--cacert "$cert" --retry 2 --retry-connrefused --retry-delay 1)
  # curl.exe проверяет путь именно из Windows, имена ещё не добавлены в hosts.
  if ! probe_https curl.exe "$address" "${options[@]}" 2>/dev/null; then
    if [[ $(wslinfo --networking-mode 2>/dev/null || true) == nat ]]; then
      address=$(ip -4 -o addr show dev eth0 scope global | awk 'NR == 1 {sub(/\/.*/, "", $4); print $4}')
      if [[ -n $address ]] && ! probe_https curl.exe "$address" --cacert "$cert" 2>/dev/null; then
        ports close
        forward_start "127.0.0.1,$address"
      fi
    fi
    if [[ -z $address ]] || ! probe_https curl.exe "$address" "${options[@]}"; then
      echo 'HTTPS отвечает в WSL, но недоступен из Windows. Проверьте сеть WSL по README.md.' >&2
      return 1
    fi
  fi
  if ! powershell.exe -NoProfile -ExecutionPolicy Bypass -File \
      "$(wslpath -w "$PWD/ansible/roles/host/files/windows-hosts.ps1")" -Address "$address"; then
    echo 'Записи в Windows hosts не обновлены. Повторите ports open и подтвердите запрос UAC.' >&2
    return 1
  fi
}

ports() {
  local pid=
  if [[ -f $PORTS_PID ]]; then
    read -r pid <"$PORTS_PID" || true
    if [[ ! $pid =~ ^[0-9]+$ ]] || ! kill -0 "$pid" 2>/dev/null ||
       [[ $(ps -p "$pid" -o args=) != *"kubectl --context metrics -n proxy port-forward"* ]]; then
      pid=
    fi
  fi
  case "$1" in
    open)
      if [[ -z $pid ]]; then forward_start 127.0.0.1; fi
      if ! probe_https curl 127.0.0.1 --cacert volumes/proxy/tls/tls.crt; then
        echo "Ingress не ответил через HTTPS. Журнал: $PORTS_LOG" >&2
        return 1
      fi
      if [[ -n ${WSL_DISTRO_NAME:-} ]] && command -v powershell.exe >/dev/null; then
        windows_web
      fi
      printf '%s\n' 'https://metrics-llama.local:8443/' \
        'https://metrics-jaeger.local:8443/' 'https://metrics-grafana.local:8443/'
      ;;
    close)
      if [[ -n $pid ]]; then
        kill "$pid" 2>/dev/null || true
        for _ in {1..20}; do
          kill -0 "$pid" 2>/dev/null || break
          sleep 0.1
        done
      fi
      rm -f -- "$PORTS_PID"
      ;;
    *) usage; return 2 ;;
  esac
}

case "${1:-help}" in
  up) up ;;
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  status)
    mini status
    kube get nodes -L platform.node
    kube get pods,ingress,pvc -A
    kube get pv
    printf '\nПамять модели llama.cpp на CUDA0\n'
    if ! kube -n llm logs deployment/llama -c llama --pod-running-timeout=2s 2>/dev/null \
        | grep 'CUDA0.*model buffer size'; then
      echo 'В журнале нет сведений о буфере модели на CUDA0.'
    fi
    ;;
  ports) [[ $# -eq 2 ]] || { usage >&2; exit 2; }; ports "$2" ;;
  delete)
    command -v terraform >/dev/null && command -v minikube >/dev/null
    read -r -p 'Для удаления профиля введите metrics: ' confirm
    [[ $confirm == metrics ]] || exit 1
    ports close
    docker ps -aq --filter "name=^/$PROFILE-llama-gpu$" --filter "label=metrics.profile=$PROFILE" \
      | xargs -r docker rm --force
    mini delete
    tf init -input=false
    tf destroy -input=false -auto-approve
    ;;
  help|-h|--help) usage ;;
  *) usage >&2; exit 2 ;;
esac
