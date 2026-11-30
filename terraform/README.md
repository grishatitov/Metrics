# Terraform

| Файл | Содержимое |
| --- | --- |
| `variables.tf` | Профиль ресурсов по архитектуре, режим GPU и версия Kubernetes |
| `main.tf` | Создание узлов Minikube и применение лимитов CPU/RAM в Docker |
| `outputs.tf` | Имена узлов и режим GPU для Ansible |
| State | `volumes/terraform/terraform.tfstate` |

```bash
export PATH="/opt/metrics-tools/bin:$PATH"
terraform -chdir=terraform init
terraform -chdir=terraform plan
terraform -chdir=terraform output nodes
```

`core`, `llms` и `apps` используют 2, 4 и 6 CPU, 10, 20 и 10 ГиБ памяти. Параметр `--disk-size` Minikube общий для трёх узлов. Драйвер Docker хранит данные на общем диске, поэтому 50/200/200 ГиБ — бюджеты для расчёта места. Размеры PV тоже описывают ёмкость, а квоты hostPath определяет файловая система хоста. llama.cpp работает на `llms`.

В WSL2 выделение GPU поду на `llms` настраивает Ansible. Для перехода с прежнего отдельного контейнера запустите `./cluster.sh up` на существующем профиле.

Удаление выполняет `./cluster.sh delete`. После изменения переменной Terraform `gpu` или версии Kubernetes пересоздайте профиль этой командой и снова выполните `up`.
