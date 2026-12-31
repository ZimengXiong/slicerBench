#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
from statistics import geometric_mean

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Rectangle
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / 'site/data/benchmark.json'
SUMMARY = Path('/mnt/4TB/scratch/slicerbench-local/merged-with-orca26/unified-report/summary.json')
LOGOS = ROOT / 'charts/logos'
OUT = ROOT / 'charts/orca-pr18768-slicers.png'

W, H, DPI = 16, 10, 300
INK, SOFT, GRID, FRAME = '#111111', '#5f5f5f', '#e6e6e6', '#8c8c8c'
NEW, OLD, OTHER = '#4c1d95', '#6b6b6b', '#d2d2d2'
CAP = 0.3636
BEFORE, AFTER = 'orcaslicer', 'orcaslicer_nightly'
MODELS = {
    'pi4_case': 'Pi 4 case', 'benchy': '3DBenchy', 'mini_z_bottom': 'MINI Z bottom', 'gridfinity_5x3': 'Gridfinity 5x3',
    'nema23_gearbox': 'NEMA 23 gearbox', 'so101_arm_supports': 'SO-101 arm', 'moon_tycho': 'Moon crater',
}
LOGO = {
    'pancakeasm': 'pancake', 'pancakeslicer': 'pancake', 'pancakewasm': 'pancake', 'makoslicer': 'makoslicer', 'gladius': 'gladius',
    'orcaslicer': 'orca', 'orcaslicer_nightly': 'orca', 'orca_wasm': 'orca', 'superslicer': 'super', 'prusaslicer': 'prusa',
    'curaengine': 'cura', 'curawasm': 'cura', 'bambustudio': 'bambu', 'bambu_wasm': 'bambu', 'mica': 'mica', 'kirimoto': 'kiri',
}

plt.rcParams.update({
    'font.family': 'sans-serif', 'font.sans-serif': ['Inter', 'Nimbus Sans', 'Liberation Sans'], 'font.weight': 'normal',
    'text.color': INK, 'axes.edgecolor': FRAME, 'axes.linewidth': 0.7, 'xtick.color': FRAME, 'xtick.labelcolor': SOFT,
    'xtick.major.size': 3, 'xtick.major.width': 0.7,
})


def load(site, summaries):
    data = json.loads(site.read_text())
    runs = {}
    for path in summaries:
        for row in json.loads(path.read_text())['results']:
            peaks = [row.get('peak_rss_1t_bytes'), row.get('peak_rss_mt_bytes')]
            runs[row['slicer'], row['case']] = {
                'status': row['status'], 'one': row.get('warm_1t_ms'), 'many': row.get('mt_ms'),
                'count': len(row.get('warm_1t_runs_ms') or []), 'ram': max((p for p in peaks if p), default=0) / 1048576,
            }
    return data, runs


def seconds(ms):
    if ms < 99.5:
        return f'{ms:.0f} ms'
    return f'{ms / 1000:.2f} s' if ms < 9995 else f'{ms / 1000:.1f} s'


def span(before, after, key):
    if key == 'ram':
        return f'{before:.0f} to {after:.0f}'
    digits = 2 if before < 9995 else 1
    return f'{before / 1000:.{digits}f} to {after / 1000:.{digits}f}'


def gain(share, key):
    if key != 'ram':
        return f'{1 / share:.2f}x'
    percent = round(share * 100 - 100)
    return f'{percent:+d}%'.replace('-', '\u2212') if percent else '0%'


class Sheet:
    def __init__(self):
        self.fig = plt.figure(figsize=(W, H), dpi=DPI, facecolor='#ffffff')
        self.page = self.fig.add_axes((0, 0, 1, 1), zorder=5)
        self.page.set(xlim=(0, W), ylim=(H, 0))
        self.page.patch.set_visible(False)
        self.page.axis('off')

    def text(self, x, y, s, pt=12, color=INK, ha='left'):
        return self.page.text(x, y + CAP * pt / 72, s, fontsize=pt, color=color, ha=ha, va='baseline')

    def end(self, text):
        return text.get_window_extent(self.fig.canvas.get_renderer()).x1 / DPI

    def box(self, x, y, w, h, color):
        self.page.add_patch(Rectangle((x, y), w, h, facecolor=color, linewidth=0))

    def image(self, path, x, y, size):
        logo = Image.open(path).convert('RGBA')
        logo = logo.crop(logo.getchannel('A').point(lambda a: 255 * (a > 24)).getbbox())
        scale = size / max(logo.size)
        w, h = logo.width * scale, logo.height * scale
        logo = logo.resize((round(w * DPI), round(h * DPI)), Image.LANCZOS)
        ax = self.fig.add_axes(((x + (size - w) / 2) / W, 1 - (y + h / 2) / H, w / W, h / H), zorder=6)
        ax.imshow(np.asarray(logo), aspect='auto', interpolation='none')
        ax.axis('off')

    def axes(self, x, y, w, h, count, limit, ticks, labels):
        ax = self.fig.add_axes((x / W, 1 - (y + h) / H, w / W, h / H))
        ax.set(xlim=(0, limit), ylim=(count - 0.5, -0.5), yticks=[], xticks=ticks)
        ax.set_xticklabels(labels, fontsize=10.5)
        ax.set_axisbelow(True)
        ax.grid(axis='x', color=GRID, linewidth=0.7)
        return ax


def leaderboard(sheet, data, runs, left, right, x_bars, top, step, gap):
    def order(s):
        run = runs[s['name'], 'benchy']
        return run['one'] if run['status'] == 'ok' else float('inf')

    groups = [sorted((s for s in data['slicers'] if s['kind'] == kind), key=order) for kind in ('native', 'wasm')]
    starts = [top, top + len(groups[0]) * step + gap]
    space = 0.25
    width = (right - x_bars - space) / 2
    shown = [runs[s['name'], 'benchy'] for g in groups for s in g]
    peak = max(r[key] or 0 for r in shown for key in ('one', 'many'))
    limit = peak / 1000 / (1 - 0.64 / width)

    for title, group, start in zip(('Native', 'WASM'), groups, starts):
        sheet.text(left, start - 0.17, title, 11.5, SOFT)
        for i, s in enumerate(group):
            y = start + (i + 0.5) * step
            sheet.image(LOGOS / f'{LOGO[s["name"]]}.png', left, y, 0.225)
            sheet.text(left + 0.34, y, s['display_name'], 12.5, NEW if s['name'] == AFTER else INK)

    for column, (key, title) in enumerate((('one', '1 thread'), ('many', '16 threads'))):
        x = x_bars + column * (width + space)
        sheet.text(x, top - 0.17, title, 12.5)
        ticks = range(0, int(limit) + 1, 2)
        for group, start in zip(groups, starts):
            last = group is groups[-1]
            ax = sheet.axes(x, start, width, len(group) * step, len(group), limit, ticks, [f'{t} s' if t else '0' for t in ticks])
            ax.tick_params(axis='x', length=3 if last else 0, labelbottom=last)
            ends = {}
            for i, s in enumerate(group):
                y = start + (i + 0.5) * step
                run = runs[s['name'], 'benchy']
                value = run[key]
                if not value:
                    sheet.text(x + 0.08, y, 'did not finish' if run['status'] != 'ok' else '1 thread only', 11.5, SOFT)
                    continue
                color = {AFTER: NEW, BEFORE: OLD}.get(s['name'], OTHER)
                ax.barh(i, value / 1000, height=0.68, color=color, linewidth=0)
                tip = x + value / 1000 / limit * width
                ends[s['name']] = (sheet.end(sheet.text(tip + 0.08, y, seconds(value), 12, NEW if s['name'] == AFTER else INK)), y)
            if AFTER in ends:
                (x_new, y_new), (x_old, y_old) = ends[AFTER], ends[BEFORE]
                turn = max(e for e, y in ends.values() if min(y_new, y_old) <= y <= max(y_new, y_old)) + 0.2
                sheet.page.plot([x_old + 0.07, turn, turn], [y_old, y_old, y_new], color=NEW, linewidth=1.1, solid_joinstyle='miter')
                sheet.page.annotate('', (x_new + 0.05, y_new), (turn, y_new), arrowprops={
                    'arrowstyle': '-|>,head_width=0.16,head_length=0.32', 'color': NEW, 'linewidth': 1.1, 'shrinkA': 0, 'shrinkB': 0})
                factor = runs[BEFORE, 'benchy'][key] / runs[AFTER, 'benchy'][key]
                sheet.text(turn + 0.12, (y_new + y_old) / 2, f'{factor:.2f}x faster', 12.5, NEW)
    return starts[1] + len(groups[1]) * step


def comparison(sheet, runs, left, right, x_bars, top, bottom):
    space = 0.25
    width = (right - x_bars - 2 * space) / 3
    pitch = (bottom - top) / (len(MODELS) + 1)
    result = {}
    for i, name in enumerate([*MODELS.values(), 'Geometric mean']):
        sheet.text(left, top + (i + 0.5) * pitch, name, 12.5)
    for column, (key, title) in enumerate((('one', '1 thread, s'), ('many', '16 threads, s'), ('ram', 'Peak RAM, MiB'))):
        x = x_bars + column * (width + space)
        sheet.text(x, top - 0.17, title, 12.5)
        pairs = [(runs[BEFORE, c][key], runs[AFTER, c][key]) for c in MODELS]
        result[key] = geometric_mean(after / before for before, after in pairs)
        lines = [(after / before, span(before, after, key)) for before, after in pairs] + [(result[key], '')]
        for i, (share, note) in enumerate(lines):
            y = top + (i + 0.5) * pitch
            sheet.text(x, y - 0.15, gain(share, key), 13, NEW)
            sheet.text(x + width, y - 0.15, note, 10.5, SOFT, 'right')
            sheet.box(x, y + 0.02, width, 0.1, OLD)
            sheet.box(x, y + 0.14, width * share, 0.1, NEW)
    return result


def draw(data, runs, out):
    sheet = Sheet()
    left, right, top = 0.5, W - 0.5, 2.4
    middle = 8.95

    bottom = leaderboard(sheet, data, runs, left, 8.4, 2.8, top, 0.375, 0.42)
    sheet.text(left, 1.75, '3DBenchy slicing time', 15)
    share = comparison(sheet, runs, middle, right, 10.6, top, bottom)
    x = sheet.end(sheet.text(middle, 1.75, f'OrcaSlicer on {len(MODELS)} real-world models', 15)) + 0.4
    for color, label in ((OLD, '2.5.5'), (NEW, '2.6-dev')):
        sheet.box(x, 1.675, 0.15, 0.15, color)
        x = sheet.end(sheet.text(x + 0.22, 1.75, label, 12)) + 0.25

    one, many, ram = 1 / share['one'], 1 / share['many'], 100 - 100 * share['ram']
    cpu = data['hardware']['linux-x64'].replace('AMD ', '').replace(' 12-Core Processor', '')
    sheet.text(left, 0.6, f'OrcaSlicer 2.6-dev is {one:.1f}x faster than 2.5.5', 27)
    sheet.text(left, 1.07, f'{one:.2f}x on 1 thread, {many:.2f}x on 16 threads and {ram:.0f}% less peak RAM across {len(MODELS)} real-world models. {cpu}, Linux x64.', 13.5, SOFT)

    counts = [r['count'] for r in runs.values() if r['status'] == 'ok']
    low, high = min(counts), max(counts)
    used = f'the median of {low} to {high} warm runs' if low < high else f'the median of {high} warm runs' if high > 1 else 'one warm run'
    sheet.text(left, H - 0.62, '2.6-dev is the Dec 31 nightly, which includes PRs #18768, #17236, #18102 and #18801.', 10.5, SOFT)
    sheet.text(left, H - 0.4, f'Each time is {used}. WASM slicers run in Node on the same machine. Gladius stops with an error on 3DBenchy.', 10.5, SOFT)
    t = sheet.text(right, H - 0.4, 'Alpaca Engineering', 10.5, SOFT, 'right')
    edge = t.get_window_extent(sheet.fig.canvas.get_renderer()).x0 / DPI
    sheet.image(LOGOS / 'alpaca.png', edge - 0.28, H - 0.4, 0.2)
    sheet.fig.savefig(out, dpi=DPI, facecolor='#ffffff')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--site', type=Path, default=SITE)
    parser.add_argument('--summary', type=Path, nargs='+', default=[SUMMARY])
    parser.add_argument('--out', type=Path, default=OUT)
    args = parser.parse_args()
    draw(*load(args.site, args.summary), args.out)
