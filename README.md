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

Сценарии управления стендом используют Python 3.10 или новее в Ubuntu.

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
| Запустить Python-пример | `./methods.sh run example` |
| Задать температуру генерации для отдельного прогона | `METRICS_TEMPERATURE=0.5 ./methods.sh run <метод>` |
| Выбрать устройство для Semantic Entropy или ReasonerRank | `./methods.sh run <метод> [лимит] [cpu\|gpu]` |
| Показать состояние прогона | `./methods.sh status <имя-прогона>` |
| Показать журнал | `./methods.sh logs <имя-прогона> [число-строк]` |
| Вывести журнал и остановить прогон | `./methods.sh stop <имя-прогона> [число-строк]` |
| Запустить прогон заново | `./methods.sh restart <имя-прогона>` |
| Удалить все прогоны и их результаты | `./methods.sh clear` |
| Запустить или продолжить эксперимент в фоне | `./experiment.sh run [модель] [имя-прогона] [температура] [лимит]` |
| Запросить остановку эксперимента | `./experiment.sh stop [модель] [имя-прогона]` |
| Показать прогресс эксперимента | `./experiment.sh status [модель] [имя-прогона]` |
| Собрать таблицы результатов в CSV | `./experiment.sh distilation` |
| Очистить результаты эксперимента | `./experiment.sh clear` |

## Веб-интерфейсы

После `./cluster.sh ports open` откройте нужный адрес. В WSL подтвердите запрос UAC, если он появится. Настройка [hosts и локального сертификата](k8s/proxy/README.md#доступ-из-браузера) описана в документации Ingress.

| Интерфейс | Адрес |
| --- | --- |
| llama.cpp | [https://metrics-llama.local:8443/](https://metrics-llama.local:8443/) |
| Jaeger | [https://metrics-jaeger.local:8443/](https://metrics-jaeger.local:8443/) |
| Grafana | [https://metrics-grafana.local:8443/](https://metrics-grafana.local:8443/) |
| Нагрузка стенда и llama.cpp | [Общая информация о кластере](https://metrics-grafana.local:8443/d/metrics-overview/metrics-overview) |
| Результаты методов оценки | [Метрики методов оценки ИИ](https://metrics-grafana.local:8443/d/metrics-benchmarks/metrics-benchmarks) |
| Оценки и аппаратные ресурсы эксперимента | [Результаты эксперимента](https://metrics-grafana.local:8443/d/metrics-experiment/metrics-experiment) |

Логин Grafana — `admin`. Получение пароля описано в [документации мониторинга](k8s/logs/README.md).

## Запуск оценки моделей

После развёртывания стенда команда `./methods.sh run` создаёт Job в namespace `app` на узле `apps`. Semantic Entropy и ReasonerRank в режиме GPU запускаются на `llms`. Результаты сохраняются в `volumes/app/results/<имя-прогона>`.

- [LM Evaluation Harness](app/lm-evaluation/README.md)
- [Inspect Evals](app/inspect-evals/README.md)
- [ARC-AGI-1](app/arc-agi/README.md)
- [FELM](app/felm/README.md)
- [Semantic Entropy](app/sematic-entropy/README.md)
- [ReasonerRank](app/reasoner-rank/README.md)
- [Python-пример](app/example/README.md)

Без лимита запускается полная выборка. Для `status`, `logs`, `stop` и `restart` используйте полное имя Job из вывода команды запуска. `logs` выводит журнал и следит за новыми строками. `stop` читает журнал один раз перед приостановкой Job. Если передать число строк, обе команды выводят только последние строки журнала.

Команда `./methods.sh clear` удаляет Job прогонов, включая активные, и их каталоги результатов. Таблицы методов в Grafana обновляются после следующего опроса Prometheus. Исторические отсчёты хранятся до истечения срока хранения.

### Устройство дополнительных моделей

Semantic Entropy и ReasonerRank по умолчанию запускают дополнительные модели на CPU. В режиме GPU скрипт собирает CUDA-образ метода и загружает его на `llms`. Устройство можно задать последним аргументом или переменной `METRICS_AUX_DEVICE`. Аргумент имеет приоритет, а `restart` использует устройство исходного задания.

```bash
./methods.sh run semantic-entropy 10 cpu
./methods.sh run reasoner-rank 10 gpu
METRICS_AUX_DEVICE=gpu ./methods.sh run semantic-entropy 10
```

## Эксперимент

Эксперимент последовательно запускает десять методов для каждой выбранной модели при одной температуре. По умолчанию используются все три модели и температура `0`, то есть 30 заданий. Температура должна быть неотрицательной. Контекст llama.cpp составляет 8192 токена, дополнительные модели работают на CPU. Для GAIA нужен токен доступа. [Настройка GAIA](app/inspect-evals/README.md)

Чтобы указать лимит, поставьте перед ним температуру. Новый эксперимент без лимита использует полную выборку. Повтор по имени Job без нового лимита использует лимит исходного задания.

| Действие | Пример |
| --- | --- |
| Запустить все модели с полной выборкой при температуре 0 | `./experiment.sh run` |
| Запустить все модели при температуре 0.5 | `./experiment.sh run 0.5` |
| Ограничить выборку каждого задания одной записью | `./experiment.sh run 0 1` |
| Запустить только Qwen3.5-4B с лимитом 20 | `./experiment.sh run Qwen3.5-4B 0 20` |
| Повторить один GLUE при температуре 0 с исходным лимитом | `./experiment.sh run glue-20261205085054-42986745` |
| Повторить GLUE на Qwen3.5-4B при температуре 0.5 с лимитом 20 | `./experiment.sh run Qwen3.5-4B glue-20261205085054-42986745 0.5 20` |
| Показать прогон | `./experiment.sh status glue-20261205085054-42986745` |
| Остановить прогон | `./experiment.sh stop glue-20261205085054-42986745` |

Под окном прогона метода оценки стоит понимать значение в секундах, вычисляемое по формуле (1):

$$W = t + t_{buf}, \tag{1}$$

где $t$ — длительность прогона в секундах,
$t_{buf}$ — запас времени на сбор метрик в секундах.

Чтобы ограничить объём данных при сборке метаметрик около 4000 точками на ряд за прогон используется расчет шага в секундах по формуле (2).

$$\Delta t = \max(t_{min}, \lceil W / N \rceil), \tag{2}$$

где $t_{min}$ — минимальная длинна шага в секундах,
$N$ — количество точек-замеров.

Для эксперимента $N = 4000$, $t_{min} = 15$, $t_{buf} = 35$. При данных параметрах $\Delta t = 15$ при прогонах по времени до 16 часа 39 минуты 25 секунды включительно. Для более длительных прогонов шаг увеличивается по формуле.

При экспорте CSV команда `./experiment.sh distilation` исключает замеры за пределами допустимых значений. Пределы VRAM, RAM и CPU определяются по параметрам узлов в [terraform/variables.tf](terraform/variables.tf). Для загрузки GPU допустим диапазон от 0 до 100%. Если допустимых данных для показателя нет, его ячейка в CSV остаётся пустой.

## Результаты

Каталог результатов называется так же, как модель в списке `./models.sh list`. При запуске всех моделей общий план хранится в каталоге первой модели, а результаты каждого Job — в каталоге его модели.

| Путь | Содержимое |
| --- | --- |
| `volumes/app/results/<job>/` | Результаты и журналы отдельных методов |
| `volumes/app/experiments/<модель>/state.json` | План, лимиты выборок, прогресс и активное задание |
| `volumes/app/experiments/<модель>/<job>/result.json` | Копия числовых оценок метода |
| `volumes/app/experiments/<модель>/<job>/resources.json` | Модель, метод, температура, лимит выборки, итог задания и сводка ресурсов |
| `volumes/app/experiments/<модель>/<job>/samples.json` | Выборки Prometheus за время прогона и запросы для расчёта сводки |

Сводка ресурсов включает длительность прогона, время CPU и пиковую RAM задания и llama.cpp, пиковые загрузку GPU и VRAM, число входных и сгенерированных токенов, пиковую скорость их обработки и объём файлов результатов на диске. Для GAIA и HumanEval также учитываются CPU и RAM песочницы.

Результаты эксперемента на целеовой машине представлены в [Проведенный эксперимент](result/README.md)

`./experiment.sh distilation` строит таблицы из `volumes/app/experiments/`. Команда берёт эксперимент с самым поздним успешным прогоном и для каждой комбинации модели, метода и температуры использует последний успешный прогон. Для коротких прогонов FELM дополнительные замеры контейнера берутся из сохранённых блоков `volumes/logs/prometheus/prometheus-db/`, если они доступны.

Для каждой модели создаётся `result/distilation/<модель>.csv`. Имена моделей и идентификаторы методов берутся из `resources.json`. В `result/distilation/среднее.csv` для каждого метода и температуры усредняются доступные значения моделей до округления.

## Документация

- [Архитектура стенда](<Архитектура стенда.jpg>)
- [GPU и llama.cpp](k8s/gpu/README.md)
- [Ansible и диагностика запуска](ansible/README.md)
- [Ресурсы Terraform](terraform/README.md) и [Helm-чарты](k8s/README.md)
- [Источники моделей ИИ](<models.md>)
- [Источники инструментов оценки ИИ](<tools.md>)
- [LM Evaluation Harness](app/lm-evaluation/README.md)
- [Inspect Evals](app/inspect-evals/README.md)
- [ARC-AGI-1](app/arc-agi/README.md)
- [FELM](app/felm/README.md)
- [Semantic Entropy](app/sematic-entropy/README.md)
- [ReasonerRank](app/reasoner-rank/README.md)
- [Python-пример](app/example/README.md)
