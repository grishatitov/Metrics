import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import torch


OUTPUT = Path("/output")


def auxiliary_device():
    mode = os.environ.get("METRICS_AUX_DEVICE", "cpu")
    if mode == "cpu":
        return torch.device("cpu")
    if mode != "gpu":
        raise ValueError(f"METRICS_AUX_DEVICE must be cpu or gpu, got {mode!r}")
    if not torch.cuda.is_available():
        raise RuntimeError("METRICS_AUX_DEVICE=gpu requested, but CUDA is unavailable in this container")
    return torch.device("cuda")


def read_limit():
    value = os.environ.get("LIMIT", "")
    if not value:
        return None
    limit = int(value)
    if limit < 1:
        raise ValueError("LIMIT must be positive")
    return limit


def save_json(name, value):
    destination = OUTPUT / name
    temporary = destination.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False)
        stream.write("\n")
    temporary.replace(destination)


class Llama:
    def __init__(self, method, limit):
        temperature = os.environ.get("METRICS_TEMPERATURE")
        self.temperature = float(temperature) if temperature else None
        self.url = os.environ["LLAMA_URL"].rstrip("/")
        self.model = self.request("/v1/models")["data"][0]
        self.name = self.model["id"]
        save_json("run.json", {"metric": method, "limit": limit, "model": self.model})

    def request(self, path, body=None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = Request(self.url + path, data=data, headers={"Content-Type": "application/json"})
        for attempt in range(3):
            try:
                with urlopen(request, timeout=180 if data is not None else 10) as response:
                    return json.load(response)
            except HTTPError as error:
                with error:
                    detail = error.read(4096).decode("utf-8", errors="replace")
                if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                    raise RuntimeError(f"llama.cpp {path}: HTTP {error.code}: {detail}") from error
            except (URLError, TimeoutError):
                if attempt == 2:
                    raise
            time.sleep(2 ** attempt)

    def complete(self, prompt, max_tokens, temperature=0, seed=1234, json_object=False):
        payload = {
            "model": self.name, "messages": [{"role": "user", "content": prompt}],
            "temperature": self.temperature if self.temperature is not None else temperature,
            "seed": seed, "max_tokens": max_tokens,
        }
        if json_object:
            payload["response_format"] = {"type": "json_object"}
        response = self.request("/v1/chat/completions", payload)
        reported_model = response.get("model")
        if reported_model and reported_model != self.name:
            raise RuntimeError(f"llama.cpp model changed during the run ({self.name} → {reported_model})")
        choice = response["choices"][0]
        return (choice["message"].get("content") or "").strip()
