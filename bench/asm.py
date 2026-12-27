import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
from zipfile import ZipFile

import profiles
import slicers

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'work'
HERE = ROOT / 'bench'
MODELS = json.loads((HERE / 'asm.json').read_text())
CASES = 'benchy pi4_case mini_z_bottom gridfinity_5x3 nema23_gearbox moon_tycho tree_arm xl_benchy xl_plate'.split()
PLATES = {name: f'cases/{name}/plate.stl' for name in CASES}
PLATES.update({f'voron_{i}': f'nine/{i}/plate.stl' for i in range(1, 10)})
PINS = dict(reversed(line.split()) for line in (HERE / 'plates.sha256').read_text().splitlines())


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def models():
    folder = WORK / 'asm'
    folder.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, item in MODELS.items():
        path = folder / f'{name}.stl'
        if not path.exists():
            subprocess.run(['curl', '-fsSL', '--retry', '3', item['url'], '-o', path], check=True)
        if digest(path) != item['sha256']:
            raise ValueError(f'{name} checksum mismatch')
        if name == 'vesta':
            data = bytearray(path.read_bytes())
            for offset in range(96, len(data), 50):
                points = struct.unpack_from('<9f', data, offset)
                struct.pack_into('<9f', data, offset, *(v * 0.2 for v in points))
            path = folder / 'vesta_20pct.stl'
            path.write_bytes(data)
        paths[name] = path
    for name, relative in PLATES.items():
        path = WORK / relative
        if digest(path) != PINS[relative]:
            raise ValueError(f'{name} checksum mismatch')
        paths[name] = path
    with ZipFile(ROOT / 'plattertest.stl.zip') as archive:
        paths['plattertest'] = Path(archive.extract('plattertest.stl', folder))
    return paths


def measure(command, output):
    output.unlink(missing_ok=True)
    with (WORK / 'asm.log').open('w') as log:
        run = subprocess.run([WORK / 'measure', *command], stdout=subprocess.PIPE, stderr=log, text=True)
    if run.returncode or not output.stat().st_size:
        raise RuntimeError(f'{command[0]} failed, see work/asm.log')
    return run.stdout.split()


def prove(vm, output, name):
    result = subprocess.run([vm, '--json', '-', output], stdout=subprocess.PIPE)
    (WORK / 'asm' / f'{name}-{output.stem}.json').write_bytes(result.stdout)
    report, = json.loads(result.stdout)
    if report['verdict'] not in ('PASS', 'FAIL') or not report['moves']:
        raise RuntimeError(report)
    return report['verdict'], report['layers']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--panasm', type=Path, default=WORK / 'panasm/panasm')
    parser.add_argument('--engine', type=Path, default=WORK / 'dev')
    parser.add_argument('--vm', type=Path, required=True)
    parser.add_argument('--runs', type=int, default=5)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error('runs must be positive')
    inputs = models()
    slicers.use('everyday')
    profiles.change(slicers.CONFIGS / 'process.json', {'sparse_infill_pattern': 'rectilinear'})
    tools = ['panasm', 'pancakeslicer']
    outputs = {tool: WORK / f'{tool}.gcode' for tool in tools}
    with (WORK / 'asm.csv').open('w', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['model', 'slicer', 'trial', 'load1', 'wall_ms', 'cpu_ms', 'rss_kib',
                         'binary_bytes', 'gcode_bytes', 'vm', 'layers', 'stl_sha256'])
        for name, path in inputs.items():
            checksum = digest(path)
            commands = {'panasm': [args.panasm.resolve(), path, outputs['panasm']],
                        'pancakeslicer': slicers.pancake(args.engine, path, outputs['pancakeslicer'])}
            if name == 'knight':
                for tool in tools:
                    measure(commands[tool], outputs[tool])
            print(name, flush=True)
            for trial in range(1, args.runs + 1):
                for tool in tools if trial % 2 else tools[::-1]:
                    load = os.getloadavg()[0]
                    output = outputs[tool]
                    times = measure(commands[tool], output)
                    vm, layers = prove(args.vm, output, name) if trial == args.runs else ('', '')
                    writer.writerow([name, tool, trial, round(load, 2), *times, commands[tool][0].stat().st_size,
                                     output.stat().st_size, vm, layers, checksum])
                    f.flush()
                    print(trial, tool, *times, vm, flush=True)


if __name__ == '__main__':
    main()
