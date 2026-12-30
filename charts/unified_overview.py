#!/usr/bin/env python3
import argparse
import json
import math
from pathlib import Path
from statistics import geometric_mean, mean

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap, LogNorm
from matplotlib.patches import Rectangle
from matplotlib.ticker import FixedLocator, NullLocator
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / 'site/data/benchmark.json'
SUMMARY = Path('/mnt/4TB/scratch/slicerbench-local/head-to-head/unified-report/summary.json')
LOGO = ROOT / 'charts/logos/alpaca.png'
OUT = ROOT / 'charts/unified-slicerbench-overview.png'

W, H, DPI = 18.75, 16.2, 300
INK, SOFT, GRID, FRAME = '#111111', '#5f5f5f', '#e6e6e6', '#8c8c8c'
ACCENT = '#4c1d95'
CLEAN, MINOR, MAJOR, NONE = '#17924b', '#a9dcae', '#a01212', '#2b2b2b'
CAP = 0.3636
SHADE = LinearSegmentedColormap.from_list('shade', ['#fbfbfb', '#8c8c8c'])
LANGUAGE = {'cpp': 'C++', 'rust': 'Rust', 'asm': 'Assembly', 'blood': 'Blood', 'wasm': 'WASM', 'javascript': 'JavaScript'}
MODEL = {
    'cube_20': '20 mm\ncube', 'bridge_span': 'Bridge\nspan', 'thin_wall_comb': 'Thin\nwalls', 'pi4_case': 'Pi 4\ncase',
    'benchy': '\n3DBenchy', 'mini_z_bottom': 'MINI Z\nbottom', 'overhang_tower': 'Overhang\n+ supports', 'moon_tycho': 'Moon\ncrater',
    'hollow_ring_holes': 'Bolt\nholes', 'gridfinity_5x3': 'Gridfinity\n5x3', 'so101_arm_supports': 'SO-101\n+ supports',
    'nema23_gearbox': 'NEMA 23\ngearbox',
}
SMALL = {'bridge_span': 'bridge', 'cube_20': 'cube', 'pi4_case': 'Pi 4', 'thin_wall_comb': 'walls'}
SIDE = {
    'pancakeasm': 'above', 'makoslicer': 'above', 'pancakewasm': 'left', 'pancakeslicer': 'left', 'superslicer': 'left',
    'curaengine': 'above', 'mica': 'above', 'orca_wasm': 'left',
}

plt.rcParams.update({
    'font.family': 'sans-serif', 'font.sans-serif': ['Inter', 'Nimbus Sans', 'Liberation Sans'], 'font.weight': 'normal',
    'font.size': 10, 'text.color': INK, 'axes.edgecolor': FRAME, 'axes.linewidth': 0.7, 'axes.labelcolor': INK,
    'xtick.color': FRAME, 'ytick.color': FRAME, 'xtick.labelcolor': SOFT, 'ytick.labelcolor': SOFT,
    'xtick.major.size': 3, 'ytick.major.size': 3, 'xtick.major.width': 0.7, 'ytick.major.width': 0.7,
})


def load(site, summary):
    data = json.loads(site.read_text())
    runs = {}
    for run in data['runs']:
        runs.setdefault(run['slicer'], {})[run['case']] = run
    if summary.is_file():
        for row in json.loads(summary.read_text())['results']:
            run = runs.get(row['slicer'], {}).get(row['case'])
            if run and run['wall_mt_ms'] is None:
                run['wall_mt_ms'] = row.get('mt_ms')
    return data, runs


def finished(cells):
    return [r for r in cells.values() if r['status'] == 'ok']


def duration(ms):
    if ms < 9.95:
        return f'{ms:.1f} ms'
    if ms < 999.5:
        return f'{ms:.0f} ms'
    if ms < 99950:
        return f'{ms / 1000:.1f} s'
    return f'{ms / 1000:.0f} s'


def size(mb):
    return f'{mb:.1f}' if mb < 9.95 else f'{mb:,.0f}'


def tick(value):
    return duration(value).replace('.0 ', ' ')


def summarise(data, runs):
    cases = [c['id'] for c in data['cases']]
    shared = [c for c in cases if all(c in r and r[c]['status'] == 'ok' for r in runs.values())]
    out = []
    for s in data['slicers']:
        cells = runs[s['name']]
        ok = finished(cells)
        multi = [cells[c]['wall_mt_ms'] for c in shared]
        same = [r['determinism_1t_mt'] for r in ok if r['determinism_1t_mt'] is not None]
        bench = cells['benchy']
        out.append({
            'id': s['name'], 'name': s['display_name'], 'native': s['kind'] == 'native', 'language': LANGUAGE[s['language']],
            'version': s['version'].removeprefix('local-'), 'cells': cells, 'total': len(cells),
            'small': (geometric_mean(cells[c]['wall_1t_ms'] for c in shared), geometric_mean(multi) if all(multi) else None),
            'benchy': (bench['wall_1t_ms'], bench['wall_mt_ms']) if bench['status'] == 'ok' else None,
            'score': mean(r['oracle_score'] for r in ok), 'passed': sum(r['oracle_passed'] for r in ok),
            'major': sum(r['major_faults'] for r in ok), 'minor': sum(r['minor_faults'] for r in ok),
            'ram': (min(r['peak_rss_mb'] for r in ok), max(r['peak_rss_mb'] for r in ok)),
            'size': s['binary_size_bytes'] / 1048576, 'threads': bool(same), 'same': all(same) if same else None,
        })
    out.sort(key=lambda s: (not s['native'], s['small'][0]))
    return out, shared


class Sheet:
    def __init__(self):
        self.fig = plt.figure(figsize=(W, H), dpi=DPI, facecolor='#ffffff')
        self.page = self.fig.add_axes((0, 0, 1, 1), zorder=5)
        self.page.set(xlim=(0, W), ylim=(H, 0))
        self.page.patch.set_visible(False)
        self.page.axis('off')

    def text(self, x, y, s, pt=10, color=INK, ha='left', **kw):
        drop = 0 if 'rotation' in kw else CAP * pt / 72
        return self.page.text(x, y + drop, s, fontsize=pt, color=color, ha=ha, va='baseline', **kw)

    def axes(self, x, y, w, h):
        ax = self.fig.add_axes((x / W, 1 - (y + h) / H, w / W, h / H))
        ax.set_axisbelow(True)
        return ax

    def box(self, x, y, w, h, color, edge='none', lw=0):
        self.page.add_patch(Rectangle((x, y), w, h, facecolor=color, edgecolor=edge, linewidth=lw))


def strip(sheet, x, w, blocks, step, limits, ticks, labels):
    made = []
    for i, (y, count) in enumerate(blocks):
        ax = sheet.axes(x, y, w, count * step)
        ax.set_xscale('log')
        ax.set(xlim=limits, ylim=(count - 0.5, -0.5))
        ax.xaxis.set_major_locator(FixedLocator(ticks))
        ax.xaxis.set_minor_locator(NullLocator())
        ax.set_xticklabels(labels)
        ax.set_yticks([])
        ax.grid(axis='x', color=GRID, linewidth=0.7)
        ax.hlines(range(count), *limits, color='#f0f0f0', linewidth=0.7, zorder=0.5)
        ax.tick_params(axis='x', labelsize=9.5, top=not i, labeltop=not i, bottom=bool(i), labelbottom=bool(i))
        made.append(ax)
    return made


def beside(ax, value, y, text, side, color=INK, pt=10):
    ax.annotate(text, (value, y), xytext=(7 * side, -CAP * pt), textcoords='offset points', ha='left' if side > 0 else 'right',
                va='baseline', fontsize=pt, color=color)


def times(ax, y, pair):
    one, many = pair
    ax.plot(one, y, 'o', markerfacecolor='#ffffff', markeredgecolor=INK, markersize=8, markeredgewidth=1.4, zorder=3)
    beside(ax, one, y, duration(one), 1 if not many or many <= one else -1)
    if many:
        ax.plot([one, many], [y, y], color='#a0a0a0', linewidth=2, solid_capstyle='butt', zorder=2)
        ax.plot(many, y, 'o', color=ACCENT, markersize=5.5, markeredgewidth=0, zorder=4)
        beside(ax, many, y, duration(many), -1 if many <= one else 1, ACCENT)


def front(points):
    best, out = -math.inf, []
    for x, y in sorted(points, key=lambda p: (p[0], -p[1])):
        if y > best:
            best = y
            out.append((x, y))
    return out


def scatter(sheet, rows, x, y, w, h):
    kinds = [
        ('Native, 12 models', lambda s: s['native'] and s['total'] == 12, 'o', INK),
        ('Native, 8 models', lambda s: s['native'] and s['total'] == 8, 'o', '#ffffff'),
        ('WASM, 6 models', lambda s: not s['native'], 's', '#ffffff'),
    ]
    assert all(any(test(s) for _, test, _, _ in kinds) for s in rows)
    ax = sheet.axes(x, y, w, h)
    ax.set_xscale('log')
    ax.set(xlim=(2, 8000), ylim=(83, 101))
    ax.xaxis.set_major_locator(FixedLocator([10, 100, 1000]))
    ax.xaxis.set_minor_locator(NullLocator())
    ax.set_xticklabels(['10 ms', '100 ms', '1 s'])
    ax.set_yticks([85, 90, 95, 100])
    ax.tick_params(labelsize=10)
    ax.grid(color=GRID, linewidth=0.7)
    ax.set_xlabel('Small model time, 1 thread', fontsize=10.5)
    ax.set_ylabel('Mean score', fontsize=10.5)
    full = front([(s['small'][0], s['score']) for s in rows if kinds[0][1](s)])
    ax.plot([*(p[0] for p in full), 8000], [*(p[1] for p in full), full[-1][1]], color='#a0a0a0', linewidth=1.4, drawstyle='steps-post', zorder=2)
    for _, test, marker, face in kinds:
        for s in filter(test, rows):
            px, py = s['small'][0], s['score']
            ax.plot(px, py, marker, markerfacecolor=face, markeredgecolor=INK, markersize=8, markeredgewidth=1.4, zorder=3)
            side = SIDE.get(s['id'], 'right')
            dx, dy, ha = {'right': (8, 0, 'left'), 'left': (-8, 0, 'right'), 'above': (0, 12, 'center')}[side]
            ax.annotate(s['name'], (px, py), xytext=(dx, dy - CAP * 10.5), textcoords='offset points', ha=ha, va='baseline', fontsize=10.5)
    return kinds


def draw(data, runs, out):
    rows, shared = summarise(data, runs)
    groups = [[s for s in rows if s['native']], [s for s in rows if not s['native']]]
    spread = {c['id']: sum(c['id'] in r for r in runs.values()) for c in data['cases']}
    cases = sorted(data['cases'], key=lambda c: (-spread[c['id']], c['triangles']))
    sheet = Sheet()

    left, right, step, top, gap = 0.45, W - 0.45, 0.38, 2.2, 0.5
    blocks = [(top, len(groups[0])), (top + len(groups[0]) * step + gap, len(groups[1]))]
    foot = blocks[1][0] + blocks[1][1] * step
    placed = [(s, blocks[g][0] + (i + 0.5) * step, g, i) for g, group in enumerate(groups) for i, s in enumerate(group)]

    sheet.text(left, 0.55, f'slicerBench: {len(rows)} slicers, {len(cases)} models, {len(data["runs"])} runs', 22)

    head, note = 1.22, 1.5
    sheet.text(left, top - 0.2, 'Native', 11.5, SOFT)
    sheet.text(left, blocks[1][0] - 0.2, 'WASM', 11.5, SOFT)
    for s, y, _, _ in placed:
        sheet.text(left, y - 0.075, s['name'], 11.5)
        sheet.text(left, y + 0.105, f'{s["language"]} {s["version"]}', 8.5, SOFT)

    x_benchy, w_benchy, x_small, w_small = 2.3, 2.6, 5.12, 2.45
    ticks = [1, 10, 100, 1000, 10000]
    for x, w, key, title, limits in (
        (x_benchy, w_benchy, 'benchy', '3DBenchy time', (0.4, 110000)),
        (x_small, w_small, 'small', 'Small model time', (0.3, 22000)),
    ):
        sheet.text(x, head, title, 13)
        inside = [t for t in ticks if limits[0] <= t <= limits[1] / 3]
        axes = strip(sheet, x, w, blocks, step, limits, inside, [tick(t) for t in inside])
        for s, _, g, i in placed:
            if s[key]:
                times(axes[g], i, s[key])
            else:
                beside(axes[g], limits[0] * 1.2, i, s['cells']['benchy']['status'], 1, MAJOR)
    sheet.text(x_small, note, 'Geomean: ' + ', '.join(SMALL[c] for c in shared), 9, SOFT)
    sheet.page.plot(x_benchy + 0.07, note, 'o', markerfacecolor='#ffffff', markeredgecolor=INK, markersize=8, markeredgewidth=1.4)
    sheet.text(x_benchy + 0.2, note, '1 thread', 10)
    sheet.page.plot(x_benchy + 1.02, note, 'o', color=ACCENT, markersize=5.5, markeredgewidth=0)
    sheet.text(x_benchy + 1.14, note, '16 threads', 10, ACCENT)

    x_grid, cell = 7.87, 0.37
    sheet.text(x_grid, head, 'Score per model', 13)
    for j, c in enumerate(cases):
        short = MODEL[c['id']].strip().replace('\n', ' ').replace('NEMA 23 g', 'G').replace('+ supports', '+ sup.')
        sheet.text(x_grid + (j + 0.5) * cell - 0.03, top - 0.08, short, 9.5, INK, 'left', rotation=40, rotation_mode='anchor')
        for s, y, _, _ in placed:
            run = s['cells'].get(c['id'])
            x0, y0, side_w, side_h = x_grid + j * cell + 0.015, y - step / 2 + 0.015, cell - 0.03, step - 0.03
            if not run:
                sheet.box(x0, y0, side_w, side_h, '#ffffff', '#dcdcdc', 0.6)
                continue
            if run['status'] != 'ok':
                color, label, ink = NONE, {'timeout': 'T', 'error': 'E'}[run['status']], '#ffffff'
            else:
                color = MAJOR if run['major_faults'] else MINOR if run['minor_faults'] else CLEAN
                label, ink = f'{run["oracle_score"]:.0f}', INK if color == MINOR else '#ffffff'
            sheet.box(x0, y0, side_w, side_h, color)
            sheet.text(x0 + side_w / 2, y, label, 9.5, ink, 'center')

    x = x_grid + 0.015
    for color, label in ((CLEAN, 'No faults'), (MINOR, 'Minor faults'), (MAJOR, 'Major fault, fail'), (NONE, 'T timeout, E error'), ('#ffffff', 'Not run')):
        sheet.box(x, foot + 0.16, 0.14, 0.14, color, '#c4c4c4' if color == '#ffffff' else 'none', 0.6)
        t = sheet.text(x + 0.2, foot + 0.23, label, 9)
        x += 0.36 + t.get_window_extent(sheet.fig.canvas.get_renderer()).width / DPI

    columns = (
        (12.95, 'Mean\nscore', lambda s: f'{s["score"]:.1f}'),
        (13.57, 'Models\npassed', lambda s: f'{s["passed"]}/{s["total"]}'),
        (14.32, 'Faults\nmaj / min', lambda s: f'{s["major"]} / {s["minor"]}'),
        (15.05, 'G-code\n1T = 16T', lambda s: {True: 'yes', False: 'no', None: '1T only'}[s['same']]),
    )
    for x, title, value in columns:
        for k, line in enumerate(title.split('\n')):
            sheet.text(x, top - 0.38 + 0.18 * k, line, 9.5, INK, 'right')
        for s, y, _, _ in placed:
            shown = value(s)
            sheet.text(x, y, shown, 11, SOFT if shown == '1T only' else INK, 'right')

    x_ram, w_ram, x_size, w_size = 15.27, 1.65, 17.0, 1.3
    sheet.text(x_ram, head, 'Peak RAM', 13)
    sheet.text(x_ram, note, 'MiB, highest run', 9, SOFT)
    axes = strip(sheet, x_ram, w_ram, blocks, step, (2.5, 170000), [10, 100, 1000], ['10', '100', '1,000'])
    for s, _, g, i in placed:
        axes[g].plot(s['ram'], [i, i], color='#a0a0a0', linewidth=2, solid_capstyle='butt', zorder=2)
        axes[g].plot(s['ram'][1], i, 'o', color=INK, markersize=6.5, markeredgewidth=0, zorder=3)
        beside(axes[g], s['ram'][1], i, size(s['ram'][1]), 1)
    sheet.text(x_size, head, 'Size', 13)
    sheet.text(x_size, note, 'MiB, program', 9, SOFT)
    axes = strip(sheet, x_size, w_size, blocks, step, (0.04, 4500), [0.1, 1, 10, 100], ['0.1', '1', '10', '100'])
    for s, _, g, i in placed:
        axes[g].plot(s['size'], i, 'o', color=INK, markersize=6.5, markeredgewidth=0, zorder=3)
        beside(axes[g], s['size'], i, size(s['size']), 1)

    head = foot + 0.8
    base, pitch, split = head + 0.95, 0.3, 0.14
    tall = len(rows) * pitch + split
    x_plot = 1.0
    sheet.text(left, head, 'Speed and score', 13)
    kinds = scatter(sheet, rows, x_plot, head + 0.62, 6.45, tall + base - head - 0.62)
    x = x_plot
    for label, _, marker, face in kinds:
        sheet.page.plot(x + 0.07, head + 0.36, marker, markerfacecolor=face, markeredgecolor=INK, markersize=8, markeredgewidth=1.4)
        t = sheet.text(x + 0.2, head + 0.36, label, 10)
        x += 0.45 + t.get_window_extent(sheet.fig.canvas.get_renderer()).width / DPI
    sheet.page.plot([x, x + 0.25], [head + 0.36] * 2, color='#a0a0a0', linewidth=1.4)
    sheet.text(x + 0.32, head + 0.36, 'Pareto front, 12 models', 10)

    x_table, x_cells = x_grid, 9.6
    wide = (right - x_cells) / len(cases)
    norm = LogNorm(3, 134000)
    sheet.text(x_table, head, 'Time per model, 1 thread', 13)
    sheet.text(x_table, base - 0.17, 'Triangles', 9.5, SOFT)
    for j, c in enumerate(cases):
        mid = x_cells + (j + 0.5) * wide
        for k, line in enumerate(MODEL[c['id']].split('\n')):
            sheet.text(mid, base - 0.56 + 0.17 * k, line, 9.5, INK, 'center')
        count = c['triangles']
        sheet.text(mid, base - 0.17, f'{count / 1000:.0f}k' if count >= 10000 else f'{count:,}', 9.5, SOFT, 'center')
    for i, s in enumerate(rows):
        y = base + (i + 0.5) * pitch + split * (not s['native'])
        sheet.text(x_table, y, s['name'], 10.5)
        for j, c in enumerate(cases):
            run = s['cells'].get(c['id'])
            x0, mid = x_cells + j * wide, x_cells + (j + 0.5) * wide
            if not run:
                continue
            if run['status'] != 'ok':
                sheet.text(mid, y, run['status'], 9.5, MAJOR, 'center')
                continue
            shade = SHADE(float(norm(run['wall_1t_ms'])))
            sheet.box(x0 + 0.01, y - pitch / 2 + 0.01, wide - 0.02, pitch - 0.02, shade)
            sheet.text(mid, y, duration(run['wall_1t_ms']), 9.5, INK, 'center')

    cpu = data['hardware']['linux-x64'].replace(' 12-Core Processor', '')
    lines = (
        f'{cpu}, 12 cores, Linux x64. WASM slicers run in Node on the same machine. One warm run per model. Small model time covers the 4 models every slicer finished, and rows are sorted by it. Data from {data["generated_at"][:10]}.',
        'Score is the slicerBench oracle score out of 100, and the mean covers finished runs. Timeouts and errors count as not passed. Peak RAM is the highest run at 1 or 16 threads, and the line starts at the lowest.',
    )
    for k, line in enumerate(lines):
        sheet.text(left, H - 0.63 + 0.21 * k, line, 9.5, SOFT)
    t = sheet.text(right, H - 0.42, 'Alpaca Engineering', 10.5, SOFT, 'right')
    edge = t.get_window_extent(sheet.fig.canvas.get_renderer()).x0 / DPI
    logo = Image.open(LOGO).convert('RGBA')
    logo = logo.crop(logo.getchannel('A').getbbox())
    tall_logo = 0.2
    wide_logo = tall_logo * logo.width / logo.height
    ax = sheet.axes(edge - 0.08 - wide_logo, H - 0.42 - tall_logo / 2, wide_logo, tall_logo)
    ax.imshow(np.asarray(logo), aspect='auto', interpolation='antialiased')
    ax.axis('off')

    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.fig.savefig(out, dpi=DPI, facecolor='#ffffff')
    return sheet


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--site', type=Path, default=SITE)
    parser.add_argument('--summary', type=Path, default=SUMMARY)
    parser.add_argument('--out', type=Path, default=OUT)
    args = parser.parse_args()
    draw(*load(args.site, args.summary), args.out)
