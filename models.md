## Проверяемые модели ИИ (Q4_K_M)

- [Qwen3.5-4B](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf)
- [Llama-3.2-3B-Instruct](https://huggingface.co/unsloth/Llama-3.2-3B-Instruct-GGUF/resolve/main/Llama-3.2-3B-Instruct-Q4_K_M.gguf)
- [gemma-3-4b-it](https://huggingface.co/unsloth/gemma-3-4b-it-GGUF/resolve/main/gemma-3-4b-it-Q4_K_M.gguf)

### Параметры разворачивания

| Параметр | Значение по умолчанию |
| --- | --- |
| Формат весов | GGUF |
| Квантование | Q4_K_M |
| Реплики llama.cpp | 1 |
| Слоты llama.cpp | 1 |
| Контекст | 8192 токена |
| Режим рассуждений | `off` |
| Кэш промптов в RAM | 512 МиБ |
| Контрольные точки на слот | 4 |
| GPU | Включён |
| Число слоёв на GPU | `auto` |
| Целевой запас VRAM | 256 МиБ |
| Образ llama.cpp для GPU | `ghcr.io/ggml-org/llama.cpp:server-cuda` |
| Образ llama.cpp для CPU | `ghcr.io/ggml-org/llama.cpp:server` |
| Запрос CPU | 1 CPU |
| Запрос RAM | 4 ГиБ |
| Предел CPU | 4 CPU |
| Предел RAM | 17 ГиБ |
| Размер тома весов | 40 ГиБ |
| Точка монтирования тома весов | `/models` |
| Порт API | 8080 |
| Префикс API | `""` |
| Метрики | Включены |

Шаблон запускает llama.cpp на `CUDA0` с микропакетом 256 токенов и уровнем журнала `4`. [Значения Helm](k8s/llm/values.yaml), [Шаблон запуска](k8s/llm/templates/llama.yaml)

## Вспомогательные BERT модели ИИ

- [cross-encoder/nli-deberta-v3-base](https://huggingface.co/cross-encoder/nli-deberta-v3-base) 
- [Alibaba-NLP/gte-large-en-v1.5](https://huggingface.co/Alibaba-NLP/gte-large-en-v1.5)
