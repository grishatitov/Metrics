# Тома

| Каталог | Данные |
| --- | --- |
| `app/input` | JSONL для FActScore, FELM, HumanEval, SWE-bench Lite и авторского метода |
| `app/results` | Каталог по ID каждого прогона |
| `app/cache` | Кеш датасетов, включая ограниченные по доступу датасеты |
| `llm/llama` | Файлы моделей GGUF |
| `logs/grafana`, `logs/prometheus`, `logs/.grafana-credentials` | База Grafana, TSDB Prometheus и учётные данные Grafana |
| `proxy/tls` | Сертификат и ключ локального Ingress |
| `terraform` | Локальный state |
| `foundation`, `gpu` | Места в зеркальной структуре, сейчас без PV |

Minikube монтирует этот каталог как `/volumes`. Содержимое рабочее и локальное. В Git попадают `.gitkeep` и этот README. GAIA требует соблюдения условий доступа к датасету, поэтому кеш и логи GAIA храните в закрытом каталоге.
