import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

COMMIT = 'e2eea073374a150c52ac3fc07f0e1c8e424462e7'
SCRATCH = Path('/mnt/4TB/scratch')
AVX512 = {'avx512f', 'avx512dq', 'avx512bw', 'avx512vl', 'avx512ifma', 'avx512vbmi', 'avx512_vbmi2'}


def linux_names():
    info = Path('/proc/cpuinfo')
    words = set(info.read_text().split()) if info.exists() else set()
    return ['panasm', 'panasm-avx2'] if AVX512 <= words else ['panasm-avx2']


def build(target):
    tools = ['nasm', 'ld'] if c.SYSTEM == 'Linux' else ['clang']
    if missing := [tool for tool in tools if not shutil.which(tool)]:
        raise RuntimeError('install ' + ' and '.join(missing) + ' to build PancakeASM')
    source = c.github_source('ZimengXiong/PancakeSlicer', COMMIT, target)
    c.build(['sh', source / 'build.sh'])
    for path in source.glob('panasm*'):
        shutil.move(path, target)
    shutil.rmtree(source)


def command(job):
    p = job.profile
    if job.model.suffix.lower() != '.stl':
        raise RuntimeError('PancakeASM reads binary STL files only')
    values = {
        'layer-height': p['layer_height'], 'first-layer-height': p['first_layer_height'], 'line-width': p['line_width'],
        'walls': p['walls'], 'top-layers': p['top_layers'], 'bottom-layers': p['bottom_layers'],
        'infill': p['infill_density'], 'infill-pattern': p['infill_pattern'],
        'bed-x': p['bed_x'], 'bed-y': p['bed_y'], 'bed-z': p['bed_z'],
        'speed': p['inner_wall_speed'], 'outer-wall-speed': p['outer_wall_speed'], 'travel-speed': p['travel_speed'],
        'brim-width': p['brim_width'], 'skirt-loops': p['skirt_loops'], 'threads': min(24, job.threads),
    }
    words = [word for key, value in values.items()
             for word in ('--' + key, value if isinstance(value, str) else c.number(value))]
    if p['supports']:
        words.append('--supports')
        if p['support_on_build_plate_only']:
            usage = c.run([job.binary], stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout
            if b'--support-on-build-plate-only' not in usage:
                raise RuntimeError(f'{job.binary} has no --support-on-build-plate-only option')
            words.append('--support-on-build-plate-only')
    return {'args': [job.model, job.output, *words], 'threads': 'native'}


c.Slicer(
    __file__,
    command=command,
    build=build,
    binaries={'linux-x64': linux_names(), 'macos-arm64': ['panasm-arm64']},
    legacy=['panasm'],
    local=[SCRATCH / 'panasm-oracle/builds/v24', SCRATCH / 'panasm-oracle/builds/opus', SCRATCH / 'panasm-supports-upgrade'],
    commands=['panasm'],
).main()
