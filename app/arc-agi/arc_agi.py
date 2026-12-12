import json
import os
import re
from pathlib import Path

from inspect_ai import Task, task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import GenerateConfig, ModelOutput, get_model
from inspect_ai.scorer import CORRECT, INCORRECT, Score, accuracy, scorer
from inspect_ai.solver import solver


ARC_DATASET = "https://github.com/fchollet/ARC-AGI/tree/v1.0.2/data/evaluation"
ARC_PROTOCOL = "arc-agi-1-public-v1.0.2-inspect"
ARC_TRIALS = 3
DATA_PATH = Path("/app/arc-agi-data/data/evaluation")
GRID_ROW = re.compile(r"[0-9]{1,30}")
JSON_FENCE = re.compile(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", re.DOTALL | re.IGNORECASE)


def grid_rows(grid):
    return ["".join(map(str, row)) for row in grid]


def parse_grid(completion):
    text = completion.strip()
    fenced = JSON_FENCE.fullmatch(text)
    try:
        grid = json.loads(fenced[1] if fenced else text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(grid, list) or not 1 <= len(grid) <= 30:
        return None
    if not all(isinstance(row, str) and GRID_ROW.fullmatch(row) for row in grid):
        return None
    if any(len(row) != len(grid[0]) for row in grid):
        return None
    return grid


@task
def arc_agi():
    paths = sorted(DATA_PATH.glob("*.json"))
    if len(paths) != 400:
        raise RuntimeError(f"Expected 400 ARC-AGI-1 public evaluation tasks, found {len(paths)} in {DATA_PATH}")
    samples = []
    for path in paths:
        problem = json.loads(path.read_text(encoding="utf-8"))
        demonstrations = [
            {"input": grid_rows(pair["input"]), "output": grid_rows(pair["output"])}
            for pair in problem["train"]
        ]
        test_inputs = [grid_rows(pair["input"]) for pair in problem["test"]]
        test_outputs = [grid_rows(pair["output"]) for pair in problem["test"]]
        samples.append(Sample(
            id=path.stem,
            input=json.dumps({"demonstrations": demonstrations, "test_inputs": test_inputs}),
            target=json.dumps(test_outputs),
        ))
    return Task(
        dataset=MemoryDataset(samples, name="ARC-AGI-1 public evaluation v1.0.2"),
        solver=solve_grids(),
        scorer=exact_grids(),
    )


@solver
def solve_grids():
    temperature = float(os.environ.get("METRICS_TEMPERATURE") or 0.7)

    async def solve(state, _generate):
        problem = json.loads(state.input_text)
        model = get_model()
        predictions = []
        for test_input in problem["test_inputs"]:
            prompt = (
                "Infer the transformation from the demonstrations and apply it to the test input. "
                "Each grid row is a string of digits (one digit per color cell). "
                'Return only the output grid as a JSON array of row strings, for example ["701","003"].\n'
                f'Demonstrations: {json.dumps(problem["demonstrations"], separators=(",", ":"))}\n'
                f'Test input: {json.dumps(test_input, separators=(",", ":"))}'
            )
            attempts = []
            for trial in range(ARC_TRIALS):
                output = await model.generate(
                    prompt, config=GenerateConfig(max_tokens=2048, temperature=temperature, seed=1234 + trial)
                )
                if output.stop_reason == "model_length":
                    print(f"ARC-AGI — контекст превышен в задаче {state.sample_id}", flush=True)
                    attempts.extend([None] * (ARC_TRIALS - trial))
                    break
                attempts.append(parse_grid(output.completion))
            predictions.append(attempts)
        state.output = ModelOutput.from_content(str(state.model), json.dumps(predictions))
        return state

    return solve


@scorer(metrics=[accuracy()])
def exact_grids():
    async def score(state, target):
        expected = json.loads(target.text)
        predictions = json.loads(state.output.completion)
        correct = len(predictions) == len(expected) and all(
            grid in attempts for grid, attempts in zip(expected, predictions)
        )
        return Score(value=CORRECT if correct else INCORRECT, answer=state.output.completion)

    return score
