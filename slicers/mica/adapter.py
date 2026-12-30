import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

COMMIT = 'ff33da43fafb00d0e13954a21538f5360d1bbecc'


def home(folder):
    return {'HOME': str(folder), 'XDG_CONFIG_HOME': str(folder), 'XDG_CACHE_HOME': str(folder)}


def launch(binary):
    folder = binary.parent / 'home'
    return [binary], home(folder) if folder.is_dir() else {}


def build(target):
    if not shutil.which('cargo'):
        raise RuntimeError('install Rust (cargo) to build Mica')
    source = c.github_source('steenfeldt/mica-slicer', COMMIT, target)
    c.build(['cargo', 'build', '--release', '--locked', '-p', 'mica-cli'], cwd=source)
    shutil.move(source / 'target/release/mica', target)
    shutil.rmtree(source)
    (target / 'home').mkdir()
    c.build([target / 'mica', 'profiles', 'fetch'], env=os.environ | home(target / 'home'))


def command(job):
    values = c.read_ini('prusa.ini') | c.prusa_settings(job.profile) | c.read_ini('mica.ini')
    job.write('config.ini', values)
    return {'args': ['slice', job.model, '-o', job.output, '--center', job.center, *c.flags(values, '--set')],
            'env': {'RAYON_NUM_THREADS': job.threads}, 'threads': 'native'}


c.Slicer(
    __file__,
    command=command,
    launch=launch,
    build=build,
    version=(['--version'], r'mica (\S+)'),
    binaries={'linux-x64': ['mica'], 'macos-arm64': ['mica']},
    legacy=['mica-built'],
    local=['/mnt/4TB/scratch/slicer-bench-apples/work/mica-built'],
    commands=['mica'],
).main()
