# ARC-AGI-1

## Запуск

```bash
./methods.sh run arc-agi
```

Необязательный лимит задаёт число задач, например `./methods.sh run arc-agi 3`.

## Зависимости

- Python 3.12, Inspect AI 0.3.278, `openai` 3.4.0 и llama.cpp.

## Реализация

Образ включает [400 официальных задач Public Evaluation v1.0.2](https://github.com/fchollet/ARC-AGI/tree/v1.0.2/data/evaluation). Локальная задача Inspect AI даёт модели три попытки на каждый тестовый вход. Задача засчитывается, если для каждого входа хотя бы одна попытка точно совпадает с эталоном по размеру и клеткам. Доля решённых задач сохраняется в `inspect-summary.json`.
