# Kubernetes

| Чарт | Компоненты | Узлы |
| --- | --- | --- |
| [foundation](foundation/README.md) | Namespace, PV, PVC и NetworkPolicy | Все |
| [gpu](gpu/README.md) | NVIDIA Device Plugin для обычного Linux | llms |
| [logs](logs/README.md) | Jaeger, Grafana, Prometheus, Prometheus Operator, node-exporter, kube-state-metrics | core, node-exporter на всех |
| [llm](llm/README.md) | Deployment, сервис llama.cpp и мониторинг | llms |
| [proxy](proxy/README.md) | Ingress NGINX и маршруты | core |
| [web](web/README.md) | Метапоиск SearXNG | core |
| [Чарты проектов app](../README.md#запуск-оценки-моделей) | LM Evaluation Harness, Inspect Evals, ARC-AGI, FELM, Semantic Entropy, ReasonerRank и Python-пример | apps, llms для заданий с GPU |

Ansible развёртывает `foundation → gpu → logs → web → llm → proxy`. Команда `./methods.sh run` создаёт Job из чарта соответствующего проекта. Для GAIA и HumanEval Inspect создаёт поды через `app/inspect-evals/sandbox` в namespace `app-sandbox`.

```bash
helm lint k8s/foundation k8s/gpu k8s/logs k8s/web k8s/llm k8s/proxy
helm lint app/lm-evaluation app/inspect-evals app/inspect-evals/sandbox app/arc-agi app/felm app/example
helm lint app/sematic-entropy
helm lint app/reasoner-rank --set-file modelCatalog=k8s/llm/models.yaml
helm template smoke app/inspect-evals -n app --set metric=gaia-validation
helm template arc-agi-smoke app/arc-agi -n app --set-string limit=3
```
