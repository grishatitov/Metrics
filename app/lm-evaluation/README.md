# LM Evaluation Harness

## Запуск

```bash
./metrics.sh run glue
./metrics.sh run mmlu
./metrics.sh run gsm8k
./metrics.sh run truthfulqa
```

Для GLUE и MMLU необязательный лимит применяется к каждой подзадаче.

## Зависимости

- Python 3.12, LM Evaluation Harness и PyTorch 2.8.0 CPU.
- llama.cpp через бэкенд `gguf`, Hugging Face Hub для датасетов.
- Bash, curl и jq при запуске, Git при сборке.
