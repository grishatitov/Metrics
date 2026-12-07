import hashlib
import json
import os
import re
from collections import Counter
from fractions import Fraction
from itertools import islice
from pathlib import Path
from statistics import mean

import torch
from datasets import load_dataset
from huggingface_hub import HfApi
from sklearn.metrics.pairwise import cosine_similarity
from transformers import AutoModel, AutoTokenizer

from method_runtime import Llama, OUTPUT, auxiliary_device, read_limit, save_json


DATASET = "openai/gsm8k"
DATA_REVISION = "740312add88f781978c0658806c59bc2815b9866"
ENCODER = "Alibaba-NLP/gte-large-en-v1.5"
PROTOCOL = "reasoner-rank-gsm8k-gte-v2"
RUNS = Path("/runs")
RESPONSE_FILE = "reasoner-responses.json"
NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:/\d+)?")


class Embedder:
    def __init__(self):
        self.device = auxiliary_device()
        print(f"GTE device: {self.device}", flush=True)
        options = {"dtype": torch.float16} if self.device.type == "cuda" else {}
        self.revision = HfApi().model_info(ENCODER).sha
        self.tokenizer = AutoTokenizer.from_pretrained(ENCODER, revision=self.revision)
        self.model = AutoModel.from_pretrained(
            ENCODER, revision=self.revision, use_safetensors=True, **options,
        ).to(self.device).eval()

    def similarities(self, texts):
        batch = self.tokenizer(texts, return_tensors="pt", padding=True, truncation=True, max_length=512)
        with torch.inference_mode():
            vectors = self.model(**batch.to(self.device)).last_hidden_state[:, 0].float().cpu().numpy()
        return cosine_similarity(vectors)


def number_answer(answer):
    if not isinstance(answer, (str, int, float)) or isinstance(answer, bool):
        return None
    answer = str(answer).strip().replace(",", "").lstrip("$")
    if len(answer) > 128 or not NUMBER.fullmatch(answer):
        return None
    try:
        return str(Fraction(answer))
    except (ValueError, ZeroDivisionError):
        return None


def strings(value):
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()][:3]


def score_response(response, similarities):
    try:
        response = json.loads(response)
    except (ValueError, RecursionError):
        response = {}
    if not isinstance(response, dict):
        response = {}
    steps = strings(response.get("reasoning"))
    evidence = strings(response.get("evidence"))
    answer = number_answer(response.get("answer"))
    conclusion = response.get("conclusion")
    penalty = 6 - len(steps) - len(evidence) + (answer is None)
    penalty += not (isinstance(conclusion, str) and conclusion.strip())
    coherence = grounding = 0.0
    if steps and (len(steps) > 1 or evidence):
        matrix = similarities(steps + evidence)
        if len(steps) > 1:
            coherence = float(mean(matrix[i][i + 1] for i in range(len(steps) - 1)))
        if evidence:
            grounding = float(mean(max(matrix[i][len(steps):]) for i in range(len(steps))))
    return {
        "answer": answer, "reasoning_coherence": coherence, "evidence_alignment": grounding,
        "format_penalty": penalty, "quality": coherence + grounding - penalty,
    }


def predictions(llama, questions, encoder):
    samples = {}
    with (OUTPUT / "samples.jsonl").open("w", encoding="utf-8") as log:
        for index, (sample_id, question) in enumerate(questions, 1):
            prompt = (
                "Solve the problem. Return a JSON object with answer (one number as a string), "
                "reasoning (exactly three ordered, nonempty strings), evidence (three nonempty "
                "strings with supporting facts or calculations), and conclusion (one sentence).\n"
                f"Problem: {question}"
            )
            raw = llama.complete(prompt, max_tokens=512, json_object=True)
            evaluated = score_response(raw, encoder.similarities)
            samples[sample_id] = evaluated
            log.write(json.dumps({"id": sample_id, "response": raw, **evaluated}, ensure_ascii=False) + "\n")
            if index == 1 or index % 20 == 0:
                print(f"ReasonerRank: {index}/{len(questions)} questions for {llama.name}", flush=True)
    return samples


def previous_results(cohort, models, sample_ids, current, local_result):
    results = {current: local_result}
    expected = set(sample_ids)
    # Sort by completion time so a restarted older job cannot replace a newer report by name alone.
    files = []
    for directory in RUNS.glob("reasoner-rank-*"):
        path = directory / RESPONSE_FILE
        if directory.is_symlink() or path.is_symlink():
            continue
        try:
            status = path.stat()
        except FileNotFoundError:
            continue
        if path.is_file() and status.st_size <= 32 * 1024**2:
            files.append((status.st_mtime_ns, path))
    for _, file in sorted(files, reverse=True):
        if len(results) == len(models):
            break
        try:
            with file.open(encoding="utf-8") as stream:
                report = json.load(stream)
        except (OSError, ValueError):
            continue
        if not isinstance(report, dict):
            continue
        model = report.get("model")
        if model not in models or model in results or report.get("cohort") != cohort:
            continue
        samples = report.get("samples")
        if isinstance(samples, dict) and set(samples) == expected:
            results[model] = samples
    return results


def initial_rank(results):
    qualities = {model: mean(row["quality"] for row in rows.values()) for model, rows in results.items()}
    return sorted(results, key=lambda model: (-qualities[model], model)), qualities


def rank_models(results, sample_ids, top_k):
    initial, qualities = initial_rank(results)
    votes = Counter()
    used = 0
    for sample_id in sample_ids:
        counts = Counter(results[model][sample_id]["answer"] for model in initial[:top_k])
        counts.pop(None, None)
        top = counts.most_common(2)
        if not top or (len(top) == 2 and top[0][1] == top[1][1]):
            continue
        consensus = top[0][0]
        used += 1
        votes.update(model for model, rows in results.items() if rows[sample_id]["answer"] == consensus)

    final = sorted(initial, key=lambda model: -votes[model])
    summaries = {}
    for index, model in enumerate(initial, 1):
        rows = results[model].values()
        scores = {
            "initial_rank": index, "quality": qualities[model],
            "reasoning_coherence": mean(row["reasoning_coherence"] for row in rows),
            "evidence_alignment": mean(row["evidence_alignment"] for row in rows),
            "format_penalty": mean(row["format_penalty"] for row in rows),
        }
        if used:
            scores.update(rank=final.index(model) + 1, agreement=votes[model] / used)
        summaries[model] = {"reasoner-rank": {
            "scores": scores, "counts": {"evaluated": len(sample_ids), "consensus": used, "top_k": top_k},
        }}
    return summaries, {"initial": initial, "final": final if used else []}


def main():
    limit = read_limit()
    models = json.loads(os.environ["MODELS"])
    if len(set(models)) < 2:
        raise ValueError("ReasonerRank requires at least two models in the catalog")
    llama = Llama("reasoner-rank", limit)
    if llama.name not in models:
        raise ValueError(f"{llama.name} is not in the ReasonerRank model catalog")

    dataset = load_dataset(DATASET, "main", split="test", revision=DATA_REVISION)
    questions = []
    for index, row in enumerate(islice(dataset, limit), 1):
        question = row["question"]
        sample_id = f"{index}:{hashlib.sha256(question.encode('utf-8')).hexdigest()}"
        questions.append((sample_id, question))
    if not questions:
        raise ValueError("ReasonerRank dataset is empty")
    sample_ids = [item[0] for item in questions]
    encoder = Embedder()
    top_k = min(3, len(models))
    settings = {
        "protocol": PROTOCOL, "models": sorted(models), "dataset_revision": DATA_REVISION,
        "encoder_revision": encoder.revision, "sample_ids": sample_ids, "top_k": top_k,
    }
    if encoder.device.type == "cuda":
        settings["encoder_precision"] = "float16"
    if llama.temperature is not None:
        settings["temperature"] = llama.temperature
    if experiment := os.environ.get("METRICS_EXPERIMENT"):
        settings["experiment"] = experiment
    cohort = hashlib.sha256(json.dumps(settings, sort_keys=True).encode("utf-8")).hexdigest()

    local_result = predictions(llama, questions, encoder)
    save_json(RESPONSE_FILE, {"model": llama.name, "cohort": cohort, "samples": local_result})
    results = previous_results(cohort, models, sample_ids, llama.name, local_result)
    missing = sorted(set(models) - results.keys())
    if missing:
        print(f"ReasonerRank answers saved. Run on the same sample with: {', '.join(missing)}", flush=True)
        return

    summaries, comparison = rank_models(results, sample_ids, top_k)
    save_json("method-summary.json", {
        "protocol": PROTOCOL, "dataset": DATASET, "encoder": ENCODER, "cohort": cohort,
        "settings": settings, "results": summaries, "comparison": comparison,
    })
    print(f"ReasonerRank ranking: {comparison['final'] or comparison['initial']}", flush=True)


if __name__ == "__main__":
    main()
