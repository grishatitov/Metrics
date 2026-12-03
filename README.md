# Стенд оценки моделей

Локальный стенд оценки моделей в профиле Minikube `metrics`.

## Сервер

| Параметр | Значение |
| --- | --- |
| CPU | Intel Core i5-11400F, 12 потоков |
| RAM | 40 ГиБ |
| Диск | 450 ГиБ |
| GPU | NVIDIA GeForce GTX 1650, 4 ГиБ VRAM |
| ОС хоста | Ubuntu 26.04.1 LTS или Windows 11 с Ubuntu 26.04.1 LTS в WSL2 и Docker Desktop |

## Узлы

| Узел | `platform.node` | CPU | RAM | Бюджет диска | VRAM | Назначение |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `metrics` | `core` | 2 | 10 ГиБ | 50 ГиБ | 0 | Управление кластером, Ingress, мониторинг и SearXNG |
| `metrics-m02` | `llms` | 4 | 20 ГиБ | 200 ГиБ | 4096 МиБ | llama.cpp и задания оценки в режиме GPU |
| `metrics-m03` | `apps` | 6 | 10 ГиБ | 200 ГиБ | 0 | Задания оценки |

Настройки узлов заданы в [`terraform/variables.tf`](terraform/variables.tf). Диск Docker общий для трёх узлов.

## Namespace

| Namespace | Узлы | Сервисы | Внутренние адреса |
| --- | --- | --- | --- |
| `proxy` | `core` | Ingress NGINX | `ingress-nginx-controller.proxy.svc.cluster.local:443` |
| `logs` | `core`, Node Exporter на всех узлах | Grafana, Prometheus, Prometheus Operator, Jaeger, kube-state-metrics и Node Exporter | `logs-grafana.logs.svc.cluster.local:80`, `logs-prometheus.logs.svc.cluster.local:9090`, `jaeger.logs.svc.cluster.local:16686` (UI), `:4317` и `:4318` (OTLP) |
| `llm` | `llms` | llama.cpp | `http://llama.llm.svc.cluster.local:8080/v1` |
| `gpu` | `llms` | NVIDIA Device Plugin в обычном Linux | — |
| `web` | `core` | Метапоиск SearXNG | `http://searxng.web.svc.cluster.local:8080` |
| `app` | `apps`, `llms` для заданий с GPU | LM Evaluation Harness, Inspect Evals, ARC-AGI, FELM, Semantic Entropy, ReasonerRank и пример пользовательского приложения | — |
| `app-sandbox` | `apps` | Изолированные поды для GAIA и HumanEval | — |

## Запуск

В WSL2 включите интеграцию Ubuntu в Docker Desktop. Подробнее в [требованиях к запуску](ansible/README.md#требования-к-запуску).

Из корня проекта в Ubuntu:

```bash
./cluster.sh up
```

При первом запуске Ansible скачивает все модели из каталога, а llama.cpp запускает Qwen3.5-4B Q4_K_M. Файлы моделей и результаты хранятся в [volumes/](volumes/README.md).

llama.cpp поддерживает только 1 активную модель.

## Команды

| Действие | Команда |
| --- | --- |
| Развернуть или обновить стенд | `./cluster.sh up` |
| Развернуть новый профиль на CPU | `TF_VAR_gpu=false ./cluster.sh up` |
| Показать каталог моделей | `./models.sh list` |
| Запустить или переключить модель | `./models.sh run <модель>` |
| Остановить активную модель | `./models.sh stop` |
| Показать выбранную модель и готовность llama.cpp | `./models.sh status` |
| Запустить профиль | `./cluster.sh start` |
| Остановить профиль | `./cluster.sh stop` |
| Перезапустить профиль | `./cluster.sh restart` |
| Показать состояние стенда и загрузку модели в CUDA0 | `./cluster.sh status` |
| Открыть локальный HTTPS | `./cluster.sh ports open` |
| Закрыть HTTPS | `./cluster.sh ports close` |
| Удалить профиль с подтверждением, сохранив `volumes/` | `./cluster.sh delete` |
| Показать методы оценки | `./methods.sh list` |
| Показать список прогонов и их состояние | `./methods.sh jobs` |
| Запустить метод оценки | `./methods.sh run <метод> [лимит]` |
| Выбрать устройство для Semantic Entropy или ReasonerRank | `./methods.sh run <метод> [лимит] [cpu\|gpu]` |
| Показать состояние прогона | `./methods.sh status <имя-прогона>` |
| Показать журнал | `./methods.sh logs <имя-прогона> [число-строк]` |
| Вывести журнал и остановить прогон | `./methods.sh stop <имя-прогона> [число-строк]` |
| Запустить прогон заново | `./methods.sh restart <имя-прогона>` |
| Удалить все прогоны и их результаты | `./methods.sh clear` |

## Веб-интерфейсы

После `./cluster.sh ports open` откройте нужный адрес. В WSL подтвердите запрос UAC, если он появится. Настройка [hosts и локального сертификата](k8s/proxy/README.md#доступ-из-браузера) описана в документации Ingress.

| Интерфейс | Адрес |
| --- | --- |
| llama.cpp | [https://metrics-llama.local:8443/](https://metrics-llama.local:8443/) |
| Jaeger | [https://metrics-jaeger.local:8443/](https://metrics-jaeger.local:8443/) |
| Grafana | [https://metrics-grafana.local:8443/](https://metrics-grafana.local:8443/) |
| Нагрузка стенда и llama.cpp | [Metrics overview](https://metrics-grafana.local:8443/d/metrics-overview/metrics-overview) |
| Результаты методов оценки | [Metrics benchmarks](https://metrics-grafana.local:8443/d/metrics-benchmarks/metrics-benchmarks) |

Логин Grafana — `admin`. Получение пароля описано в [документации мониторинга](k8s/logs/README.md).

## Документация

- [Архитектура стенда](<Архитектура стенда.jpg>)
- [Методы оценки и примеры запуска](app/README.md)
- [GPU и llama.cpp](k8s/gpu/README.md)
- [Ansible и диагностика запуска](ansible/README.md)
- [Ресурсы Terraform](terraform/README.md) и [Helm-чарты](k8s/README.md)
- [Источники моделей ИИ](<models.md>)
- [Источники инструментов оценки ИИ](<tools.md>)
