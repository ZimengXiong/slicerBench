import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ROOT / 'configs'
SYSTEM = platform.system()
ARCH = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x64'
PLATFORM = {'Linux': 'linux', 'Darwin': 'macos', 'Windows': 'windows'}.get(SYSTEM, SYSTEM.lower()) + '-' + ARCH
BEAD = 1 - 3.14159265 / 4
SUPPORT_ANGLE = 40

PROFILE = {
    'bed_x': 350, 'bed_y': 350, 'bed_z': 350, 'nozzle_diameter': 0.4, 'filament_diameter': 1.75,
    'layer_height': 0.2, 'first_layer_height': 0.2, 'line_width': 0.45, 'walls': 2, 'top_layers': 4,
    'bottom_layers': 4, 'infill_density': 15, 'infill_pattern': 'grid', 'supports': False,
    'support_on_build_plate_only': False, 'brim_width': 0, 'skirt_loops': 0, 'wall_generator': 'arachne',
    'outer_wall_speed': 120, 'inner_wall_speed': 200, 'infill_speed': 200, 'travel_speed': 350, 'default_accel': 5000,
}


def log(*words):
    print(*words, file=sys.stderr, flush=True)


def number(value):
    return f'{float(value):.6f}'.rstrip('0').rstrip('.')


def no_core():
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def run(args, **options):
    if os.name == 'posix':
        options.setdefault('preexec_fn', no_core)
    options.setdefault('stdin', subprocess.DEVNULL)
    return subprocess.run([str(arg) for arg in args], **options)


def build(args, cwd=None, env=None):
    log('+', *args)
    run(args, cwd=cwd, env=env, stdout=sys.stderr, check=True)


def load_profile(path):
    profile = PROFILE | json.loads(Path(path).read_text(encoding='utf-8'))
    profile['infill_density'] = float(str(profile['infill_density']).rstrip('%'))
    return profile


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        while block := file.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def size(path):
    path = Path(path)
    if path.is_dir():
        return sum(item.stat().st_size for item in path.rglob('*') if item.is_file() and not item.is_symlink())
    return path.stat().st_size if path.is_file() else 0


def download(url, target, checksum=None):
    target.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(4):
        try:
            log('download', url)
            request = urllib.request.Request(url, headers={'User-Agent': 'curl/8'})
            with urllib.request.urlopen(request, timeout=60) as response, target.open('wb') as file:
                shutil.copyfileobj(response, file, 1 << 20)
            break
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    if checksum and sha256(target) != checksum:
        target.unlink()
        raise RuntimeError(f'checksum mismatch for {url}')
    return target


def untar(package, target):
    with tarfile.open(package) as archive:
        archive.extractall(target, filter='tar')


def extract_dmg(package, target):
    mount = target / 'mount'
    run(['hdiutil', 'attach', '-nobrowse', '-readonly', '-mountpoint', mount, package],
        stdin=None, input=b'y\n' * 100, env=os.environ | {'PAGER': 'cat'}, stdout=subprocess.DEVNULL)
    try:
        apps = [app for pattern in ('*.app', '*/*.app') for app in mount.glob(pattern) if not app.is_symlink()]
        if not apps:
            raise RuntimeError(f'no app found in {package.name}')
        for app in apps:
            run(['cp', '-R', app, target], check=True)
    finally:
        run(['hdiutil', 'detach', mount, '-force'], stdout=subprocess.DEVNULL)


def extract(package, target, members=()):
    name = package.name
    if name.endswith('.AppImage'):
        package.chmod(0o755)
        run([package, '--appimage-extract'], cwd=target, stdout=subprocess.DEVNULL, check=True)
    elif name.endswith('.dmg'):
        extract_dmg(package, target)
    elif members:
        run(['7z', 'x', '-y', package, *members], cwd=target, stdout=subprocess.DEVNULL, check=True)
    elif name.endswith('.tar.zip'):
        with zipfile.ZipFile(package) as archive:
            inner = Path(archive.extract(archive.namelist()[0], target))
        untar(inner, target)
        inner.unlink()
    elif name.endswith('.zip') and SYSTEM != 'Windows' and shutil.which('unzip'):
        run(['unzip', '-q', package, '-d', target], check=True)
    elif name.endswith('.zip'):
        with zipfile.ZipFile(package) as archive:
            archive.extractall(target)
    elif name.endswith(('.tar.gz', '.tgz')):
        untar(package, target)
    else:
        package.chmod(0o755)


def fetch(package, target):
    url, checksum, *members = package
    file = download(url, target / url.rsplit('/', 1)[1], checksum)
    extract(file, target, members)
    if members or not url.endswith('.exe'):
        file.unlink(missing_ok=True)


def github_source(repo, commit, target):
    package = download(f'https://codeload.github.com/{repo}/tar.gz/{commit}', target / 'source.tar.gz')
    untar(package, target)
    package.unlink()
    return next(target.glob(f'*-{commit}'))


def program(path):
    return path.is_file() and (SYSTEM == 'Windows' or os.access(path, os.X_OK))


def physical_cpus(count):
    cores, siblings = {}, []
    for cpu in sorted(os.sched_getaffinity(0)):
        try:
            key = Path(f'/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list').read_text()
        except OSError:
            key = cpu
        if key in cores:
            siblings.append(cpu)
        else:
            cores[key] = cpu
    return [*cores.values(), *siblings][:count]


def limit_threads(args, threads):
    env = {'OMP_NUM_THREADS': str(threads), 'TBB_NUM_THREADS': str(threads)}
    if SYSTEM != 'Linux':
        return args, env, threads >= (os.cpu_count() or 1)
    if threads >= len(os.sched_getaffinity(0)):
        return args, env, True
    if not shutil.which('taskset'):
        return args, env, False
    return ['taskset', '-c', ','.join(map(str, physical_cpus(threads))), *args], env, True


class Job:
    def __init__(self, slicer, args):
        self.slicer = slicer
        self.work_dir = args.work_dir
        self.model = Path(args.model).resolve()
        self.output = Path(args.output).resolve()
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self.threads = args.threads if args.threads > 0 else os.cpu_count() or 1
        self.profile = load_profile(args.profile)
        self.center = f"{number(self.profile['bed_x'] / 2)},{number(self.profile['bed_y'] / 2)}"
        self.binary, self.source = slicer.find(args.work_dir)

    def file(self, name):
        return self.output.with_name(f'{self.output.stem}.{self.slicer.name}.{name}')

    def write(self, name, values):
        path = self.file(name)
        if path.suffix == '.json':
            text = json.dumps(values, indent=2) + '\n'
        else:
            text = ''.join(f'{key} = {value}\n' for key, value in values.items())
        path.write_text(text, encoding='utf-8')
        return path


class Slicer:
    def __init__(self, file, command, binaries, packages=None, legacy=(), local=(), commands=(),
                 version=None, launch=None, build=None, companions=()):
        self.folder = Path(file).resolve().parent
        self.name = self.folder.name
        self.manifest = json.loads((self.folder / 'manifest.json').read_text(encoding='utf-8'))
        self.command = command
        self.patterns = binaries.get(PLATFORM, ())
        self.package = (packages or {}).get(PLATFORM)
        self.legacy = legacy
        self.local = local if SYSTEM == 'Linux' else ()
        self.commands = commands
        self.version_probe = version
        self.launch = launch or (lambda binary: ([binary], {}))
        self.build = build
        self.companions = companions

    def search(self, folder):
        folder = Path(folder)
        for pattern in self.patterns:
            for path in sorted(folder.glob(pattern)):
                if program(path):
                    return path.resolve()

    def find(self, work_dir):
        variable = f'SLICERBENCH_{self.name.upper()}_BIN'
        if value := os.environ.get(variable):
            path = Path(value).expanduser().resolve()
            return (path, variable) if program(path) else (None, f'{variable} is not an executable file: {value}')
        places = [('installed', work_dir / 'slicers' / self.name)]
        places += [('legacy work', ROOT / 'work' / name) for name in self.legacy]
        places += [('local build', path) for path in self.local]
        for source, folder in places:
            if path := self.search(folder):
                return path, source
        for name in self.commands:
            if path := shutil.which(name):
                return Path(path).resolve(), 'PATH'
        return None, 'not found, run install'

    def size(self, binary):
        return size(binary) + sum(size(binary.with_name(name)) for name in self.companions)

    def version(self, binary, source):
        if self.version_probe:
            args, pattern = self.version_probe
            prefix, env = self.launch(binary)
            try:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                    result = run([*prefix, *args], cwd=folder, env=os.environ | env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=30)
                if match := re.search(pattern, result.stdout.decode(errors='replace')):
                    return match[1]
            except (OSError, subprocess.TimeoutExpired) as error:
                log(error)
        if source in ('installed', 'legacy work'):
            return self.manifest['version']
        return 'local-' + sha256(binary)[:8]

    def describe(self, work_dir):
        binary, source = self.find(work_dir)
        if not binary:
            return {'binary': '', 'binary_size_bytes': 0, 'version': '', 'detail': source}
        return {'binary': str(binary), 'binary_size_bytes': self.size(binary),
                'version': self.version(binary, source), 'detail': source}

    def detect(self, args):
        result = self.describe(args.work_dir)
        return {'available': bool(result['binary'])} | result

    def install(self, args):
        target = args.work_dir / 'slicers' / self.name
        if not self.search(target):
            if not self.package and not (self.build and PLATFORM in self.manifest['platforms']):
                raise RuntimeError(f'no {self.manifest["display_name"]} build for {PLATFORM}')
            staging = target.with_name(f'.{self.name}.part')
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir(parents=True)
            try:
                if self.package:
                    fetch(self.package, staging)
                else:
                    self.build(staging)
                if not self.search(staging):
                    raise RuntimeError('the package does not contain the expected binary')
                shutil.rmtree(target, ignore_errors=True)
                staging.rename(target)
            finally:
                shutil.rmtree(staging, ignore_errors=True)
        binary = self.search(target)
        return {'ok': True, 'binary': str(binary), 'binary_size_bytes': self.size(binary),
                'version': self.version(binary, 'installed'), 'detail': 'installed'}

    def make_command(self, args):
        job = Job(self, args)
        if not job.binary:
            raise RuntimeError(job.source)
        prefix, env = self.launch(job.binary)
        result = self.command(job)
        words = [*prefix, *result['args']]
        supported = True
        if result.get('threads') != 'native':
            words, limits, supported = limit_threads(words, job.threads)
            env = env | limits
        return {
            'cmd': [str(word) for word in words],
            'env': {key: str(value) for key, value in (env | result.get('env', {})).items()},
            'cwd': str(result['cwd']) if 'cwd' in result else None,
            'output_path': str(result.get('output', job.output)),
            'binary_size_bytes': self.size(job.binary),
            'version': self.version(job.binary, job.source),
            'threads_supported': supported,
        }

    def main(self):
        parser = argparse.ArgumentParser(prog=self.name)
        commands = parser.add_subparsers(dest='action', required=True)
        for name in ('detect', 'install', 'command'):
            sub = commands.add_parser(name)
            sub.add_argument('--work-dir', type=lambda value: Path(value).resolve(), required=True)
            if name == 'command':
                sub.add_argument('--model', required=True)
                sub.add_argument('--output', required=True)
                sub.add_argument('--profile', required=True)
                sub.add_argument('--threads', type=int, default=0)
        args = parser.parse_args()
        if args.action == 'command':
            try:
                print(json.dumps(self.make_command(args)))
            except (OSError, RuntimeError) as error:
                sys.exit(f'{self.name}: {error}')
        elif args.action == 'detect':
            print(json.dumps(self.detect(args)))
        else:
            try:
                result = self.install(args)
            except (OSError, RuntimeError, subprocess.SubprocessError, tarfile.TarError, zipfile.BadZipFile) as error:
                result = {'ok': False, 'binary': '', 'binary_size_bytes': 0, 'version': '', 'detail': str(error)}
            print(json.dumps(result))


def read_json(name):
    return json.loads((CONFIGS / name).read_text(encoding='utf-8'))


def read_ini(name):
    lines = (CONFIGS / name).read_text(encoding='utf-8').splitlines()
    return dict([part.strip() for part in line.split('=', 1)] for line in lines if '=' in line)


def orca_settings(p, bambu=False):
    text = number
    width, layer, accel = text(p['line_width']), text(p['layer_height']), text(p['default_accel'])
    pattern = p['infill_pattern']
    if bambu and pattern == 'rectilinear':
        pattern = 'zig-zag'
    process = {
        'layer_height': layer,
        'initial_layer_print_height': text(p['first_layer_height']),
        **{key: width for key in (
            'line_width', 'outer_wall_line_width', 'inner_wall_line_width', 'sparse_infill_line_width',
            'internal_solid_infill_line_width', 'top_surface_line_width', 'support_line_width')},
        'wall_loops': text(p['walls']),
        'wall_generator': p['wall_generator'],
        'top_shell_layers': text(p['top_layers']),
        'bottom_shell_layers': text(p['bottom_layers']),
        'sparse_infill_density': text(p['infill_density']) + '%',
        'sparse_infill_pattern': pattern,
        'brim_type': 'outer_only' if p['brim_width'] else 'no_brim',
        'brim_width': text(p['brim_width']),
        'skirt_loops': text(p['skirt_loops']),
        'outer_wall_speed': text(p['outer_wall_speed']),
        'inner_wall_speed': text(p['inner_wall_speed']),
        'sparse_infill_speed': text(p['infill_speed']),
        'internal_solid_infill_speed': text(p['infill_speed']),
        'travel_speed': text(p['travel_speed']),
        'default_acceleration': accel,
        'inner_wall_acceleration': accel,
        'outer_wall_acceleration': text(min(3000, p['default_accel'])),
        'enable_support': '0',
    }
    if p['wall_generator'] == 'classic' and not bambu:
        process['gap_fill_target'] = 'everywhere'
    if p['supports']:
        process |= {
            'enable_support': '1', 'support_type': 'normal(auto)', 'support_style': 'default',
            'support_threshold_angle': str(SUPPORT_ANGLE),
            'support_on_build_plate_only': str(int(p['support_on_build_plate_only'])),
            'support_top_z_distance': layer, 'support_bottom_z_distance': layer,
        }
    x, y = text(p['bed_x']), text(p['bed_y'])
    machine = {
        'printable_area': ['0x0', f'{x}x0', f'{x}x{y}', f'0x{y}'],
        'printable_height': text(p['bed_z']),
        'nozzle_diameter': [text(p['nozzle_diameter'])],
    }
    return machine, process, {'filament_diameter': [text(p['filament_diameter'])]}


def orca_configs(p, bambu=False):
    names = ('machine.json', 'process-bambu.json' if bambu else 'process.json', 'filament.json')
    return [read_json(name) | patch for name, patch in zip(names, orca_settings(p, bambu))]


def read_stl(path):
    data = path.read_bytes()
    if len(data) >= 84 and len(data) == 84 + 50 * int.from_bytes(data[80:84], 'little'):
        return bytearray(data)
    points = array('f', map(float, re.findall(rb'[-+.\deE]+', b' '.join(re.findall(rb'vertex\s+([^\r\n]+)', data)))))
    if not points or len(points) % 9:
        raise RuntimeError(f'{path} is not a valid STL file')
    raw, count = points.tobytes(), len(points) // 9
    facets = b''.join(bytes(12) + raw[i:i + 36] + bytes(2) for i in range(0, len(raw), 36))
    return bytearray(bytes(80) + count.to_bytes(4, 'little') + facets)


def centered_stl(job):
    if job.model.suffix.lower() != '.stl':
        return job.model
    data = read_stl(job.model)
    for axis, middle in enumerate((job.profile['bed_x'] / 2, job.profile['bed_y'] / 2, None)):
        columns = []
        for vertex in range(3):
            start = 96 + 12 * vertex + 4 * axis
            column = bytearray((len(data) - 84) // 50 * 4)
            for byte in range(4):
                column[byte::4] = data[start + byte::50]
            columns.append((start, array('f', bytes(column))))
        low = min(min(values) for _, values in columns)
        high = max(max(values) for _, values in columns)
        shift = -low if middle is None else middle - (low + high) / 2
        for start, values in columns:
            moved = array('f', [value + shift for value in values]).tobytes()
            for byte in range(4):
                data[start + byte::50] = moved[byte::4]
    path = job.file('centered.stl')
    path.write_bytes(data)
    return path


def orca_plate(job, bambu=False):
    machine, process, filament = (
        job.write(name, values) for name, values in zip(('machine.json', 'process.json', 'filament.json'), orca_configs(job.profile, bambu)))
    folder = job.file('plate')
    folder.mkdir(exist_ok=True)
    output = folder / 'plate_1.gcode'
    output.unlink(missing_ok=True)
    return {'args': ['--load-settings', f'{machine};{process}', '--load-filaments', filament, '--slice', '0',
                     '--orient', '0', '--arrange', '0', '--outputdir', folder, centered_stl(job)], 'output': output, 'cwd': folder}


def prusa_settings(p):
    width, accel = number(p['line_width']), number(p['default_accel'])
    x, y = number(p['bed_x']), number(p['bed_y'])
    classic = p['wall_generator'] == 'classic'
    values = {
        'layer_height': number(p['layer_height']),
        'first_layer_height': number(p['first_layer_height']),
        'nozzle_diameter': number(p['nozzle_diameter']),
        'filament_diameter': number(p['filament_diameter']),
        **{f'{key}extrusion_width': width for key in (
            '', 'external_perimeter_', 'perimeter_', 'infill_', 'solid_infill_', 'top_infill_', 'support_material_')},
        'perimeter_generator': p['wall_generator'],
        'gap_fill_enabled': int(classic),
        'perimeters': number(p['walls']),
        'top_solid_layers': number(p['top_layers']),
        'bottom_solid_layers': number(p['bottom_layers']),
        'fill_density': number(p['infill_density']) + '%',
        'fill_pattern': p['infill_pattern'],
        'brim_type': 'outer_only' if p['brim_width'] else 'no_brim',
        'brim_width': number(p['brim_width']),
        'skirts': number(p['skirt_loops']),
        'external_perimeter_speed': number(p['outer_wall_speed']),
        'small_perimeter_speed': number(p['outer_wall_speed']),
        'perimeter_speed': number(p['inner_wall_speed']),
        'infill_speed': number(p['infill_speed']),
        'solid_infill_speed': number(p['infill_speed']),
        'travel_speed': number(p['travel_speed']),
        **{f'{key}acceleration': accel for key in ('default_', 'perimeter_', 'infill_', 'solid_infill_')},
        'external_perimeter_acceleration': number(min(3000, p['default_accel'])),
        'bed_shape': f'0x0,{x}x0,{x}x{y},0x{y}',
        'max_print_height': number(p['bed_z']),
        'support_material': 0,
    }
    if p['supports']:
        layer = number(p['layer_height'])
        values |= {
            'support_material': 1, 'support_material_auto': 1, 'support_material_style': 'grid',
            'support_material_threshold': SUPPORT_ANGLE,
            'support_material_buildplate_only': int(p['support_on_build_plate_only']),
            'support_material_contact_distance': layer, 'support_material_bottom_contact_distance': layer,
        }
    return values


CURA_PATTERNS = {'rectilinear': 'zigzag', 'line': 'lines', 'tri-hexagon': 'trihexagon', 'stars': 'trihexagon'}
CURA_SPACING = {'grid': 2, 'triangles': 3, 'trihexagon': 3, 'cubic': 3, 'cubicsubdiv': 3, 'gyroid': 0.96}


def cura_settings(p):
    layer, first, width = p['layer_height'], p['first_layer_height'], p['line_width']
    line = round(width - layer * BEAD, 4)
    walls = round(line * p['walls'], 4)
    offset = round(-layer * BEAD / 2, 4)
    pattern = CURA_PATTERNS.get(p['infill_pattern'], p['infill_pattern'])
    density, accel = p['infill_density'], p['default_accel']
    outer_accel = min(3000, accel)
    bed_x, bed_y = p['bed_x'], p['bed_y']
    values = {
        'machine_width': bed_x, 'machine_depth': bed_y, 'machine_height': p['bed_z'], 'z_seam_x': bed_x / 2,
        'machine_nozzle_size': p['nozzle_diameter'], 'material_diameter': p['filament_diameter'],
        'layer_height': layer, 'layer_height_0': first, 'infill_sparse_thickness': layer,
        **{key: line for key in ('line_width', 'wall_line_width', 'wall_line_width_0', 'wall_line_width_x',
                                 'skin_line_width', 'roofing_line_width', 'infill_line_width')},
        'wall_line_count': p['walls'], 'wall_thickness': walls,
        'top_layers': p['top_layers'], 'bottom_layers': p['bottom_layers'], 'initial_bottom_layers': p['bottom_layers'],
        'top_skin_expand_distance': walls, 'bottom_skin_expand_distance': walls,
        'xy_offset': offset, 'xy_offset_layer_0': offset,
        'bridge_skin_material_flow': round(100 * 3.14159265 * 0.2 ** 2 / line / layer, 2),
        'bridge_skin_density': round(100 * line / width, 2),
        'infill_sparse_density': density, 'infill_pattern': pattern,
        'infill_line_distance': round(100 * width / density * CURA_SPACING.get(pattern, 1), 4) if density else 0,
        'speed_wall_0': p['outer_wall_speed'], 'speed_wall_0_roofing': p['outer_wall_speed'],
        'speed_wall_x': p['inner_wall_speed'], 'speed_wall_x_roofing': p['inner_wall_speed'],
        'speed_infill': p['infill_speed'], 'speed_topbottom': p['infill_speed'],
        'speed_travel': p['travel_speed'], 'speed_travel_layer_0': p['travel_speed'],
        'acceleration_wall_0': outer_accel, 'acceleration_wall_0_roofing': outer_accel,
        **{key: accel for key in ('acceleration_wall_x', 'acceleration_wall_x_roofing', 'acceleration_infill',
                                  'acceleration_topbottom', 'acceleration_roofing')},
        'adhesion_type': 'brim' if p['brim_width'] else 'skirt' if p['skirt_loops'] else 'none',
        'brim_width': p['brim_width'], 'brim_line_count': round(p['brim_width'] / width), 'skirt_line_count': p['skirt_loops'],
        'support_enable': bool(p['supports']),
    }
    if p['supports']:
        gap = round(width / 0.15, 4)
        values |= {
            'support_structure': 'normal', 'support_angle': 90 - SUPPORT_ANGLE,
            'support_type': 'buildplate' if p['support_on_build_plate_only'] else 'everywhere',
            'support_pattern': 'zigzag', 'support_infill_rate': 15,
            'support_line_distance': gap, 'support_initial_layer_line_distance': gap,
            'support_infill_sparse_thickness': layer, 'support_xy_distance': 0.35, 'support_xy_distance_overhang': 0.35,
            'support_z_distance': layer, 'support_top_distance': layer, 'support_bottom_distance': layer,
            'support_interface_enable': False, 'support_roof_enable': False, 'support_bottom_enable': False,
            'support_brim_enable': False, 'support_use_towers': False,
            'support_z_seam_away_from_model': False, 'support_z_seam_min_distance': 0, 'support_offset': 0,
            **{key: line for key in ('support_line_width', 'support_interface_line_width', 'support_roof_line_width')},
            **{key: 0 for key in ('support_extruder_nr', 'support_infill_extruder_nr', 'support_extruder_nr_layer_0',
                                  'support_interface_extruder_nr', 'support_roof_extruder_nr', 'support_bottom_extruder_nr')},
            'speed_support': p['infill_speed'], 'speed_support_infill': p['infill_speed'],
            'acceleration_support': accel, 'acceleration_support_infill': accel,
        }
    return values


def flags(values, flag):
    return [word for key, value in values.items()
            for word in (flag, f'{key}={str(value).lower() if isinstance(value, bool) else value}')]


def install_wasm(file, collect):
    folder = Path(file).resolve().parent
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    parser = argparse.ArgumentParser()
    parser.add_argument('--work-dir', type=lambda value: Path(value).resolve(), required=True)
    target = parser.parse_args().work_dir / 'slicers' / folder.name
    staging = target.with_name(f'.{folder.name}.part')
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    result = {'ok': False, 'path': '', 'bundle_bytes': 0, 'version': '', 'detail': ''}
    try:
        detail = collect(staging) or 'installed'
        shutil.rmtree(target, ignore_errors=True)
        staging.rename(target)
        result.update(ok=True, path=str(target), bundle_bytes=size(target), version=manifest['version'], detail=detail)
    except (OSError, RuntimeError, tarfile.TarError) as error:
        result['detail'] = str(error)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    print(json.dumps(result))


def collect_files(target, files, cache):
    for name, (url, checksum, cached) in files.items():
        path, local = target / name, Path(cache) / cached
        path.parent.mkdir(parents=True, exist_ok=True)
        if local.is_file() and sha256(local) == checksum:
            shutil.copyfile(local, path)
        else:
            download(url, path, checksum)
