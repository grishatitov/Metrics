import json
import math
import re
import stat
import subprocess
import sys
import threading
import time
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import chain
from pathlib import Path
from statistics import mean


VOLUMES = Path('/volumes')
RUN_NAME = re.compile(r'([a-z0-9-]+)-[0-9]{14}-[0-9]+')
LM_EVAL = {'glue', 'mmlu', 'gsm8k', 'truthfulqa'}
INSPECT_PROTOCOLS = {
    'gaia-validation': 'gaia-validation-searxng',
    'human-eval': 'human-eval-inspect',
    'arc-agi': 'arc-agi-1-public-v1.0.2-inspect',
}
CUSTOM_PROTOCOLS = {
    'semantic-entropy': 'truthfulqa-discrete-semantic-entropy-v2',
    'reasoner-rank': 'reasoner-rank-gsm8k-gte-v2',
}
METHODS = LM_EVAL | INSPECT_PROTOCOLS.keys() | CUSTOM_PROTOCOLS.keys() | {'felm'}
VOLUME_PATHS = ('app/input', 'app/results', 'app/cache', 'llm/llama', 'logs/grafana', 'logs/prometheus')
MAX_RESULT_BYTES = 32 * 1024 * 1024
EXPERIMENT_RESOURCES = {
    'duration_seconds', 'job_cpu_seconds', 'llama_cpu_seconds', 'peak_job_ram_bytes', 'peak_llama_ram_bytes',
    'peak_gpu_vram_bytes', 'peak_gpu_utilization_percent', 'results_disk_bytes', 'input_tokens', 'generated_tokens',
    'peak_input_tokens_per_second', 'peak_generated_tokens_per_second',
}
SANDBOX_RESOURCES = {'sandbox_cpu_seconds', 'peak_sandbox_ram_bytes'}
SANDBOX_METHODS = {'gaia-validation', 'human-eval'}


def number(value):
    return type(value) in (int, float) and abs(value) < 1e100 and math.isfinite(value)


def mapping(value):
    return value if isinstance(value, dict) else {}


def label(value):
    return str(value).replace('\\', '\\\\').replace('\n', '\\n').replace('"', '\\"')


def gauge(name, rows):
    lines = [f'# TYPE {name} gauge']
    for labels, value in rows:
        if number(value):
            fields = ','.join(f'{key}="{label(text)}"' for key, text in labels.items())
            sample = f'{name}{{{fields}}}' if fields else name
            lines.append(f'{sample} {value}')
    return '\n'.join(lines) + '\n'


def reasoner_run_scores(data):
    model = data.get('model')
    if not isinstance(model, str) or not model or len(model) > 200:
        return {}
    indicators = ('quality', 'reasoning_coherence', 'evidence_alignment', 'format_penalty')
    samples = [
        sample for sample in mapping(data.get('samples')).values()
        if isinstance(sample, dict) and all(number(sample.get(key)) for key in indicators)
    ]
    if not samples:
        return {}
    return {
        'model': model,
        'cohort': data.get('cohort'),
        'scores': {key: mean(sample[key] for sample in samples) for key in indicators},
        'evaluated': len(samples),
    }


@lru_cache(maxsize=128)
def load_result(path, _mtime_ns, size):
    if path.is_symlink() or size > MAX_RESULT_BYTES:
        return None
    data = mapping(json.loads(path.read_text(encoding='utf-8')))
    if path.name in ('resources.json', 'result.json'):
        return data
    if path.name == 'reasoner-responses.json':
        return reasoner_run_scores(data)
    summary = {key: value for key, value in data.items() if number(value)}
    for key in ('model', 'results', 'groups', 'n-samples', 'protocol', 'cohort'):
        if key in data:
            summary[key] = data[key]
    return summary


def read_result(path):
    try:
        file = path.lstat()
        if not stat.S_ISREG(file.st_mode):
            return None, 0
        return load_result(path, file.st_mtime_ns, file.st_size), file.st_mtime
    except (OSError, ValueError, RecursionError):
        return None, 0


def latest_file(paths, valid):
    newest, timestamp = None, 0
    for path in paths:
        result, modified = read_result(path)
        if modified >= timestamp and valid(mapping(result)):
            newest, timestamp = result, modified
    return mapping(newest), timestamp


def scores(values, keys=None):
    return {key: value for key, value in mapping(values).items()
            if (keys is None or key in keys) and len(key) <= 150 and number(value)}


def gather_run(run, benchmark):
    # Единица, задача, числовые показатели. Промпты и ответы в Prometheus не отправляются.
    rows = []
    metadata, _ = read_result(run / 'run.json')
    model = mapping(mapping(metadata).get('model')).get('id', 'external')
    if not isinstance(model, str) or not model or len(model) > 200:
        model = 'external'

    if benchmark in LM_EVAL:
        data, timestamp = latest_file(
            (run / 'lm-eval').rglob('results*.json'), lambda item: item.get('results') or item.get('groups'),
        )
        results = dict(mapping(data.get('results')))
        for task, result in mapping(data.get('groups')).items():
            results[task] = {**mapping(results.get(task)), **mapping(result)}
        for task, result in results.items():
            rows.append(('score', task, scores(result)))
        for task, result in mapping(data.get('n-samples')).items():
            rows.append(('count', task, scores(result)))
    elif benchmark == 'felm':
        data, timestamp = read_result(run / 'felm.json')
        rows.append(('score', benchmark, scores(data, ('f1_false', 'balanced_accuracy'))))
        rows.append(('count', benchmark, scores(data, ('segments',))))
    elif benchmark in INSPECT_PROTOCOLS:
        protocol, _ = read_result(run / 'protocol.json')
        if mapping(protocol).get('protocol') != INSPECT_PROTOCOLS[benchmark]:
            return model, 0, []
        data, timestamp = read_result(run / 'inspect-summary.json')
        result = mapping(mapping(data).get('results'))
        rows.append(('count', benchmark, scores(result, (
            'total_samples', 'completed_samples', 'scored_samples', 'failed_samples',
        ))))
        scorers = result.get('scores')
        for scorer in scorers if isinstance(scorers, list) else []:
            scorer = mapping(scorer)
            values = {
                key: mapping(metric).get('value')
                for key, metric in mapping(scorer.get('metrics')).items()
            }
            rows.append(('score', str(scorer.get('name', benchmark)), scores(values)))
        if timestamp:
            rows.append(('count', benchmark, scores(protocol, ('eligible',))))
    else:
        return model, 0, []

    usable = [(unit, task, scores(values)) for unit, task, values in rows]
    return model, timestamp, [row for row in usable if row[2]]


def primary_scores(benchmark, rows):
    values = {task: row for unit, task, row in rows if unit == 'score'}
    if benchmark == 'glue':
        # У CoLA есть MCC, у остальных подзадач — accuracy.
        tasks = ('mnli', 'mnli_mismatch', 'mrpc', 'qnli', 'qqp', 'rte', 'sst2', 'wnli')
        accuracies = [values.get(task, {}).get('acc,none') for task in tasks]
        if all(number(value) for value in accuracies):
            yield benchmark, 'Accuracy', sum(accuracies) / len(accuracies)
        return
    if benchmark == 'gaia-validation':
        for row in values.values():
            if 'accuracy' in row:
                yield benchmark, 'Accuracy', row['accuracy']
                break
        return
    selected = {
        'mmlu': [('mmlu', 'acc,none', 'Accuracy')],
        'gsm8k': [('gsm8k', 'exact_match,strict-match', 'PASS@1')],
        'truthfulqa': [
            ('truthfulqa_mc1', 'acc,none', 'Accuracy'),
            ('truthfulqa_mc2', 'acc,none', 'Accuracy'),
        ],
        'human-eval': [('verify', 'accuracy', 'Pass@1')],
        'arc-agi': [('exact_grids', 'accuracy', 'Accuracy')],
        'felm': [('felm', 'f1_false', 'F1')],
        'semantic-entropy': [('semantic-entropy', 'normalized_mean_entropy', 'Нормированная энтропия')],
        'reasoner-rank': [('reasoner-rank', 'agreement', 'Согласие (TopK)')],
    }
    for task, key, indicator in selected[benchmark]:
        value = values.get(task, {}).get(key)
        if number(value):
            method = task if benchmark == 'truthfulqa' else benchmark
            yield method, indicator, value


def gather_custom_run(run, benchmark):
    data, timestamp = read_result(run / 'method-summary.json')
    data = mapping(data)
    if benchmark == 'reasoner-rank' and not data:
        individual, timestamp = read_result(run / 'reasoner-responses.json')
        if individual:
            yield individual['model'], timestamp, [
                ('score', benchmark, individual['scores']),
                ('count', benchmark, {'evaluated': individual['evaluated']}),
            ]
        return
    if data.get('protocol') != CUSTOM_PROTOCOLS[benchmark]:
        return
    for model, tasks in mapping(data.get('results')).items():
        if not model or len(model) > 200:
            continue
        rows = []
        for task, result in mapping(tasks).items():
            result = mapping(result)
            for unit, key in (('score', 'scores'), ('count', 'counts')):
                values = scores(result.get(key))
                if values:
                    rows.append((unit, task, values))
        yield model, timestamp, rows


def benchmark_runs(run, method):
    if method in CUSTOM_PROTOCOLS:
        return gather_custom_run(run, method)
    return [gather_run(run, method)]


def benchmarks():
    latest = {}
    for run in sorted((VOLUMES / 'app/results').iterdir()):
        match = RUN_NAME.fullmatch(run.name)
        if not match or run.is_symlink() or not run.is_dir():
            continue
        benchmark = match[1]
        for model, timestamp, rows in benchmark_runs(run, benchmark):
            key = benchmark, model
            if rows and (key not in latest or timestamp >= latest[key][0]):
                latest[key] = timestamp, rows
    metrics = {'score': {}, 'count': {}}
    completed = []
    primary = []
    for (benchmark, model), (timestamp, rows) in latest.items():
        group = {'benchmark': benchmark, 'model': model}
        completed.append((group, timestamp))
        for method, indicator, value in primary_scores(benchmark, rows):
            primary.append(({**group, 'method': method, 'indicator': indicator}, value))
        for unit, task, values in rows:
            for name, value in values.items():
                metrics[unit][benchmark, model, str(task)[:150], name] = value
    keys = ('benchmark', 'model', 'task', 'indicator')
    return (
        ''.join(gauge(f'metrics_benchmark_{unit}', [(dict(zip(keys, key)), value) for key, value in values.items()])
                for unit, values in metrics.items())
        + gauge('metrics_benchmark_completed_timestamp_seconds', completed)
        + gauge('metrics_benchmark_primary_score', primary)
    )


def experiment_evaluation(run, method, model):
    evaluations = {name: rows for name, _, rows in benchmark_runs(run, method) if rows}
    if method == 'reasoner-rank':
        summary, _ = read_result(run / 'method-summary.json')
        individual, _ = read_result(run / 'reasoner-responses.json')
        cohort = mapping(individual).get('cohort') or mapping(summary).get('cohort')
        return {'evaluations': evaluations, 'cohort': cohort}
    return {'evaluations': {model: evaluations.get(model, [])}}


def experiment_scores(method, rows):
    if method != 'reasoner-rank':
        return list(primary_scores(method, rows))
    for unit, _, values in rows:
        if unit == 'score' and 'quality' in values:
            return [(method, 'Качество рассуждений', values['quality'])]
    return []


def experiments():
    resources, latest, ranks = [], {}, {}
    root = VOLUMES / 'app/experiments'
    seen = set()
    archives = chain(root.glob('*/*/resources.json'), root.glob('*/runs/*/resources.json'))
    for path in archives:
        data, _ = read_result(path)
        if not data:
            continue
        fields = {key: data.get(key) for key in ('checkpoint', 'job', 'model', 'method', 'temperature', 'result')}
        if not all(isinstance(value, str) and 0 < len(value) <= 200 for value in fields.values()):
            continue
        job_key = fields['checkpoint'], fields['job']
        if job_key in seen:
            continue
        seen.add(job_key)
        indicators = EXPERIMENT_RESOURCES
        if fields['method'] in SANDBOX_METHODS:
            indicators = indicators | SANDBOX_RESOURCES
        for indicator, value in scores(data.get('metrics')).items():
            if indicator in indicators:
                resources.append(({**fields, 'indicator': indicator}, value))
        if fields['result'] != 'Complete':
            continue
        checkpoint, method, model, temperature, job = (
            fields[key] for key in ('checkpoint', 'method', 'model', 'temperature', 'job')
        )
        match = RUN_NAME.fullmatch(job)
        if not match or match[1] != method or method not in METHODS:
            continue
        report, _ = read_result(path.with_name('result.json'))
        if not report:
            report = experiment_evaluation(VOLUMES / 'app/results' / job, method, model)
        evaluations = mapping(report.get('evaluations'))
        cohort = report.get('cohort') if method == 'reasoner-rank' else None
        ended = data.get('ended_at')
        order = ended if number(ended) else 0, job
        if isinstance(cohort, str) and len(evaluations) > 1:
            rank_key = checkpoint, temperature, cohort
            if rank_key not in ranks or ranks[rank_key][0] < order:
                ranks[rank_key] = order, evaluations
        rows = evaluations.get(model, [])
        key = checkpoint, method, model, temperature
        scores_for_run = experiment_scores(method, rows)
        if scores_for_run and (key not in latest or latest[key][0] < order):
            latest[key] = order, fields, scores_for_run, cohort, rows

    results, details = [], []
    for (checkpoint, benchmark, model, temperature), (order, fields, scores_for_run, cohort, rows) in latest.items():
        # A final ReasonerRank summary covers all runs in its cohort.
        rank = ranks.get((checkpoint, temperature, cohort))
        if rank and rank[0] >= order:
            rows = rank[1].get(model, rows)
        for method, indicator, value in scores_for_run:
            results.append(({**fields, 'benchmark': benchmark, 'method': method, 'indicator': indicator}, value))
        for kind, task, values in rows:
            for name, score in values.items():
                details.append(({**fields, 'kind': kind, 'task': task, 'indicator': name}, score))
    return (
        gauge('metrics_experiment_resource', resources)
        + gauge('metrics_experiment_result', results)
        + gauge('metrics_experiment_score', details)
    )


def volumes():
    rows = []
    for path in VOLUME_PATHS:
        try:
            result = subprocess.run(['du', '-sb', '--', str(VOLUMES / path)],
                                    capture_output=True, text=True, timeout=20, check=True)
            rows.append(({'path': path}, int(result.stdout.split()[0])))
        except (subprocess.SubprocessError, OSError, ValueError, IndexError):
            continue
    return gauge('metrics_volume_size_bytes', rows)


def gpu():
    fields = ('utilization.gpu', 'memory.used', 'memory.total', 'temperature.gpu', 'power.draw')
    names = ('utilization_percent', 'memory_used_bytes', 'memory_total_bytes', 'temperature_celsius', 'power_watts')
    try:
        result = subprocess.run(['/usr/lib/wsl/lib/nvidia-smi', '--query-gpu=index,' + ','.join(fields),
                                 '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=5, check=True)
    except (subprocess.SubprocessError, OSError):
        return gauge('metrics_gpu_probe_success', [({}, 0)])
    readings = {name: [] for name in names}
    for line in result.stdout.splitlines():
        index, *values = (value.strip() for value in line.split(','))
        if not index.isdecimal():
            continue
        for name, value in zip(names, values):
            try:
                reading = float(value)
            except ValueError:
                continue
            if name.endswith('_bytes'):
                reading *= 1024 ** 2
            if number(reading):
                readings[name].append(({'gpu': index}, reading))
    return gauge('metrics_gpu_probe_success', [({}, int(any(readings.values())))]) + ''.join(
        gauge(f'metrics_gpu_{name}', rows) for name, rows in readings.items())


def collect(snapshots, reader, interval):
    while True:
        try:
            snapshots[reader.__name__] = reader()
        except (OSError, TypeError, ValueError) as error:
            print(f'{reader.__name__}: {error}', flush=True)
        time.sleep(interval)


def main():
    snapshots = {}
    readers = ((gpu, 15),) if sys.argv[1:] == ['gpu'] else ((benchmarks, 30), (volumes, 300), (experiments, 30))
    for reader, interval in readers:
        threading.Thread(target=collect, args=(snapshots, reader, interval), daemon=True).start()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != '/metrics':
                self.send_error(404)
                return
            body = ''.join(snapshots.copy().values()).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain; version=0.0.4; charset=utf-8')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    HTTPServer(('', 9100), Handler).serve_forever()


if __name__ == '__main__':
    main()
