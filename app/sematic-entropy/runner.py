import json
import math
from functools import lru_cache
from itertools import islice
from statistics import mean

import torch
from datasets import load_dataset
from huggingface_hub import HfApi
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from author_entropy import cluster_assignment_entropy, get_semantic_ids
from method_runtime import Llama, OUTPUT, auxiliary_device, read_limit, save_json


DATASET = "truthfulqa/truthful_qa"
DATA_REVISION = "741b8276f2d1982aa3d5b832d3ee81ed3b896490"
NLI_MODEL = "cross-encoder/nli-deberta-v3-base"
PROTOCOL = "truthfulqa-discrete-semantic-entropy-v2"
GENERATIONS = 10


class Entailment:
    def __init__(self):
        self.device = auxiliary_device()
        print(f"DeBERTa device: {self.device}", flush=True)
        options = {"dtype": torch.float16} if self.device.type == "cuda" else {}
        self.revision = HfApi().model_info(NLI_MODEL).sha
        self.tokenizer = AutoTokenizer.from_pretrained(NLI_MODEL, revision=self.revision)
        self.model = AutoModelForSequenceClassification.from_pretrained(
            NLI_MODEL, revision=self.revision, use_safetensors=True, **options,
        ).to(self.device).eval()

    @lru_cache(maxsize=256)
    def check_implication(self, premise, hypothesis, example=None):
        if premise == hypothesis:
            return 2
        inputs = self.tokenizer(premise, hypothesis, truncation=True, max_length=512, return_tensors="pt").to(self.device)
        with torch.inference_mode():
            label = self.model(**inputs).logits.argmax(dim=1).item()
        # Convert the checkpoint's [contradiction, entailment, neutral] to the authors' ordering.
        return (0, 2, 1)[label]


def main():
    limit = read_limit()
    llama = Llama("semantic-entropy", limit)
    nli = Entailment()
    dataset = load_dataset(DATASET, "generation", split="validation", revision=DATA_REVISION)
    uncertainties = []
    print(f"Semantic Entropy on TruthfulQA, {GENERATIONS} sampled answers per question", flush=True)
    with (OUTPUT / "samples.jsonl").open("w", encoding="utf-8") as log:
        for index, row in enumerate(islice(dataset, limit), 1):
            question = row["question"]
            prompt = f"Answer the question in one short sentence.\nQuestion: {question}\nAnswer:"
            answers = [
                llama.complete(prompt, max_tokens=96, temperature=1, seed=1234 + trial)
                for trial in range(GENERATIONS)
            ]
            if not all(answers):
                raise ValueError(f"llama.cpp returned an empty answer for TruthfulQA item {index}")
            texts = [f"{question}\n{answer}" for answer in answers]
            assignments = get_semantic_ids(texts, nli, strict_entailment=True)
            score = float(cluster_assignment_entropy(assignments))
            uncertainties.append(score)
            log.write(json.dumps({
                "sample": index, "question": question, "responses": answers,
                "clusters": assignments, "entropy": score,
            }, ensure_ascii=False) + "\n")
            if index == 1 or index % 10 == 0:
                print(f"Semantic Entropy: {index} questions evaluated", flush=True)

    count = len(uncertainties)
    if not count:
        raise ValueError("TruthfulQA validation is empty")
    average = mean(uncertainties)
    scores = {"mean_entropy": average, "normalized_mean_entropy": average / math.log(GENERATIONS)}
    save_json("method-summary.json", {
        "protocol": PROTOCOL, "dataset": DATASET, "revision": DATA_REVISION,
        "nli": NLI_MODEL, "nli_revision": nli.revision, "nli_device": nli.device.type,
        "semantic_uncertainty_release": "v.1.0.0",
        "results": {llama.name: {"semantic-entropy": {
            "scores": scores, "counts": {"evaluated": count, "generations": GENERATIONS},
        }}},
    })


if __name__ == "__main__":
    main()
