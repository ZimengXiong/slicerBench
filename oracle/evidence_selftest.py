#!/usr/bin/env python3
import argparse
import contextlib
import io
import json
import math
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evidence

LAYER = 0.2
BEAD = 0.45
BED = 175.0
KEYS = ['id', 'slicer', 'case', 'support_mode', 'category', 'fault_class', 'severity', 'layer_index', 'z_mm', 'bbox_xy',
        'gcode_line_start', 'gcode_line_end', 'metric_label', 'metrics', 'gcode_snippet', 'image', 'reference_slicer']
CRIMSON = (197, 48, 48)
STEEL = (74, 85, 104)
FAINT = (221, 221, 221)


def box(x0, y0, z0, x1, y1, z1):
    v = [(x, y, z) for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    quads = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))
    return [t for a, b, c, d in quads for t in ((v[a], v[b], v[c]), (v[a], v[c], v[d]))]


def shape():
    return box(0, 0, 0, 40, 24, 2) + box(4, 4, 2, 20, 20, 8)


def write_binary(path, triangles):
    data = bytearray(80) + struct.pack('<I', len(triangles))
    for a, b, c in triangles:
        data += struct.pack('<12fH', 0, 0, 0, *a, *b, *c, 0)
    path.write_bytes(data)


def write_ascii(path, triangles):
    rows = ['solid part']
    for t in triangles:
        rows += ['facet normal 0 0 0', 'outer loop', *(f'vertex {x} {y} {z}' for x, y, z in t), 'endloop', 'endfacet']
    path.write_text('\n'.join([*rows, 'endsolid part']) + '\n')


class Writer:
    def __init__(self, absolute=False, ending='\n'):
        self.rows = ['; synthetic', 'G21', 'G90', 'M82' if absolute else 'M83', 'M104 S220', 'G28']
        self.absolute = absolute
        self.ending = ending
        self.e = 0.0

    def add(self, row):
        self.rows.append(row)
        return len(self.rows)

    def line(self, x0, y0, x1, y1, flow=1.0):
        area = (BEAD - LAYER * (1 - math.pi / 4)) * LAYER
        spent = math.hypot(x1 - x0, y1 - y0) * area * flow / (math.pi * 1.75 ** 2 / 4)
        self.e = self.e + spent if self.absolute else spent
        self.add(f'G0 X{x0 + BED:.3f} Y{y0 + BED:.3f} F12000')
        return self.add(f'G1 X{x1 + BED:.3f} Y{y1 + BED:.3f} E{self.e:.5f} F3000')

    def loop(self, x0, y0, x1, y1, skip=None):
        sides = ((x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0))
        return [self.line(*side) for i, side in enumerate(sides) if i != skip]

    def save(self, path):
        path.write_bytes((self.ending.join(self.rows) + self.ending).encode())


def slice_part(path, faulty, **options):
    out = Writer(**options)
    marks = {}
    for index in range(1, 41):
        z = round(index * LAYER, 3)
        out.add(';LAYER_CHANGE')
        out.add(f';Z:{z:g}')
        out.add(f'G0 Z{z:.3f} F720')
        x0, y0, x1, y1 = (-20, -12, 20, 12) if index <= 10 else (-16, -8, 0, 8)
        for wall in range(2):
            out.add(';TYPE:Outer wall' if not wall else ';TYPE:Inner wall')
            inset = BEAD * (wall + 0.5)
            skip = 1 if faulty and index == 30 else None
            out.loop(x0 + inset, y0 + inset, x1 - inset, y1 - inset, skip)
            if faulty and index == 35 and not wall:
                marks['double'] = (out.loop(x0 + inset, y0 + inset, x1 - inset, y1 - inset)[0] - 1, len(out.rows))
        out.add(';TYPE:Internal solid infill' if index <= 10 else ';TYPE:Sparse infill')
        pitch = BEAD if index <= 10 else 2.0
        y = y0 + 2 * BEAD + pitch / 2
        while y < y1 - 2 * BEAD - 0.1:
            out.line(x0 + 2 * BEAD, y, x1 - 2 * BEAD, y)
            y += pitch
        if faulty and index == 20:
            marks['floating'] = (out.line(6, 1, 12, 1), out.line(12, 1.5, 6, 1.5))
    out.add('M104 S0')
    out.save(path)
    return marks


def report(marks, lines=True):
    def at(name):
        return dict(gcode_line_start=marks[name][0], gcode_line_end=marks[name][1]) if lines else {}
    return {'categories': {
        'air_grounding': {'faults': [
            {'class': 'floating_extrusion', 'severity': 'major', 'z': 4.0, 'bbox': [181, 175.7, 187, 176.8],
             'metrics': {'length_mm': 12.0, 'bad': float('nan')}, **at('floating')}]},
        'geometry': {'faults': [
            {'class': 'missing_wall', 'severity': 'major', 'z_mm': 6.0, 'bbox_xy': [173.6, 167, 175.2, 183],
             'message': '16 mm of wall missing at Z=6.00 mm'}]},
        'volume': {'faults': [
            {'class': 'double_extrusion', 'severity': 'minor', 'z': 7.0, 'bbox': [159, 167, 175, 183],
             **at('double')}]},
        'supports': {'faults': []},
        'firmware_motion': {'faults': [
            {'class': 'zero_feedrate', 'severity': 'major', 'line': 40}]}}}


def pixels(image, color, area):
    return sum(count for count, c in image.crop(area).getcolors(1 << 20)
               if all(abs(a - b) <= 14 for a, b in zip(c, color)))


LEFT = (120, 40, 429, 425)
RIGHT = (451, 33, 849, 431)


def check_records(folder, records, text):
    rows = text.split('\n')
    for record in records:
        assert [k for k in record if k != 'platform'] == KEYS, list(record)
        clip = record['gcode_snippet']
        assert clip['lines'] and len(clip['lines']) <= 28, clip
        assert clip['lines'][0]['n'] == clip['start_line'] and clip['lines'][-1]['n'] == clip['end_line']
        for row in clip['lines']:
            assert rows[row['n'] - 1] == row['text'], row
        assert clip['start_line'] <= clip['highlight_lines'][0] <= clip['highlight_lines'][1] <= clip['end_line']
        assert clip['highlight_lines'][0] == record['gcode_line_start']
        target = folder / record['image']
        assert target.is_file() and 1000 < target.stat().st_size < 60000, (target, target.stat().st_size)
        image = Image.open(target).convert('RGB')
        assert image.size == (880, 460)
        assert all(image.getpixel(p) == (255, 255, 255) for p in ((0, 0), (879, 0), (0, 459), (440, 200)))
        assert pixels(image, CRIMSON, RIGHT) == 0, record['id']
    json.dumps(records, allow_nan=False)


def test_exact_lines(work):
    records = evidence.generate_fault_evidence(
        work['stl'], work['bad'], report(work['marks']), work['dir'] / 'exact', 'makoslicer', 'step',
        ref_gcode_path=work['good'], ref_slicer_name='orcaslicer')
    check_records(work['dir'] / 'exact', records, work['bad'].read_text())
    found = {r['fault_class']: r for r in records}
    assert set(found) == {'floating_extrusion', 'missing_wall', 'double_extrusion', 'zero_feedrate'}
    floating = found['floating_extrusion']
    assert floating['id'] == 'makoslicer__step__off__floating_extrusion__0'
    assert (floating['gcode_line_start'], floating['gcode_line_end']) == work['marks']['floating']
    assert floating['gcode_snippet']['highlight_lines'] == list(work['marks']['floating'])
    assert floating['gcode_snippet']['start_line'] == work['marks']['floating'][0] - 7
    assert floating['layer_index'] == 20 and floating['category'] == 'air_grounding'
    assert floating['metrics'] == {'length_mm': 12.0, 'bad': None}
    assert found['missing_wall']['metric_label'] == '16 mm of wall missing at Z=6.00 mm'
    assert found['zero_feedrate']['gcode_line_start'] == 40 and found['zero_feedrate']['z_mm'] == 0.2
    for name in ('floating_extrusion', 'missing_wall', 'double_extrusion'):
        image = Image.open(work['dir'] / 'exact' / found[name]['image']).convert('RGB')
        assert pixels(image, CRIMSON, LEFT) > 300, name
        assert pixels(image, STEEL, RIGHT) > 300, name
        if name != 'double_extrusion':
            area = (150, 180, 320, 280) if name == 'floating_extrusion' else LEFT
            assert (pixels(image, FAINT, area) > 100) == (name == 'missing_wall'), name


def test_located_lines(work):
    records = evidence.generate_fault_evidence(
        work['stl'], work['bad'], report(work['marks'], False), work['dir'] / 'located', 'makoslicer', 'step')
    check_records(work['dir'] / 'located', records, work['bad'].read_text())
    found = {r['fault_class']: r for r in records}
    floating = found['floating_extrusion']
    assert (floating['gcode_line_start'], floating['gcode_line_end']) == work['marks']['floating'], floating
    assert floating['reference_slicer'] is None
    first, last = work['marks']['double']
    double = found['double_extrusion']
    assert double['gcode_line_start'] <= first and double['gcode_line_end'] >= last, double


def test_alignment(work):
    mesh = evidence.Mesh(work['stl'])
    text = evidence.Mesh(work['ascii'])
    assert mesh.bounds == text.bounds and len(mesh.corners) == len(text.corners) == 24
    assert len(mesh.slice([2.0])[2.0]) == 8 and evidence.extent(mesh.slice([2.0])[2.0]) == (0, 0, 40, 24)
    assert evidence.extent(mesh.slice([8.0])[8.0]) == (4, 4, 20, 20)
    for path in (work['good'], work['bad'], work['absolute']):
        shift = evidence.align(mesh, evidence.Toolpath(path), LAYER)
        assert abs(shift[0] - 155) < 0.03 and abs(shift[1] - 163) < 0.03, (path.name, shift)


def test_dialects(work):
    good, absolute = evidence.Toolpath(work['good']), evidence.Toolpath(work['absolute'])
    assert good.heights == absolute.heights and len(good.heights) == 40
    for a, b in zip(good.at(4.0, LAYER), absolute.at(4.0, LAYER)):
        assert a[:4] == b[:4] and abs(a[4] - b[4]) < 0.01 and a[5] == b[5]
        assert abs(a[4] - BEAD) < 0.01
    assert not evidence.snippet(absolute.lines, 9, 9)['lines'][0]['text'].endswith('\r')
    path = work['dir'] / 'arc.gcode'
    path.write_text('G90\nM83\nG0 X10 Y0 Z.2\nG3 X-10 Y0 I-10 J0 E1\nG2 X10 Y0 R10 E1\nG3 X10 Y0 I-10 J0 E2\n'
                    'G1 XNaN Y5 E1\n; FEATURE: Support\nG91\nG1 X5 E.2\n')
    arcs = evidence.Toolpath(path)
    segments = arcs.at(0.2, LAYER)
    for number, length in ((4, 10 * math.pi), (5, 10 * math.pi), (6, 20 * math.pi)):
        total = sum(math.hypot(s[2] - s[0], s[3] - s[1]) for s in segments if s[5] == number)
        assert abs(total - length) < 0.05, (number, total)
    assert all(abs(math.hypot(s[2], s[3]) - 10) < 1e-6 for s in segments if s[5] < 7)
    assert segments[-1][5:] == (10, evidence.SUPPORT) and segments[-1][2] - segments[-1][0] == 5


def test_edges(work):
    faults = [{'class': 'missing_wall', 'severity': 'minor', 'z': 6, 'bbox': [173, 167, 175, 183]}] * 5
    faults += [{'fault_class': 'missing_layer', 'z': 50.0}, {'class': 'volume_balance', 'metric': 1.4, 'unit': 'x'},
               {'class': 'off_bed', 'z': 0.2, 'bbox': [400, 170, 410, 180], 'line': 10 ** 9}]
    records = evidence.generate_fault_evidence(work['stl'], work['bad'], faults, work['dir'] / 'edges', 'mako slicer',
                                               'step', 'tree', work['good'], 'orcaslicer', max_faults_per_case=5)
    check_records(work['dir'] / 'edges', records, work['bad'].read_text())
    assert [r['fault_class'] for r in records] == ['missing_layer', 'volume_balance', 'off_bed', 'missing_wall',
                                                   'missing_wall']
    assert records[1]['metric_label'].startswith('1.4 x volume balance')
    assert records[-1]['id'] == 'mako_slicer__step__tree__missing_wall__1'
    assert evidence.generate_fault_evidence(work['stl'], work['bad'], [], work['dir'], 'a', 'b') == []


def test_points(work):
    first, last = work['marks']['floating']
    faults = [{'class': 'floating_extrusion', 'severity': 'major', 'count': 2, 'value': 6, 'limit': 1, 'unit': 'mm',
               'x': 184, 'y': 176, 'z': 4, 'line': first, 'message': '6 mm printed in air'},
              {'class': 'missing_wall', 'severity': 'major', 'count': 1, 'value': 16, 'limit': 1, 'unit': 'mm',
               'x': 175, 'y': 175, 'z': 6, 'message': ''},
              {'class': 'double_extrusion', 'severity': 'major', 'x': 159.2, 'y': 175, 'z': 7},
              {'class': 'temp_error', 'severity': 'minor', 'x': 0, 'y': 0, 'z': 0, 'line': 5}]
    records = evidence.generate_fault_evidence(work['stl'], work['bad'], faults, work['dir'] / 'points', 'makoslicer',
                                               'step', ref_gcode_path=work['good'], ref_slicer_name='orcaslicer')
    check_records(work['dir'] / 'points', records, work['bad'].read_text())
    floating, wall, double, heater = records
    assert floating['gcode_line_start'] == floating['gcode_line_end'] == first
    assert floating['bbox_xy'] == [181, 176, 187, 176] and floating['metric_label'] == '6 mm printed in air'
    assert floating['metrics'] == {'value': 6, 'limit': 1, 'count': 2, 'unit': 'mm'}
    assert wall['bbox_xy'] == [173, 173, 177, 177] and wall['metric_label'] == '16 mm missing wall at Z=6.00 mm'
    assert heater['gcode_line_start'] == 5 and heater['z_mm'] == 0.2
    for record in (floating, wall, double):
        image = Image.open(work['dir'] / 'points' / record['image']).convert('RGB')
        assert pixels(image, CRIMSON, LEFT) > 300, record['id']


def test_png(work):
    with mock.patch.object(evidence.features, 'check', return_value=False):
        records = evidence.generate_fault_evidence(work['stl'], work['bad'], report(work['marks']),
                                                   work['dir'] / 'png', 'makoslicer', 'step')
    assert all(r['image'].endswith('.png') for r in records)
    for record in records:
        target = work['dir'] / 'png' / record['image']
        assert target.stat().st_size < 60000 and Image.open(target).size == (880, 460)


def test_commands(work):
    source = work['dir'] / 'oracle.json'
    source.write_text(json.dumps(report(work['marks'])))
    out = work['dir'] / 'cli'
    result = subprocess.run(
        [sys.executable, evidence.__file__, 'render', '--stl', work['stl'], '--gcode', work['bad'], '--oracle-json',
         source, '--out-dir', out, '--slicer', 'makoslicer', '--case', 'step', '--ref-gcode', work['good'],
         '--ref-slicer', 'orcaslicer', '--support-mode', 'off'], capture_output=True, text=True, check=True)
    result = json.loads(result.stdout)
    assert result['recorded'] == result['rendered'] == 4
    check_records(out, result['faults'], work['bad'].read_text())
    entry = dict(stl=str(work['stl']), gcode=str(work['bad']), oracle_json=str(source), slicer='makoslicer', case='step',
                 ref_gcode=str(work['good']), ref_slicer='orcaslicer', platform='linux-x64')
    clean = dict(entry, slicer='orcaslicer', gcode=str(work['good']), faults=[])
    base = {'suite': 'ci', 'runs': [{'slicer': s, 'case': 'step', 'support_mode': 'off', 'platform': p}
                                    for s, p in (('makoslicer', 'linux-x64'), ('makoslicer', 'wasm'),
                                                 ('orcaslicer', 'linux-x64'))]}
    manifest, start = work['dir'] / 'manifest.json', work['dir'] / 'base.json'
    manifest.write_text(json.dumps([entry, clean]))
    start.write_text(json.dumps(base))
    site = work['dir'] / 'site'
    with contextlib.redirect_stdout(io.StringIO()):
        evidence.main(['bundle', '--manifest', str(manifest), '--base', str(start), '--out-dir', str(site)])
    bundle = json.loads((site / 'benchmark.json').read_text())
    assert bundle['suite'] == 'ci' and len(bundle['faults']) == 4
    assert [len(run['fault_ids']) for run in bundle['runs']] == [4, 0, 0]
    check_records(site, bundle['faults'], work['bad'].read_text())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--keep')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(args.keep or temporary).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        work = {'dir': folder, 'stl': folder / 'step.stl', 'ascii': folder / 'step_ascii.stl',
                'good': folder / 'good.gcode', 'bad': folder / 'bad.gcode', 'absolute': folder / 'absolute.gcode'}
        write_binary(work['stl'], shape())
        write_ascii(work['ascii'], shape())
        slice_part(work['good'], False)
        slice_part(work['absolute'], False, absolute=True, ending='\r\n')
        work['marks'] = slice_part(work['bad'], True)
        failed = 0
        for name, test in list(globals().items()):
            if name.startswith('test_'):
                start = time.perf_counter()
                try:
                    test(work)
                    print(f'ok   {name[5:]} {time.perf_counter() - start:.2f}s')
                except Exception as error:
                    failed += 1
                    print(f'FAIL {name[5:]} line {error.__traceback__.tb_next.tb_lineno} {type(error).__name__}: {error}')
        for image in sorted((folder / 'exact').glob('evidence/*')):
            print(f'{image.stat().st_size / 1000:.1f} KB {image.name}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
