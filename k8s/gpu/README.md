# GPU

На Linux Ansible запускает NVIDIA Device Plugin на узле `llms`. Нужны драйвер NVIDIA и [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html). Для проверки регистрации GPU:

```bash
/opt/metrics-tools/bin/kubectl --context metrics -n gpu logs daemonset/nvidia-device-plugin --previous --tail=50
/opt/metrics-tools/bin/kubectl --context metrics get node metrics-m02 -o 'jsonpath={.status.allocatable.nvidia\.com/gpu}'
```

В WSL2 Ansible подготавливает `/dev/dxg` и библиотеки драйвера Windows на `metrics-m02`. Контейнер `llama` получает устройство напрямую и запускает `server-cuda12-b11434` с `CUDA0`. Привилегированный режим нужен этому контейнеру для доступа к устройству. Для GTX 1650 с 4 ГиБ VRAM сервер использует один слот генерации и подбирает число слоёв по свободной памяти. Ansible проверяет размещение весов в VRAM и выполняет пробную генерацию через сервис `llama`.

```bash
docker run --rm --gpus all ubuntu:22.04 nvidia-smi -L
/opt/metrics-tools/bin/kubectl --context metrics -n llm get pods -o wide
./cluster.sh status
```
