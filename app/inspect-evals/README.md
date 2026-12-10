# Inspect Evals

## Запуск

```bash
./methods.sh run gaia-validation
./methods.sh run human-eval
```

Необязательный `limit=N` выбирает первые N задач GAIA из `validation` или HumanEval из `test`.

Для GAIA примите условия доступа к [датасету](https://huggingface.co/datasets/gaia-benchmark/GAIA). Скопируйте команду, замените `ВСТАВЬТЕ_ТОКЕН` на токен чтения Hugging Face и выполните её в терминале.

```bash
kubectl --context metrics -n app create secret generic gaia-token --from-literal=HF_TOKEN=ВСТАВЬТЕ_ТОКЕН
```

При `401 Unauthorized` проверьте доступ к файлам датасета в аккаунте, выпустившем токен. Для fine-grained токена разрешите чтение gated-репозиториев, к которым у аккаунта есть доступ. Если токен заменён, обновите `gaia-token` и создайте новый прогон.

GAIA делает до двух повторов при ошибке запроса к модели. Тайм-аут запроса — 180 секунд. При `HTTP 500` подробности ошибки ищите в журнале llama.cpp:

```bash
kubectl --context metrics -n llm logs deployment/llama -c llama --since=30m
```

На решение одной задачи GAIA отводится до 90 минут за попытку. При ошибке Inspect повторяет задачу один раз. После повторной ошибки задача отмечается в журнале `.eval`, а прогон продолжается. `Accuracy` равна числу правильных ответов, делённому на число выбранных задач (165 для полной выборки). Неправильный или отсутствующий ответ даёт 0 баллов, в том числе при техническом сбое. Число оценённых задач и задач с ошибками записывается в `scored_samples` и `failed_samples`. Настройка времени — `gaiaSampleTimeoutSeconds` в [values.yaml](values.yaml).

Если файл журнала перестал обновляться, Kubernetes завершает Job после двух интервалов попытки и 30 минут запаса на подготовку и очистку песочницы. Причина видна в событиях Pod.

При отправке запросов GAIA объединяет системные инструкции в одно начальное сообщение, как требует шаблон Qwen3.5.

В случае сетевых проблем в логах теста GAIA попробуйте прогнать его повторно через VPN.

## Зависимости

- Python 3.12, Inspect AI 0.3.278, Inspect Evals 0.26.0, Inspect K8s Sandbox 0.14.0 и Helm 3.19.0 в образе запуска.
- llama.cpp и `openai` 3.4.0 для инференса, SearXNG и HTTPX для поиска в GAIA.
- Bash, Poppler, unzip, NumPy, openpyxl, pandas, Pillow, python-docx и SymPy в образе песочницы.
