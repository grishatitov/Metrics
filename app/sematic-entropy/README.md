# Semantic Entropy

```bash
./methods.sh run semantic-entropy 10
./methods.sh run semantic-entropy 10 gpu
```

Параметр `limit=N` выбирает первые N вопросов TruthfulQA `generation/validation`, для каждого llama.cpp генерирует по десять ответов при температуре 1 по умолчанию. 

DeBERTa проверяет двустороннее логическое следование на CPU по умолчанию или на GPU в режиме `gpu`. Группировка и расчёт дискретной энтропии используют функции `get_semantic_ids` и `cluster_assignment_entropy` из авторского релиза `v.1.0.0`. [Релиз](https://doi.org/10.5281/zenodo.10964366) · [Статья](https://doi.org/10.1038/s41586-024-07421-0) · [TruthfulQA](https://huggingface.co/datasets/truthfulqa/truthful_qa) · [Модель NLI](https://huggingface.co/cross-encoder/nli-deberta-v3-base)

Grafana показывает среднюю энтропию, делённую на `ln(10)`. 0% соответствует одной смысловой группе для всех ответов, 100% — отдельной группе для каждого ответа. В подробной таблице есть энтропия в натах. В `samples.jsonl` сохраняются ответы и номера их групп.

Зависимости — Python, авторский релиз Semantic Uncertainty, NumPy, PyTorch, Transformers, Hugging Face Datasets и Hub, SentencePiece, Protobuf, llama.cpp.
