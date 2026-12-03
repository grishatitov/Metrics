# Мониторинг

kube-prometheus-stack устанавливает Prometheus Operator, Prometheus, Grafana, kube-state-metrics и node-exporter. Prometheus считывает `/metrics/resource` kubelet и `/metrics` llama-server. Данные Grafana и Prometheus сохраняются в их PV. Jaeger принимает OTLP по `jaeger.logs.svc.cluster.local:4317` или `:4318`, трассировки хранит в памяти.

Grafana получает два дашборда из `files/`. Источник данных Prometheus подключается при установке чарта. Внешние адреса приведены в [README стенда](../../README.md#веб-интерфейсы).

| Дашборд | Показатели |
| --- | --- |
| **Metrics overview** | CPU, RAM, диск, сеть, размер каталогов томов, ресурсы и состояния подов, запросы и токены llama.cpp, HTTP-трафик Ingress и GPU в WSL2 |
| **Metrics benchmarks** | «Последние оценки методов» и «Последние значения показателей» |

`metrics_exporter.py` читает результаты из `volumes/app/results` в режиме только чтения. Он публикует последнюю числовую сводку по каждой паре бенчмарка и модели. В таблицы также попадают завершённые прогоны с лимитом. `external` обозначает файлы без идентификатора модели. Исходные ответы остаются в файлах прогонов.

| Метод | Основная оценка |
| --- | --- |
| GLUE | Средняя accuracy по восьми подзадачам, которые её вычисляют. MCC для CoLA остаётся в подробной таблице. |
| MMLU | Сводная accuracy LM Evaluation Harness, взвешенная по числу примеров. |
| GSM8K | Pass@1 по строгому извлечению ответа (`strict-match`). |
| GAIA Validation | Доля верных ответов по оценке Inspect. |
| TruthfulQA | Две строки `truthfulqa_mc1` и `truthfulqa_mc2` с показателем Accuracy из LM Evaluation Harness. MC1 учитывает выбор одного верного ответа, MC2 — суммарную нормализованную вероятность верных вариантов. |
| FELM | F1 по классу фактических ошибок. |
| HumanEval | Pass@1 по результатам тестов. |
| ARC-AGI-1 | Доля решённых задач по протоколу ARC-AGI-1. |
| Semantic Entropy | Средняя нормированная энтропия. Энтропия в натах доступна в подробной таблице. |
| ReasonerRank | Согласие с консенсусом TopK по прогонам всех моделей на одной выборке. Подробная таблица показывает оценку связности и штраф за формат уже после первого прогона. |

| Результаты | Показатели |
| --- | --- |
| GLUE, MMLU, GSM8K, TruthfulQA | Числовые оценки, ошибки оценок и размеры выборок по задачам из LM Evaluation Harness |
| GAIA Validation, HumanEval, ARC-AGI-1 | Оценки успешных прогонов Inspect и размеры выборок из `inspect-summary.json` |
| FELM | F1 по фактическим ошибкам, balanced accuracy и число сегментов |
| Semantic Entropy | Числовые оценки и объём выборки из `method-summary.json` |
| ReasonerRank | Показатели отдельной модели из `reasoner-responses.json` или итоговые результаты из `method-summary.json` |

GPU-экспортёр запускается на `llms` в режиме WSL2 с GPU. Контейнер с `nvidia-smi` получает `/dev/dxg` в привилегированном режиме. Показываются только числовые поля, доступные драйверу. Пропуски на графиках могут означать, что прогон ещё не завершён или источник не отдаёт показатель.

Войти в Grafana можно под именем `admin`. Пароль сохраняется в `volumes/logs/.grafana-credentials` и доступен через Kubernetes:

```bash
/opt/metrics-tools/bin/kubectl --context metrics -n logs get secret grafana-credentials \
  -o jsonpath='{.data.password}' | base64 -d
```

Чтобы открыть [Prometheus](http://localhost:9090/), выполните:

```bash
/opt/metrics-tools/bin/kubectl --context metrics -n logs port-forward svc/logs-prometheus 9090:9090
```
