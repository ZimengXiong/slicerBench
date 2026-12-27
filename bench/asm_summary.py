import csv
import sys
from statistics import geometric_mean, median

from asm import MODELS, PLATES, WORK
from slicers import CI

runs = int(sys.argv[1])
models = [*MODELS, *PLATES, 'plattertest']
with (WORK / 'asm.csv').open() as f:
    rows = list(csv.DictReader(f))
arch, = {row['arch'] for row in rows}
tools = {'panasm': arch.upper(), 'pancakeslicer': 'Pancake'}
if arch == 'arm64':
    tools['panasm-1t'] = 'ARM64 1T'
data = {(r['model'], r['slicer'], int(r['trial'])): r for r in rows}
if len(data) != len(rows) or len(data) != len(models) * len(tools) * runs:
    raise ValueError('Missing or duplicate trials')

run = rows[0]
print(f"## panasm-{arch} v2.3 and PancakeSlicer {CI['dev']}")
print()
print(f"run {run['run_id']} @ `{run['bench_sha']}`  ")
print(f"PancakeASM @ `{run['panasm_sha']}`")
print()
trials = 'trial' if runs == 1 else 'trials'
print(f"{len(models)} STLs, {runs} paired {trials} each. Times and peak RSS are medians. Vesta is at 20% scale.")
print(f"Every panasm-{arch} file matched the AVX-512 v2.3 G-code hash. Layer counts matched for both programs.")
print()
metrics = [('wall_ms', 'ms', 1), ('cpu_ms', 'CPU ms', 1), ('rss_kib', 'MiB', 1024)]
columns = [f'{tool} {unit}' for _, unit, _ in metrics for tool in tools.values()]
print('| Model | ' + ' | '.join(columns) + ' |')
print('| --- |' + ' ---: |' * len(columns))
ratios = []
for model in models:
    groups = [[data[model, tool, i] for i in range(1, runs + 1)] for tool in tools]
    for field in ('stl_sha256', 'layers'):
        paired = {r[field] for group in groups for r in group}
        if len(paired) != 1 or not all(paired):
            raise ValueError(f'Unpaired {field} for {model}')
    a, b = groups[:2]
    ratios.append(median(float(y['wall_ms']) / float(x['wall_ms']) for x, y in zip(a, b)))
    values = [median(float(r[field]) for r in group) / scale
              for field, _, scale in metrics for group in groups]
    print('|', model, '|', ' | '.join(f'{v:,.2f}' for v in values), '|')
print()
print(f'PancakeSlicer / panasm-{arch} wall time was {geometric_mean(ratios):.2f}× '
      '(geometric mean of median paired ratios).')
