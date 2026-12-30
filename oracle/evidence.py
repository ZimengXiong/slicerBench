#!/usr/bin/env python3
import argparse
import json
import math
import os
import re
import struct
import sys
from array import array
from bisect import bisect_left, bisect_right
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median

from PIL import Image, ImageDraw, ImageFont, features

try:
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
except (ImportError, OSError, ValueError):
    pass

CATEGORIES = {
    'geometry': ('missing_layer', 'missing_island', 'dropped_small_island', 'missing_wall', 'hollow_slit_wall',
                 'stray_plastic', 'dimensional_error'),
    'volume': ('double_extrusion', 'overfill', 'underfill', 'half_flow', 'volume_balance'),
    'air_grounding': ('first_layer_in_air', 'floating_extrusion', 'unanchored_bridge', 'free_bridge_end'),
    'supports': ('mid_air_support', 'support_in_air', 'welded_support', 'stray_exterior_support', 'bare_overhang'),
    'firmware_motion': ('bad_number', 'zero_feedrate', 'off_bed', 'z_order', 'e_spike', 'retraction_error',
                        'temp_error', 'syntax_error'),
}
CATEGORY_OF = {name: category for category, names in CATEGORIES.items() for name in names}
MISSING = {'missing_layer', 'missing_island', 'dropped_small_island', 'missing_wall', 'hollow_slit_wall'}
DISPLAY = {
    'orcaslicer': 'OrcaSlicer', 'prusaslicer': 'PrusaSlicer', 'bambustudio': 'Bambu Studio',
    'superslicer': 'SuperSlicer', 'curaengine': 'CuraEngine', 'pancakeslicer': 'PancakeSlicer',
    'pancakeasm': 'PancakeASM', 'makoslicer': 'MakoSlicer', 'kirimoto': 'Kiri:Moto', 'gladius': 'Gladius',
    'mica': 'Mica', 'macslice': 'MacSlice',
}

MODEL, SUPPORT, ADHESION = 0, 1, 2
FIELDS = 7
CONTEXT = 7
SNIPPET = 28

WIDTH, HEIGHT = 880, 460
PANEL = 400
LEFT, RIGHT, TOP = 30, 450, 32
SCALE = 4
MAP = 78

WHITE = '#ffffff'
INK = '#111111'
MUTED = '#666666'
FRAME = '#d0d0d0'
PREVIOUS = '#dddddd'
CURRENT = '#4a5568'
SUPPORTED = '#b7791f'
FAULT = '#c53030'
FONTS = ('Inter-Regular.ttf', 'NimbusSans-Regular.otf', 'LiberationSans-Regular.ttf', 'Arial.ttf', 'arial.ttf')

WORD = re.compile(rb'([XYZEFIJRS])\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)')


class Mesh:
    def __init__(self, path):
        data = Path(path).read_bytes()
        count = struct.unpack_from('<I', data, 80)[0] if len(data) >= 84 else 0
        if len(data) >= 84 and len(data) == 84 + 50 * count:
            corners = [t[3:12] for t in struct.iter_unpack('<12fH', memoryview(data)[84:])]
        else:
            words = data.split()
            found = [i for i, word in enumerate(words) if word.lower() == b'vertex']
            values = [float(v) for i in found for v in words[i + 1:i + 4]]
            corners = [tuple(values[i:i + 9]) for i in range(0, len(values) - 8, 9)]
        if not corners:
            raise ValueError(f'no triangles in {path}')
        self.corners = corners
        self.floor = min(min(c[2], c[5], c[8]) for c in corners)
        self.height = max(max(c[2], c[5], c[8]) for c in corners) - self.floor
        self.bounds = (min(min(c[0], c[3], c[6]) for c in corners), min(min(c[1], c[4], c[7]) for c in corners),
                       max(max(c[0], c[3], c[6]) for c in corners), max(max(c[1], c[4], c[7]) for c in corners))

    def slice(self, heights):
        wanted = sorted(set(heights))
        planes = [self.floor + z - 0.001 for z in wanted]
        found = [[] for _ in planes]
        for ax, ay, az, bx, by, bz, cx, cy, cz in self.corners:
            low = az if az < bz else bz
            low = cz if cz < low else low
            high = az if az > bz else bz
            high = cz if cz > high else high
            first = bisect_right(planes, low)
            if first == len(planes) or planes[first] > high:
                continue
            for i in range(first, bisect_right(planes, high)):
                z = planes[i]
                ends = []
                for px, py, pz, qx, qy, qz in ((ax, ay, az, bx, by, bz), (bx, by, bz, cx, cy, cz),
                                               (cx, cy, cz, ax, ay, az)):
                    if (pz < z) != (qz < z):
                        t = (z - pz) / (qz - pz)
                        ends += (px + (qx - px) * t, py + (qy - py) * t)
                if len(ends) == 4 and (ends[0] != ends[2] or ends[1] != ends[3]):
                    found[i].append(tuple(ends))
        return dict(zip(wanted, found))


class Layer:
    __slots__ = ('z', 'data')

    def __init__(self, z):
        self.z = z
        self.data = array('d')

    def segments(self):
        it = iter(self.data)
        return zip(*[it] * FIELDS)


class Toolpath:
    def __init__(self, path, layer_height=0.2, watch=()):
        data = Path(path).read_bytes()
        self.lines = data.split(b'\n')
        if self.lines and not self.lines[-1]:
            self.lines.pop()
        self.marks = {}
        self.shift = (0.0, 0.0)
        self.parse(layer_height, watch)

    def parse(self, layer_height, watch):
        x = y = z = e = 0.0
        moving = extruding = True
        kind = MODEL
        area = math.pi * 1.75 ** 2 / 4
        layers = {}
        layer = None
        ranges = sorted(watch)
        for number, raw in enumerate(self.lines, 1):
            line = raw.strip()
            head = line[:1]
            if head == b';':
                text = line[1:].strip()
                upper = text.upper()
                if upper.startswith((b'TYPE:', b'FEATURE:')):
                    name = upper.split(b':', 1)[1]
                    if b'SUPPORT' in name:
                        kind = SUPPORT
                    elif any(w in name for w in (b'SKIRT', b'BRIM', b'RAFT', b'CUSTOM', b'TOWER')):
                        kind = ADHESION
                    else:
                        kind = MODEL
                elif upper.startswith(b'FILAMENT_DIAMETER'):
                    value = re.search(rb'\d+\.?\d*', text)
                    if value and 1 < float(value.group()) < 4:
                        area = math.pi * float(value.group()) ** 2 / 4
            elif head in (b'G', b'M', b'g', b'm'):
                code = line.split(b';', 1)[0]
                if head in (b'g', b'm'):
                    code = code.upper()
                match = re.match(rb'[GM]\s*0*(\d+)', code)
                if match:
                    command = head.upper() + match.group(1)
                    if command in (b'G0', b'G1', b'G2', b'G3'):
                        words = dict(WORD.findall(code))
                        nx, ny, nz, ne = x, y, z, e
                        if b'X' in words:
                            nx = float(words[b'X']) + (0 if moving else x)
                        if b'Y' in words:
                            ny = float(words[b'Y']) + (0 if moving else y)
                        if b'Z' in words:
                            nz = float(words[b'Z']) + (0 if moving else z)
                        if b'E' in words:
                            ne = float(words[b'E']) + (0 if extruding else e)
                        spent = ne - e
                        if spent > 1e-7 and (nx != x or ny != y or command in (b'G2', b'G3')):
                            points = [(nx, ny)]
                            if command in (b'G2', b'G3'):
                                points = arc(x, y, nx, ny, words, command == b'G3')
                            length = 0.0
                            px, py = x, y
                            for qx, qy in points:
                                length += math.hypot(qx - px, qy - py)
                                px, py = qx, qy
                            if length > 1e-4:
                                key = round(nz, 3)
                                if layer is None or layer.z != key:
                                    layer = layers.get(key)
                                    if layer is None:
                                        layer = layers[key] = Layer(key)
                                bead = spent * area / (length * layer_height) + layer_height * (1 - math.pi / 4)
                                bead = min(max(bead, 0.12), 1.2)
                                px, py = x, y
                                for qx, qy in points:
                                    layer.data.extend((px, py, qx, qy, bead, number, kind))
                                    px, py = qx, qy
                        x, y, z, e = nx, ny, nz, ne
                    elif command == b'G90':
                        moving = extruding = True
                    elif command == b'G91':
                        moving = extruding = False
                    elif command == b'M82':
                        extruding = True
                    elif command == b'M83':
                        extruding = False
                    elif command == b'G92':
                        words = dict(WORD.findall(code))
                        x = float(words.get(b'X', x))
                        y = float(words.get(b'Y', y))
                        z = float(words.get(b'Z', z))
                        e = float(words.get(b'E', e))
            while ranges and number > ranges[0][1]:
                ranges.pop(0)
            for first, last in ranges:
                if first > number:
                    break
                if number <= last and layer:
                    self.marks[number] = (x, y, layer.z)
        self.layers = [layers[key] for key in sorted(layers)]
        self.heights = [item.z for item in self.layers]

    def level(self, z):
        i = bisect_left(self.heights, z)
        return min(self.heights[max(i - 1, 0):i + 1], key=lambda h: abs(h - z), default=None)

    def at(self, z, layer_height):
        level = self.level(z)
        if level is None or abs(level - z) > layer_height * 0.55:
            return []
        return self.band(level, layer_height * 0.2)

    def below(self, z, layer_height):
        i = bisect_left(self.heights, z - layer_height * 0.3)
        if not i or self.heights[i - 1] < z - layer_height * 1.6:
            return []
        return self.band(self.heights[i - 1], layer_height * 0.2)

    def band(self, z, reach):
        first = bisect_left(self.heights, z - reach)
        last = bisect_right(self.heights, z + reach)
        return [s for item in self.layers[first:last] for s in item.segments()]


def arc(x, y, nx, ny, words, left):
    i, j = float(words.get(b'I', 0)), float(words.get(b'J', 0))
    if b'R' in words and b'I' not in words and b'J' not in words:
        radius = float(words[b'R'])
        dx, dy = nx - x, ny - y
        chord = math.hypot(dx, dy)
        if chord:
            lift = math.sqrt(max(radius * radius - chord * chord / 4, 0)) / chord
            lift *= (1 if left else -1) * math.copysign(1, radius)
            i, j = dx / 2 - dy * lift, dy / 2 + dx * lift
    radius = math.hypot(i, j)
    if radius < 1e-6:
        return [(nx, ny)]
    cx, cy = x + i, y + j
    start = math.atan2(-j, -i)
    sweep = math.atan2(ny - cy, nx - cx) - start
    if left and sweep <= 1e-9:
        sweep += 2 * math.pi
    if not left and sweep >= -1e-9:
        sweep -= 2 * math.pi
    steps = min(max(int(abs(sweep) * radius / 0.3), 2), 720)
    return [(cx + radius * math.cos(start + sweep * k / steps), cy + radius * math.sin(start + sweep * k / steps))
            for k in range(1, steps)] + [(nx, ny)]


def extent(segments):
    if not segments:
        return None
    return (min(min(s[0], s[2]) for s in segments), min(min(s[1], s[3]) for s in segments),
            max(max(s[0], s[2]) for s in segments), max(max(s[1], s[3]) for s in segments))


def middle(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def union(a, b):
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def moved(segments, dx, dy):
    return [(s[0] + dx, s[1] + dy, s[2] + dx, s[3] + dy) + tuple(s[4:]) for s in segments]


def walk(segment, step):
    x0, y0, x1, y1 = segment[:4]
    count = max(int(math.hypot(x1 - x0, y1 - y0) / step), 1)
    for k in range(count + 1):
        yield x0 + (x1 - x0) * k / count, y0 + (y1 - y0) * k / count


def align(mesh, path, layer_height):
    top = min(mesh.height, path.heights[-1]) if path.heights else 0
    heights = [round(top * (k + 0.5) / 9, 3) for k in range(9)]
    layers = {}
    for z in heights:
        found = [s for s in path.at(z, layer_height) if s[6] == MODEL]
        if found:
            layers[path.level(z)] = found
    contours = mesh.slice(layers) if layers else {}
    pairs = [(contours[z], found) for z, found in layers.items() if contours[z]]
    if not pairs:
        return 0.0, 0.0
    offsets = []
    for contour, found in pairs:
        (ax, ay), (bx, by) = middle(extent(contour)), middle(extent(found))
        offsets.append((bx - ax, by - ay))
    whole = middle(extent([s for _, found in pairs for s in found]))
    base = middle(extent([s for contour, _ in pairs for s in contour]))
    choices = [(median(o[0] for o in offsets), median(o[1] for o in offsets)),
               (whole[0] - base[0], whole[1] - base[1]), (0.0, 0.0), *offsets]
    cell = 0.5
    tests = []
    for contour, found in pairs:
        cells = {(int(px // cell), int(py // cell)) for s in found for px, py in walk(s, 0.3)}
        points = [p for s in contour for p in walk(s, 1.0)]
        tests.append((cells, points[::max(len(points) // 300, 1)]))

    def covered(offset):
        dx, dy = offset
        hits = total = 0
        for cells, points in tests:
            total += len(points)
            for px, py in points:
                i, j = int((px + dx) // cell), int((py + dy) // cell)
                hits += (i, j) in cells or (i + 1, j) in cells or (i - 1, j) in cells or (i, j + 1) in cells \
                    or (i, j - 1) in cells
        return hits / max(total, 1)

    best = choices[0]
    score = covered(best)
    for choice in choices[1:]:
        value = covered(choice)
        if value > score + 0.02:
            best, score = choice, value
    return best


def clip(segment, box):
    x0, y0, x1, y1 = segment[:4]
    dx, dy = x1 - x0, y1 - y0
    first, last = 0.0, 1.0
    for p, q in ((-dx, x0 - box[0]), (dx, box[2] - x0), (-dy, y0 - box[1]), (dy, box[3] - y0)):
        if p == 0:
            if q < 0:
                return None
        elif p < 0:
            first = max(first, q / p)
        else:
            last = min(last, q / p)
    if first > last:
        return None
    return (x0 + dx * first, y0 + dy * first, x0 + dx * last, y0 + dy * last) + tuple(segment[4:])


def grown(box, margin):
    return box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin


def pick(fault, *names):
    for name in names:
        if fault.get(name) is not None:
            return fault[name]
    return None


def number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def finite(value):
    if isinstance(value, dict):
        return {str(k): finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [finite(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def slug(value):
    return re.sub(r'[^a-z0-9.+-]+', '_', str(value).lower()).strip('_') or 'unknown'


def display(name):
    return DISPLAY.get(re.sub(r'[^a-z0-9]', '', str(name).lower()), str(name))


def flatten(report):
    if isinstance(report, list):
        return [dict(fault) for fault in report]
    faults = []
    categories = report.get('categories') or {}
    for category, entry in categories.items():
        for fault in entry.get('faults') or []:
            faults.append({'category': category, **fault})
    return faults or [dict(fault) for fault in report.get('faults') or []]


def numbered(faults):
    counts = {}
    for fault in faults:
        name = slug(pick(fault, 'fault_class', 'class') or 'unknown')
        index = counts.get(name, 0)
        counts[name] = index + 1
        yield name, index, fault


def choose(faults, limit):
    ranked = sorted(enumerate(numbered(faults)),
                    key=lambda item: (severity(item[1][2]) != 'major', item[1][1], item[0]))
    return [item for _, item in ranked[:limit]]


def severity(fault):
    return str(fault.get('severity') or 'major').lower()


def span(fault):
    first = int(number(pick(fault, 'gcode_line_start', 'line_start', 'line')) or 0)
    last = int(number(pick(fault, 'gcode_line_end', 'line_end')) or first)
    return first, max(first, last)


def region(fault):
    box = pick(fault, 'bbox_xy', 'bbox')
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    box = [number(v) for v in box]
    if None in box:
        return None
    return min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])


def spot(fault):
    x, y = number(fault.get('x')), number(fault.get('y'))
    return None if x is None or y is None or (x == 0 and y == 0) else (x, y)


def nearest(segments, box):
    inside = [s for s in segments if clip(s, box)]
    if inside:
        inside.sort(key=lambda s: s[5])
        runs = [[inside[0]]]
        for s in inside[1:]:
            if s[5] - runs[-1][-1][5] > 3:
                runs.append([])
            runs[-1].append(s)
        best = max(runs, key=lambda run: sum(math.hypot(s[2] - s[0], s[3] - s[1]) for s in run))
        return int(best[0][5]), int(best[-1][5])
    if not segments:
        return 0, 0
    cx, cy = middle(box)
    best = min(segments, key=lambda s: min(math.hypot(px - cx, py - cy) for px, py in walk(s, 1.0)))
    return int(best[5]), int(best[5])


def snippet(lines, first, last):
    if not lines or first < 1:
        return {'start_line': 0, 'end_line': 0, 'highlight_lines': [], 'lines': []}
    first = min(first, len(lines))
    last = min(last, len(lines))
    start = max(first - CONTEXT, 1)
    end = min(last + CONTEXT, len(lines), start + SNIPPET - 1)
    return {'start_line': start, 'end_line': end, 'highlight_lines': [first, min(last, end)],
            'lines': [{'n': n, 'text': lines[n - 1].rstrip(b'\r').decode('utf-8', 'replace')}
                      for n in range(start, end + 1)]}


def describe(fault, name, z):
    for key in ('metric_label', 'message', 'metric', 'metrics'):
        if isinstance(fault.get(key), str) and fault[key].strip():
            return fault[key].strip()
    words = name.replace('_', ' ')
    value = number(pick(fault, 'metric', 'value'))
    unit = fault.get('unit')
    lead = f'{value:g} {unit} {words}' if value is not None and unit else words[:1].upper() + words[1:]
    return f'{lead} at Z={z:.2f} mm'


def normalize(name, index, fault, path, layer_height, slicer, case, support_mode, reference):
    first, last = span(fault)
    first = first if first <= len(path.lines) else 0
    last = min(last, len(path.lines)) if first else 0
    box = region(fault)
    point = spot(fault)
    z = number(pick(fault, 'z_mm', 'z'))
    z = z if z is not None and z > 0 else None
    marks = [path.marks[n] for n in range(first, min(last, first + 5000) + 1) if n in path.marks] if first else []
    if z is None and marks:
        z = marks[0][2]
    given = pick(fault, 'layer_index', 'layer')
    if z is None and number(given) is not None and path.heights:
        z = path.heights[min(max(int(given) - 1, 0), len(path.heights) - 1)]
    if z is None:
        z = path.heights[0 if first else len(path.heights) // 2] if path.heights else 0.0
    if number(given) is not None:
        layer = int(number(given))
    else:
        layer = bisect_right(path.heights, z + layer_height * 0.3) if path.heights else round(z / layer_height)
    current = path.at(z, layer_height)
    located = box is not None
    if box is None and first:
        beads = [s for s in current if first <= s[5] <= last]
        if point:
            beads = [s for s in (clip(s, grown(point * 2, 5)) for s in beads) if s]
        box = extent(beads)
        if box is None and point:
            box = grown(point * 2, 2)
        if box is None and marks:
            box = extent([m[:2] + m[:2] for m in marks])
        located = box is not None
    if box is None and point:
        box = grown(point * 2, 2)
        located = True
    if box is None:
        box = extent(current) or extent(path.band(z, 1e9)) or (0.0, 0.0, 0.0, 0.0)
    if not first:
        near = current
        if not near and path.heights:
            near = path.band(path.level(z), layer_height * 0.2)
        first, last = nearest(near, box)
    metrics = {}
    for key in ('metrics', 'metric'):
        if isinstance(fault.get(key), dict):
            metrics.update(fault[key])
    for key, value in (('value', fault.get('metric')), *((k, fault.get(k)) for k in ('value', 'limit', 'count'))):
        if number(value) is not None:
            metrics.setdefault(key, value)
    if metrics and fault.get('unit'):
        metrics.setdefault('unit', fault['unit'])
    record = {
        'id': '__'.join((slug(slicer), slug(case), slug(support_mode), name, str(index))),
        'slicer': slicer,
        'case': case,
        'support_mode': support_mode,
        'category': fault.get('category') or CATEGORY_OF.get(name, 'geometry'),
        'fault_class': name,
        'severity': severity(fault),
        'layer_index': layer,
        'z_mm': round(z, 4),
        'bbox_xy': [round(v, 3) for v in box],
        'gcode_line_start': first,
        'gcode_line_end': last,
        'metric_label': describe(fault, name, z),
        'metrics': finite(metrics),
        'gcode_snippet': snippet(path.lines, first, last),
        'image': None,
        'reference_slicer': reference,
    }
    return record, located, bool(span(fault)[0])


def font(size):
    for name in FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


class Panel:
    def __init__(self, view, size=PANEL):
        self.view = view
        self.size = size
        self.zoom = size * SCALE / (view[2] - view[0])
        self.image = Image.new('RGB', (size * SCALE, size * SCALE), WHITE)
        self.draw = ImageDraw.Draw(self.image)

    def point(self, x, y):
        return (x - self.view[0]) * self.zoom, (self.view[3] - y) * self.zoom

    def stroke(self, segments, color, width):
        half = width / 2
        reach = grown(self.view, width / self.zoom)
        for s in segments:
            s = clip(s, reach)
            if s:
                a, b = self.point(s[0], s[1]), self.point(s[2], s[3])
                self.draw.line((a, b), fill=color, width=max(round(width), 1))
                if half > 1.5:
                    for px, py in (a, b):
                        self.draw.ellipse((px - half, py - half, px + half, py + half), fill=color)

    def beads(self, segments, color):
        widths = {}
        for s in segments:
            widths.setdefault(round(s[4], 2), []).append(s)
        for bead, group in widths.items():
            self.stroke(group, color, max(bead * 0.8 * self.zoom, SCALE))

    def box(self, box, color, width):
        a, b = self.point(box[0], box[3]), self.point(box[2], box[1])
        self.draw.rectangle((a, b), outline=color, width=round(width * SCALE))

    def frame(self):
        edge = self.size * SCALE - 1
        self.draw.rectangle((0, 0, edge, edge), outline=FRAME, width=SCALE)

    def finish(self):
        return self.image.reduce(SCALE)


def window(box, part, contour):
    whole = union(part, box)
    side = max(box[2] - box[0], box[3] - box[1])
    limit = max(whole[2] - whole[0], whole[3] - whole[1]) * 1.12
    size = max(side * 2.2, 12.0)
    cx, cy = middle(box)
    widest = size * 2.5
    while size * 1.25 <= widest and not any(
            clip(s, (cx - size * 0.45, cy - size * 0.45, cx + size * 0.45, cy + size * 0.45)) for s in contour):
        size *= 1.25
    if size >= limit:
        size = max(limit, 12.0)
        cx, cy = middle(whole)
    return cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2


def uncovered(contour, box, segments):
    reach = 0.55
    cells = {}
    for s in segments:
        s = clip(s, grown(box, 2.0))
        if s:
            for px, py in walk(s, 0.2):
                cells.setdefault((int(px // reach), int(py // reach)), []).append((px, py))
    found = []
    for s in contour:
        s = clip(s, box)
        if not s:
            continue
        points = list(walk(s, 0.15))
        for a, b in zip(points, points[1:]):
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            i, j = int(mx // reach), int(my // reach)
            if not any(math.hypot(px - mx, py - my) <= reach for u in (-1, 0, 1) for v in (-1, 0, 1)
                       for px, py in cells.get((i + u, j + v), ())):
                found.append(a + b)
    return found


def offending(record, located, explicit, current, contour):
    if not located:
        return [], []
    box = grown(record['bbox_xy'], 0.05)
    if record['fault_class'] in MISSING:
        return [], uncovered(contour, box, current)
    if explicit:
        first, last = record['gcode_line_start'], record['gcode_line_end']
        return [s for s in current if first <= s[5] <= last and clip(s, grown(box, 0.5))], []
    return [s for s in (clip(s, box) for s in current) if s], []


def toolpaths(panel, previous, current, contour):
    panel.beads(previous, PREVIOUS)
    panel.beads([s for s in current if s[6] != SUPPORT], CURRENT)
    panel.beads([s for s in current if s[6] == SUPPORT], SUPPORTED)
    panel.stroke(contour, INK, 1.5 * SCALE)


def minimap(contour, view, part):
    whole = union(part, view)
    size = max(whole[2] - whole[0], whole[3] - whole[1]) * 1.1
    cx, cy = middle(whole)
    small = Panel((cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2), MAP)
    small.stroke(contour, INK, SCALE)
    small.box(view, FAULT, 1)
    small.frame()
    return small.finish()


def ruler(draw, view, face):
    span_mm = view[2] - view[0]
    steps = (0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)
    length = max([s for s in steps if s <= span_mm * 0.25] or [steps[0]])
    pixels = round(length * PANEL / span_mm)
    y = TOP + PANEL + 14
    for left in (LEFT, RIGHT):
        end = left + PANEL - 1
        draw.line((end - pixels, y, end, y), fill=INK, width=1)
        for x in (end - pixels, end):
            draw.line((x, y - 3, x, y + 3), fill=INK, width=1)
        draw.text((end - pixels - 7, y), f'{length:g} mm', fill=INK, font=face, anchor='rm')


def save(image, stem):
    stem.parent.mkdir(parents=True, exist_ok=True)
    if features.check('webp'):
        target = stem.with_name(stem.name + '.webp')
        image.save(target, 'WEBP', lossless=True, quality=90, method=4)
        if target.stat().st_size > 60000:
            for quality in (88, 75, 60):
                image.save(target, 'WEBP', quality=quality, method=6)
                if target.stat().st_size <= 60000:
                    break
        return target
    target = stem.with_name(stem.name + '.png')
    image.quantize(64, dither=Image.Dither.NONE).save(target, 'PNG', optimize=True)
    return target


def render(record, located, explicit, contour, part, path, reference, layer_height, stem):
    z = record['z_mm']
    dx, dy = path.shift
    contour = moved(contour, dx, dy)
    part = (part[0] + dx, part[1] + dy, part[2] + dx, part[3] + dy)
    box = record['bbox_xy']
    view = window(box, part, contour)
    unit = (view[2] - view[0]) / PANEL
    outline = grown(box, max(4 * unit, 0.3))
    current = path.at(z, layer_height)
    beads, gaps = offending(record, located, explicit, current, contour)

    left = Panel(view)
    toolpaths(left, path.below(z, layer_height), current, contour)
    left.beads(beads, FAULT)
    if beads:
        left.stroke(contour, INK, 1.5 * SCALE)
    left.stroke(gaps, FAULT, 4 * SCALE)
    right = Panel(view)
    if reference:
        ox, oy = dx - reference.shift[0], dy - reference.shift[1]
        toolpaths(right, moved(reference.below(z, layer_height), ox, oy), moved(reference.at(z, layer_height), ox, oy),
                  contour)
    else:
        right.stroke(contour, INK, 1.5 * SCALE)
    if located:
        left.box(outline, FAULT, 1)
        right.box(outline, MUTED, 1)
    left.frame()
    right.frame()

    canvas = Image.new('RGB', (WIDTH, HEIGHT), WHITE)
    canvas.paste(left.finish(), (LEFT, TOP))
    canvas.paste(right.finish(), (RIGHT, TOP))
    if union(view, part) != view:
        canvas.paste(minimap(contour, view, part), (LEFT, TOP))
    draw = ImageDraw.Draw(canvas)
    title, small = font(15), font(12)
    base = TOP - 10
    name = display(record['reference_slicer']) if reference else 'STL contour'
    for x, text in ((LEFT, display(record['slicer'])), (RIGHT, name)):
        draw.text((x, base), text, fill=INK, font=title, anchor='ls')
        draw.text((x + PANEL, base), f"Layer {record['layer_index']}    Z = {z:.2f} mm", fill=MUTED, font=small,
                  anchor='rs')
    ruler(draw, view, small)
    return save(canvas, stem)


def generate_fault_evidence(stl_path, gcode_path, faults, out_dir, slicer_name, case_name, support_mode='off',
                            ref_gcode_path=None, ref_slicer_name=None, layer_height=0.20, max_faults_per_case=12):
    chosen = choose(flatten(faults), max_faults_per_case)
    if not chosen:
        return []
    mesh = Mesh(stl_path)
    watch = [(first, min(last, first + 5000)) for first, last in (span(f) for _, _, f in chosen) if first]
    path = Toolpath(gcode_path, layer_height, watch)
    path.shift = align(mesh, path, layer_height)
    reference = None
    if ref_gcode_path:
        reference = Toolpath(ref_gcode_path, layer_height)
        reference.shift = align(mesh, reference, layer_height)
    shown = (ref_slicer_name or 'reference') if reference else None
    entries = [normalize(name, index, fault, path, layer_height, slicer_name, case_name, support_mode, shown)
               for name, index, fault in chosen]
    contours = mesh.slice([record['z_mm'] for record, _, _ in entries])
    folder = Path(out_dir) / 'evidence'
    for record, located, explicit in entries:
        saved = render(record, located, explicit, contours[record['z_mm']], mesh.bounds, path, reference,
                       layer_height, folder / record['id'])
        record['image'] = f'evidence/{saved.name}'
    return [record for record, _, _ in entries]


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def bundle_case(entry, out_dir):
    faults = entry['faults'] if 'faults' in entry else load(entry['oracle_json'])
    records = generate_fault_evidence(
        entry['stl'], entry['gcode'], faults, out_dir, entry['slicer'], entry['case'],
        entry.get('support_mode', 'off'), entry.get('ref_gcode'), entry.get('ref_slicer'),
        entry.get('layer_height', 0.20), entry.get('max_faults', 12))
    if entry.get('platform'):
        for record in records:
            record['platform'] = entry['platform']
    return records


def build_site_bundle(entries, out_dir, base=None, jobs=None):
    out_dir = Path(out_dir)
    bundle = dict(base or {})
    if jobs == 1 or len(entries) < 2:
        results = [bundle_case(entry, out_dir) for entry in entries]
    else:
        with ProcessPoolExecutor(jobs or min(os.cpu_count() or 1, 4)) as pool:
            results = list(pool.map(bundle_case, entries, [out_dir] * len(entries)))
    faults = [record for records in results for record in records]
    ids = [record['id'] for record in faults]
    if len(set(ids)) != len(ids):
        raise ValueError('two entries share the same slicer, case and support mode')
    bundle['faults'] = faults
    bundle['runs'] = [dict(run) for run in bundle.get('runs') or []]
    for run in bundle['runs']:
        run['fault_ids'] = [r['id'] for r in faults
                            if (r['slicer'], r['case'], r['support_mode'])
                            == (run.get('slicer'), run.get('case'), run.get('support_mode', 'off'))
                            and r.get('platform', run.get('platform')) == run.get('platform')]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'benchmark.json').write_text(json.dumps(finite(bundle), indent=2) + '\n', encoding='utf-8')
    return bundle


def main(argv=None):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    one = commands.add_parser('render')
    for flag in ('--stl', '--gcode', '--oracle-json', '--out-dir', '--slicer', '--case'):
        one.add_argument(flag, required=True)
    one.add_argument('--ref-gcode')
    one.add_argument('--ref-slicer')
    one.add_argument('--support-mode', default='off')
    one.add_argument('--layer-height', type=float, default=0.20)
    one.add_argument('--max-faults', type=int, default=12)
    one.add_argument('--json')
    many = commands.add_parser('bundle')
    many.add_argument('--manifest', required=True)
    many.add_argument('--out-dir', required=True)
    many.add_argument('--base')
    many.add_argument('--jobs', type=int)
    args = parser.parse_args(argv)
    if args.command == 'bundle':
        result = build_site_bundle(load(args.manifest), args.out_dir, load(args.base) if args.base else None, args.jobs)
        print(json.dumps({'faults': len(result['faults']), 'path': str(Path(args.out_dir) / 'benchmark.json')}))
        return 0
    report = load(args.oracle_json)
    records = generate_fault_evidence(args.stl, args.gcode, report, args.out_dir, args.slicer, args.case,
                                      args.support_mode, args.ref_gcode, args.ref_slicer, args.layer_height,
                                      args.max_faults)
    text = json.dumps({'recorded': len(flatten(report)), 'rendered': len(records), 'faults': records}, indent=2)
    if args.json:
        Path(args.json).write_text(text + '\n', encoding='utf-8')
    else:
        print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
