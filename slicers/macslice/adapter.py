import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

COMMIT = '618507617041b5640ca8e69f060963fac019638d'
PATTERNS = {'rectilinear': 'lines', 'line': 'lines'}


def split_crc(path):
    source = path.read_text()
    start = source.index('crc = t[7 * 256 +')
    end = source.index('i += 8', start)
    terms = [term.strip() for term in source[start:end].removeprefix('crc =').split(' ^ ')]
    lines = [f"crc {'^=' if i else '='} t[{re.fullmatch(r't.(.*).', term)[1]}]" for i, term in enumerate(terms)]
    path.write_text(source[:start] + '\n'.join(lines) + '\n' + source[end:])


def build(target):
    if not shutil.which('swift'):
        raise RuntimeError('install Xcode 26 to build MacSlice')
    core = c.github_source('dshills/MacSlice', COMMIT, target) / 'Core'
    split_crc(core / 'Sources/SliceIO/Zip.swift')
    env = dict(os.environ)
    versions = sorted(Path('/Applications').glob('Xcode_26*.app'), key=lambda path: [int(n) for n in re.findall(r'\d+', path.name)])
    if versions:
        env['DEVELOPER_DIR'] = str(versions[-1] / 'Contents/Developer')
    limits = [word for flag in ('-solver-expression-time-threshold=900', '-solver-memory-threshold', '4000000000',
                                '-solver-scope-threshold=100000000')
              for word in ('-Xswiftc', '-Xfrontend', '-Xswiftc', flag)]
    c.build(['swift', 'build', '-c', 'release', '--product', 'macslice', *limits], cwd=core, env=env)
    release = (core / '.build/release').resolve()
    shutil.move(release / 'macslice', target)
    for bundle in release.glob('*.bundle'):
        shutil.move(bundle, target)
    shutil.rmtree(core.parent)


def command(job):
    p = job.profile
    values = c.read_json('macslice.json') | {
        'process.layerHeight': p['layer_height'], 'process.firstLayerHeight': p['first_layer_height'],
        **{f'process.{key}': p['line_width'] for key in ('lineWidth', 'outerWallLineWidth', 'infillLineWidth', 'firstLayerLineWidth')},
        'process.wallCount': p['walls'], 'process.topLayers': p['top_layers'], 'process.bottomLayers': p['bottom_layers'],
        'process.infillDensity': p['infill_density'],
        'process.infillPattern': PATTERNS.get(p['infill_pattern'], p['infill_pattern']),
        'process.outerWallSpeed': p['outer_wall_speed'], 'process.innerWallSpeed': p['inner_wall_speed'],
        'process.sparseInfillSpeed': p['infill_speed'], 'process.solidInfillSpeed': p['infill_speed'],
        'process.travelSpeed': p['travel_speed'], 'process.defaultAcceleration': p['default_accel'],
        'process.outerWallAcceleration': min(3000, p['default_accel']),
        'process.supportEnabled': bool(p['supports']),
        'process.adhesionType': 'brim' if p['brim_width'] else 'skirt' if p['skirt_loops'] else 'none',
        'process.brimWidth': p['brim_width'], 'process.skirtLoops': p['skirt_loops'],
        'filament.diameter': p['filament_diameter'], 'printer.nozzleDiameter': p['nozzle_diameter'],
        'printer.bedWidth': p['bed_x'], 'printer.bedDepth': p['bed_y'], 'printer.maxHeight': p['bed_z'],
    }
    if p['supports']:
        values |= {'process.supportStyle': 'normal', 'process.supportOnBuildPlateOnly': bool(p['support_on_build_plate_only'])}
    job.write('settings.json', values)
    return {'args': ['slice', job.model, '-o', job.output, '--printer', 'voron-24-350', '--filament', 'pla',
                     '--process', 'std-020', *c.flags(values, '--set')]}


c.Slicer(
    __file__,
    command=command,
    build=build,
    binaries={'macos-arm64': ['macslice']},
    legacy=['macslice-built'],
    commands=['macslice'],
).main()
