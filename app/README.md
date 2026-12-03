# Запуск оценки моделей

Из корня проекта в Ubuntu выполните `./cluster.sh up`, затем запустите нужную оценку через `./methods.sh run`. Job создаётся в namespace `app` на узле `apps`, а при выборе GPU для Semantic Entropy или ReasonerRank — на `llms`. Результаты оценок сохраняются в `volumes/app/results/<имя-прогона>`.

Соответствие команд каталогам приложений с Helm-чартами задано в [methods.yml](methods.yml).

## Команды

| Действие | Команда |
| --- | --- |
| Показать модели | `./models.sh list` |
| Показать методы оценки | `./methods.sh list` |
| Запустить оценку | `./methods.sh run <метод> [лимит]` |
| Выбрать устройство для Semantic Entropy или ReasonerRank | `./methods.sh run <метод> [лимит] [cpu\|gpu]` |
| Запустить Python-пример | `./methods.sh run example` |
| Показать список прогонов и их состояние | `./methods.sh jobs` |
| Показать состояние прогона | `./methods.sh status <имя-прогона>` |
| Показать журнал и следить за новыми строками | `./methods.sh logs <имя-прогона> [число-строк]` |
| Вывести журнал и остановить прогон | `./methods.sh stop <имя-прогона> [число-строк]` |
| Запустить прогон заново с прежним лимитом | `./methods.sh restart <имя-прогона>` |
| Удалить все прогоны и их результаты | `./methods.sh clear` |

Используйте полное имя Job из вывода команды запуска. Без лимита запускается полная выборка. `logs` и `stop` выводят последние N строк, если указано число, и весь доступный журнал, если число опущено. `stop` считывает журнал один раз перед приостановкой Job, при которой Kubernetes удаляет активные поды.

`clear` удаляет Job прогонов, включая активные, и соответствующие каталоги в `volumes/app/results`. Обе таблицы Grafana для текущего периода очистятся после обновления экспортёра и опроса Prometheus. Исторические отсчёты в Prometheus хранятся до истечения срока хранения.

## Устройство дополнительных моделей

Semantic Entropy и ReasonerRank по умолчанию запускают дополнительные модели на CPU. На GPU-профиле команда `run ... gpu` подготавливает CUDA-образ выбранного метода и загружает его на `llms` перед созданием задания. Повторный запуск использует кэш сборки. Устройство задаётся последним аргументом или переменной `METRICS_AUX_DEVICE`. Аргумент имеет приоритет над переменной. Команда `restart` использует устройство исходного задания.

```bash
./methods.sh run semantic-entropy 10 cpu
./methods.sh run reasoner-rank 10 gpu
METRICS_AUX_DEVICE=gpu ./methods.sh run semantic-entropy 10
```

Этот выбор задаёт устройство только для DeBERTa или GTE. На GPU дополнительные модели работают в FP16 и делят видеопамять с `llama.cpp`. Если видеопамяти не хватает или CUDA недоступна, задание завершится с ошибкой. [Настройка GPU](../k8s/gpu/README.md)

## Источники и проекты

- [Источники моделей ИИ](../models.md)
- [Источники инструментов оценки ИИ](../tools.md)
- [LM Evaluation Harness](lm-evaluation/README.md)
- [Inspect Evals](inspect-evals/README.md)
- [ARC-AGI-1](arc-agi/README.md)
- [FELM](felm/README.md)
- [Semantic Entropy](sematic-entropy/README.md)
- [ReasonerRank](reasoner-rank/README.md)
- [Python-пример](example/README.md)
