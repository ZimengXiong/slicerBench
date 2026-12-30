import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

COMMIT = 'a0cd253'
BLOOD_VERSION = '0.0.26'
BLOOD_INSTALLER = 'https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh'


def find_blood(target):
    found = shutil.which('blood')
    if found:
        return Path(found)
    for folder in (Path.home() / '.blood/bin', target / '.blood/bin', Path('/mnt/4TB/scratch/slicerbench-local/blood/bin')):
        candidate = folder / 'blood'
        if candidate.is_file():
            return candidate
    return None


def build(target):
    env = os.environ.copy()
    blood = find_blood(target)
    if not blood:
        root = target / '.blood'
        installer = target / 'install-blood.sh'
        c.download(BLOOD_INSTALLER, installer)
        c.build(['sh', str(installer), '--version', BLOOD_VERSION, '--root', str(root)], env=env)
        installer.unlink(missing_ok=True)
        blood = root / 'bin/blood'
    env['BLOOD_HOME'] = str(blood.parents[1])
    paths = [str(blood.parent)]
    if not shutil.which('clang'):
        local_llvm = Path('/mnt/4TB/scratch/ps-inc-proof/tools/usr')
        if (local_llvm / 'bin/clang').exists():
            paths.append(str(local_llvm / 'bin'))
            env['LD_LIBRARY_PATH'] = f"{local_llvm / 'lib'}:{env.get('LD_LIBRARY_PATH', '')}".rstrip(':')
    env['PATH'] = ':'.join(paths + [env.get('PATH', '')])
    source = c.github_source('amitabhsh/makoslicer', COMMIT, target)
    c.build([str(blood), 'build', 'makoslicer.main', '--release', '-o', str(target / 'makoslicer')], cwd=source, env=env)
    shutil.rmtree(source, ignore_errors=True)
    shutil.rmtree(target / '.blood', ignore_errors=True)


def command(job):
    p = job.profile
    lw = p['line_width']
    pattern = p['infill_pattern']
    if pattern not in ('grid', 'gyroid', 'lines', 'triangles', 'cubic', 'rectilinear', 'honeycomb', 'alignedrectilinear', 'monotonic', 'concentric'):
        pattern = 'grid'
    support_mode = p.get('support_mode') or ('normal' if p.get('supports') else 'off')
    support_type = 'tree(auto)' if support_mode == 'tree' or p.get('support_type') == 'tree' else 'normal(auto)'
    settings = {
        'gcode_flavor': 'klipper',
        'bed_size_x': p['bed_x'],
        'bed_size_y': p['bed_y'],
        'printable_height': p['bed_z'],
        'nozzle_diameter': p['nozzle_diameter'],
        'filament_diameter': p['filament_diameter'],
        'filament_density': p.get('filament_density', 1.24),
        'filament_flow_ratio': 1.0,
        'filament_max_volumetric_speed': 30,
        'nozzle_temperature': p.get('nozzle_temperature', 210),
        'nozzle_temperature_initial_layer': p.get('nozzle_temperature', 210),
        'layer_height': p['layer_height'],
        'initial_layer_print_height': p['first_layer_height'],
        'line_width': lw,
        'outer_wall_line_width': lw,
        'inner_wall_line_width': lw,
        'top_surface_line_width': lw,
        'internal_solid_infill_line_width': lw,
        'sparse_infill_line_width': lw,
        'initial_layer_line_width': lw,
        'support_line_width': lw,
        'wall_loops': p['walls'],
        'wall_generator': p.get('wall_generator', 'classic'),
        'top_shell_layers': p['top_layers'],
        'bottom_shell_layers': p['bottom_layers'],
        'top_shell_thickness': 0,
        'bottom_shell_thickness': 0,
        'sparse_infill_density': f"{p['infill_density']}%",
        'sparse_infill_pattern': pattern,
        'outer_wall_speed': p['outer_wall_speed'],
        'inner_wall_speed': p['inner_wall_speed'],
        'sparse_infill_speed': p['infill_speed'],
        'internal_solid_infill_speed': p['infill_speed'],
        'travel_speed': p['travel_speed'],
        'default_acceleration': p['default_accel'],
        'outer_wall_acceleration': p['default_accel'],
        'inner_wall_acceleration': p['default_accel'],
        'elefant_foot_compensation': 0,
        'brim_type': 'no_brim',
        'brim_width': p['brim_width'],
        'skirt_loops': p['skirt_loops'],
        'enable_support': 1 if p.get('supports') else 0,
        'support_type': support_type,
        'support_on_build_plate_only': 1 if p.get('support_on_build_plate_only') else 0,
    }
    return {
        'args': ['slice', job.model, '-o', job.output, *c.flags(settings, '-s')],
        'threads': 'none',
    }


c.Slicer(
    __file__,
    command=command,
    build=build,
    version=(['--version'], r'makoslicer (\S+)'),
    binaries={'linux-x64': ['makoslicer'], 'macos-arm64': ['makoslicer']},
    local=['/mnt/4TB/scratch/slicerbench-local/slicers/makoslicer'],
    commands=['makoslicer'],
).main()
