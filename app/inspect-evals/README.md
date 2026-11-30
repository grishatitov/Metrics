# Inspect Evals

## Запуск

```bash
./metrics.sh run gaia-validation
./metrics.sh run human-eval
```

Для GAIA примите условия доступа к [датасету](https://huggingface.co/datasets/gaia-benchmark/GAIA) и сохраните токен чтения в Kubernetes Secret.

```bash
read -rs -p 'HF token: ' HF_TOKEN
echo
printf '%s' "$HF_TOKEN" | kubectl --context metrics -n app create secret generic gaia-token \
  --from-file=HF_TOKEN=/dev/stdin --dry-run=client -o yaml | kubectl --context metrics apply -f -
unset HF_TOKEN
```

## Зависимости

- Python 3.12, Inspect AI 0.3.278, Inspect Evals 0.26.0, Inspect K8s Sandbox 0.14.0 и Helm 3.19.0 в образе запуска.
- llama.cpp для инференса, SearXNG и HTTPX для поиска в GAIA.
- Bash, Poppler, unzip, NumPy, openpyxl, pandas, Pillow, python-docx и SymPy в образе песочницы.
