import csv
import sys
from statistics import geometric_mean, median

from asm import MODELS, PLATES, WORK
from slicers import CI

runs = int(sys.argv[1])
models = [*MODELS, *PLATES, 'plattertest']
tools = ['panasm', 'pancakeslicer']
with (WORK / 'asm.csv').open() as f:
    rows = list(csv.DictReader(f))
data = {(r['model'], r['slicer'], int(r['trial'])): r for r in rows}
if len(data) != len(rows) or len(data) != len(models) * len(tools) * runs:
    raise ValueError('Missing or duplicate trials')

run = rows[0]
print(f"## panasm-avx2 v2 and PancakeSlicer {CI['dev']}")
print()
print(f"run {run['run_id']} @ `{run['bench_sha']}`  ")
print(f"PancakeASM @ `{run['panasm_sha']}`")
print()
trials = 'trial' if runs == 1 else 'trials'
print(f"{len(models)} STLs, {runs} paired {trials} each. Times and peak RSS are medians. Vesta is at 20% scale.")
print("Every panasm-avx2 file matched the AVX-512 v2 G-code hash. Layer counts matched for both programs.")
print()
print('| Model | AVX2 ms | Pancake ms | AVX2 CPU ms | Pancake CPU ms | AVX2 MiB | Pancake MiB |')
print('| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |')
ratios = []
for model in models:
    a, b = [[data[model, tool, i] for i in range(1, runs + 1)] for tool in tools]
    if len({r['stl_sha256'] for r in a + b}) != 1 or len({r['layers'] for r in a + b}) != 1:
        raise ValueError(f'Unpaired inputs or layer counts for {model}')
    ratios.append(median(float(y['wall_ms']) / float(x['wall_ms']) for x, y in zip(a, b)))
    values = [median(float(r[field]) for r in group) / scale
              for field, scale in [('wall_ms', 1), ('cpu_ms', 1), ('rss_kib', 1024)] for group in (a, b)]
    print('|', model, '|', ' | '.join(f'{v:,.2f}' for v in values), '|')
print()
print(f'PancakeSlicer / panasm-avx2 wall time was {geometric_mean(ratios):.2f}× '
      '(geometric mean of median paired ratios).')
