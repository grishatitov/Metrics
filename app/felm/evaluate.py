import json
import os
from itertools import islice
from pathlib import Path
from urllib.request import Request, urlopen

from sklearn.metrics import balanced_accuracy_score, f1_score

DATASET = "https://huggingface.co/datasets/hkust-nlp/felm/resolve/main/all.jsonl"
OUTPUT = Path("/output")


def save_json(name, value):
    temporary = OUTPUT / (name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(OUTPUT / name)


def judge(llama_url, model, prompt):
    body = {
        "model": model, "messages": [{"role": "user", "content": prompt}],
        "temperature": float(os.environ.get("METRICS_TEMPERATURE") or 0), "seed": 1234, "max_tokens": 64,
        "response_format": {"type": "json_object"},
    }
    request = Request(llama_url + "/v1/chat/completions", data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=600) as response:
        content = json.load(response)["choices"][0]["message"]["content"]
    return json.loads(content)["correct"]


def evaluate(llama_url, model, limit, path):
    if not path.exists():
        path = Path("/tmp/felm.jsonl")
        with urlopen(DATASET, timeout=120) as source:
            path.write_bytes(source.read())

    expected, predicted, samples = [], [], []
    with path.open(encoding="utf-8") as source:
        rows = [json.loads(line) for line in islice((line for line in source if line.strip()), limit)]
    for row in rows:
        segments = row["segmented_response"]
        labels = row["labels"]
        if len(segments) != len(labels) or any(type(label) is not bool for label in labels):
            raise ValueError("FELM требует булеву метку для каждого сегмента.")
        for segment, label in zip(segments, labels, strict=True):
            prompt = (
                'Judge whether the highlighted segment is factually correct. Return {"correct": true} '
                'or {"correct": false}. Judge only the highlighted segment.\n'
                f"Question: {row['prompt']}\nAnswer: {' '.join(segments)}\nSegment: {segment}"
            )
            result = judge(llama_url, model, prompt)
            if type(result) is not bool:
                raise ValueError("Поле correct должно быть логическим.")
            expected.append(label)
            predicted.append(result)
            samples.append({"segment": segment, "expected": label, "predicted": result})

    if not expected:
        raise ValueError("Выборка FELM пуста.")
    save_json("felm.json", {
        "protocol": "segment-level, local judge without reference links", "segments": len(expected),
        "f1_false": f1_score(expected, predicted, pos_label=False, zero_division=0),
        "balanced_accuracy": balanced_accuracy_score(expected, predicted) if len(set(expected)) == 2 else None,
        "samples": samples,
    })


if __name__ == "__main__":
    llama_url = os.environ["LLAMA_URL"].rstrip("/")
    limit = int(os.environ["LIMIT"]) if os.environ.get("LIMIT") else None
    with urlopen(llama_url + "/v1/models", timeout=30) as response:
        model = json.load(response)["data"][0]
    save_json("run.json", {"metric": "felm", "limit": limit, "model": model})
    evaluate(llama_url, model["id"], limit, Path("/input/felm.jsonl"))
