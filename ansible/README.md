# Ansible

| Файл | Содержимое |
| --- | --- |
| `host.yml` | Пакеты Ubuntu, Minikube, kubectl, Helm, Terraform, Docker |
| `platform.yml` | Метки узлов, зависимости Helm, тома, TLS, развёртывание и загрузка образов |
| `inventory.ini` | Локальный запуск в Ubuntu или WSL2 |

Обе playbook запускает `./cluster.sh up`. Terraform между ними выделяет ресурсы и передаёт в playbook имена узлов и режим GPU. Бинарники находятся в `/opt/metrics-tools/bin`, этот путь добавляют оба скрипта.

`up` загружает образы оценки и песочницы командой `minikube image load`. CUDA-образ подготавливается при запуске соответствующего метода с `gpu`.

В Ubuntu роль устанавливает Docker и добавляет пользователя в группу `docker`. При первом добавлении начните новую сессию. В WSL2 используется Docker Desktop с WSL integration. Для режима GPU сначала настройте NVIDIA на хосте.

## Требования к запуску

Запускайте команды из корня проекта под обычным пользователем Ubuntu 26.04.1 LTS x86_64. Поддерживается WSL2. В WSL запустите Docker Desktop, включите WSL integration для Ubuntu и проверьте `docker info`. Для проекта на диске Windows включите опцию [metadata в настройках автомонтирования WSL](https://learn.microsoft.com/windows/wsl/wsl-config#automount-settings), чтобы работали права каталогов.

Выделите Docker 12 логических CPU и минимум 40 ГиБ памяти с запасом на Docker и ОС. Бюджеты диска и ограничения драйвера указаны в [terraform/README.md](../terraform/README.md). Для запуска на NVIDIA нужны драйвер и доступ к GPU в Docker. Для обычной Ubuntu используется [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html).

При первом развёртывании без флагов используется Qwen3.5-4B Q4_K_M. Повторный запуск сохраняет параметр GPU профиля Terraform и модель, если она есть в каталоге. Для модели, исключённой из каталога, выбирается Qwen3.5-4B. В WSL2 Ansible подготавливает драйвер GPU на `metrics-m02` и запускает llama.cpp как под на этом узле. Перед вызовом `METRICS_MODEL=Llama-3.2-3B-Instruct bash cluster.sh up` дождитесь завершения текущих прогонов.

На Ubuntu с `sudo-rs` скрипт для привилегированных задач Ansible выбирает `/usr/bin/sudo.ws` и при необходимости устанавливает пакет `sudo`. Пароль учётной записи Ubuntu вводится в терминале. Системный выбор `sudo` скрипт не переключает.

## Ошибка Read-only file system в WSL2

`cluster.sh up` использует `/tmp` для временных файлов Ansible. Docker Buildx хранит состояние в `~/.docker/buildx` по умолчанию. Если запись в этот каталог недоступна, `up` останавливается перед развёртыванием.

```bash
findmnt -T "$HOME" -no TARGET,SOURCE,OPTIONS
findmnt -T "$HOME/.docker/buildx/activity" -no TARGET,SOURCE,OPTIONS
df -h "$HOME" /tmp /mnt/c
```

Если диск Windows заполнен, освободите место. Сохраните работу в WSL, закройте Docker Desktop, выполните `wsl --shutdown` в PowerShell и снова запустите Docker Desktop и Ubuntu. Если в выводе `findmnt` по-прежнему есть опция `ro`, проверьте диск дистрибутива по инструкции Microsoft. [Восстановление диска WSL](https://learn.microsoft.com/en-us/windows/wsl/disk-space#read-only-fallback-error)
