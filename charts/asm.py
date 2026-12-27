import csv
import math
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, LogLocator

OUT = Path(__file__).resolve().parent
DATA = OUT.parent / 'results' / 'asm.csv'
NAMES = {'panasm': 'panasm', 'pancakeslicer': 'pancakeslicer 0.6.2-dev'}
LABELS = {'vesta': 'vesta (20%)', 'benchy': '3dbenchy', 'xl_benchy': '4× 3dbenchy',
          'pi4_case': 'pi 4 case', 'gridfinity_5x3': 'gridfinity 5×3', 'tree_arm': 'so-101 arm',
          'nema23_gearbox': 'gearbox (rotated)', 'moon_tycho': 'tycho crater', 'xl_plate': 'xl plate'}
plt.rcParams.update({'font.sans-serif': ['Inter', 'Nimbus Sans', 'Liberation Sans'],
                     'font.family': 'sans-serif', 'font.size': 10, 'figure.dpi': 300})


def load():
    groups = {}
    with DATA.open() as f:
        for row in csv.DictReader(f):
            groups.setdefault(row['model'], {}).setdefault(row['slicer'], []).append(row)
    values = {}
    for model, pair in groups.items():
        a, b = (pair[key] for key in NAMES)
        if [r['trial'] for r in a] != [r['trial'] for r in b] or len({r['stl_sha256'] for r in a + b}) != 1:
            raise ValueError(f'unpaired trials for {model}')
        for tool, rows in pair.items():
            if rows[-1]['vm'] != 'PASS':
                raise ValueError(f'check {model} {tool} before plotting')
            values[model, tool] = {field: median(float(r[field]) for r in rows)
                                   for field in ('wall_ms', 'cpu_ms', 'rss_kib')}
    return list(groups), values


def draw(models, values, fields, filename):
    fig, axes = plt.subplots(1, len(fields), sharey=True, squeeze=False,
                             figsize=(8 if len(fields) == 2 else 6.2, 0.29 * len(models) + 1.3))
    for ax, (field, label) in zip(axes[0], fields):
        unit = 1024 if field == 'rss_kib' else 1
        series = [[values[m, tool][field] / unit for m in models] for tool in NAMES]
        y = range(len(models))
        ax.hlines(y, *series, color='0.78', linewidth=1)
        for points, name in zip(series, NAMES.values()):
            ax.scatter(points, y, label=name, s=23, zorder=3)
        ax.set_xscale('log')
        low = min(map(min, series))
        ax.set_xlim(left=10 ** math.floor(math.log10(low)) * 0.85)
        ax.xaxis.set_major_locator(LogLocator(base=10, numticks=8))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: f'{x:,.0f}'))
        ax.set_xlabel(label)
        ax.set_yticks(y, [LABELS.get(m, m.replace('_', ' ')) for m in models])
        ax.set_ylim(len(models) - 0.45, -0.55)
        ax.set_axisbelow(True)
        ax.grid(axis='x', color='0.9', linewidth=0.7)
    fig.legend(*axes[0, 0].get_legend_handles_labels(), loc='upper center', ncol=2, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.32 / fig.get_figheight()))
    fig.savefig(OUT / filename, dpi=300, facecolor='white')
    plt.close(fig)


if __name__ == '__main__':
    models, values = load()
    draw(models, values, [('wall_ms', 'wall time (ms)'), ('cpu_ms', 'cpu time (ms)')], 'asm-time.png')
    draw(models, values, [('rss_kib', 'peak rss (MiB)')], 'asm-memory.png')
