import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

RELEASE = 'https://github.com/GladiusSlicer/GladiusSlicer/releases/download/v0.3.0a/'
PATTERNS = {'rectilinear': 'Linear', 'line': 'Linear', 'grid': 'Rectilinear', 'triangles': 'Triangle',
            'cubic': 'Cubic', 'lightning': 'Lightning'}


def command(job):
    p = job.profile
    values = c.read_json('gladius.json')
    values |= {
        'layer_height': p['layer_height'], 'layer_width': p['line_width'], 'nozzle_diameter': p['nozzle_diameter'],
        'number_of_perimeters': p['walls'], 'top_layers': p['top_layers'], 'bottom_layers': p['bottom_layers'],
        'infill_percentage': p['infill_density'] / 100,
        'partial_infill_type': PATTERNS.get(p['infill_pattern'], 'Rectilinear'),
        'print_x': p['bed_x'], 'print_y': p['bed_y'], 'print_z': p['bed_z'],
    }
    values['filament']['diameter'] = p['filament_diameter']
    values['speed'] |= {'outer_perimeter': p['outer_wall_speed'], 'inner_perimeter': p['inner_wall_speed'],
                        'infill': p['infill_speed'], 'solid_infill': p['infill_speed'], 'travel': p['travel_speed']}
    values['acceleration'] |= {key: p['default_accel'] for key in ('inner_perimeter', 'infill', 'solid_infill')}
    values['acceleration']['outer_perimeter'] = min(3000, p['default_accel'])
    if p['brim_width']:
        values['brim_width'] = p['brim_width']
    if p['skirt_loops']:
        values['skirt'] = {'layers': 1, 'distance': 3}
    if p['supports']:
        values['support'] = {'max_overhang_angle': 90 - c.SUPPORT_ANGLE, 'support_spacing': 3}
    config = job.write('config.json', values)
    if job.model.suffix.lower() == '.stl':
        source = {'Auto': str(job.model)}
    else:
        source = {'Raw': [str(job.model), [[float(i == j) for j in range(4)] for i in range(4)]]}
    return {'args': ['-j', job.threads, '-s', config, '-o', job.output, json.dumps(source)], 'threads': 'native'}


c.Slicer(
    __file__,
    command=command,
    binaries={
        'linux-x64': ['target/x86_64-unknown-linux-gnu/release/gladius_slicer', 'gladius_slicer'],
        'windows-x64': ['gladius_slicer.exe'],
    },
    packages={
        'linux-x64': (RELEASE + 'gladius_slicer.tar.gz', None),
        'windows-x64': (RELEASE + 'gladius_slicer.exe', None),
    },
    legacy=['gladius'],
    local=['/mnt/4TB/scratch/slicer-bench-apples/work/gladius'],
    commands=['gladius_slicer'],
).main()
