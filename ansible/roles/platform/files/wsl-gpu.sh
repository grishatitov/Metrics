#!/usr/bin/env bash
set -euo pipefail

node=$1
target=/opt/metrics-wsl/driver
if [[ ! -c /dev/dxg || ! -r /usr/lib/wsl/lib/libcuda.so.1 || ! -r /usr/lib/wsl/lib/libdxcore.so || ! -d /usr/lib/wsl/drivers ]]; then
  echo 'В WSL2 недоступны /dev/dxg или библиотеки драйвера Windows.' >&2
  exit 1
fi

driver_version=$(sha256sum /usr/lib/wsl/lib/libcuda.so.1 /usr/lib/wsl/lib/libdxcore.so)
installed=$(docker exec "$node" cat "$target/version" 2>/dev/null || true)
if [[ $driver_version != "$installed" ]]; then
  docker exec "$node" mkdir -p "$target"
  docker cp /usr/lib/wsl/drivers "$node:$target/"
  docker cp /usr/lib/wsl/lib "$node:$target/"
  printf '%s\n' "$driver_version" | docker exec -i "$node" tee "$target/version" >/dev/null
fi

# Minikube запускает узел Docker с доступом к устройствам того же ядра WSL2.
docker exec -i "$node" tee /opt/metrics-wsl/dxg.sh >/dev/null <<'EOF'
#!/bin/sh
set -eu
[ -c /dev/dxg ] && exit 0
IFS=: read -r major minor </sys/class/misc/dxg/dev
mknod -m 0666 /dev/dxg c "$major" "$minor"
EOF
docker exec -i "$node" tee /etc/systemd/system/metrics-wsl-gpu.service >/dev/null <<'EOF'
[Unit]
Description=WSL GPU device for Minikube
Before=kubelet.service

[Service]
Type=oneshot
ExecStart=/bin/sh /opt/metrics-wsl/dxg.sh

[Install]
WantedBy=multi-user.target
EOF
docker exec "$node" systemctl daemon-reload
docker exec "$node" systemctl enable --now metrics-wsl-gpu.service
docker exec "$node" test -c /dev/dxg
