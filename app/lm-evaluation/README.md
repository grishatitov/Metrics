# LM Evaluation Harness

## Запуск

```bash
./methods.sh run glue
./methods.sh run mmlu
./methods.sh run gsm8k
./methods.sh run truthfulqa
```

Необязательный `limit=N` выбирает первые N примеров в каждой подзадаче GLUE и MMLU, первые N задач GSM8K или первые N вопросов TruthfulQA для обеих метрик MC1 и MC2.

## Зависимости

- Python 3.12, LM Evaluation Harness и PyTorch 2.8.0 CPU.
- llama.cpp через бэкенд `gguf`, Hugging Face Hub для датасетов.
- Bash, curl и jq при запуске, Git при сборке.
