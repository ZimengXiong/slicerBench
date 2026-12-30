import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

RELEASE = 'https://github.com/prusa3d/PrusaSlicer/releases/download/version_2.9.8/'
APP = 'com.prusa3d.PrusaSlicer'
REVISION = '1e56c9157b538e72cbe2ba68ef8207deb7a37faef3c27a1d7bb760d4ff592bfa'
LOADER = 'ld-linux-x86-64.so.2'


def launch(binary):
    libraries = binary.parent / 'lib'
    if (libraries / LOADER).exists():
        return [libraries / LOADER, '--library-path', libraries, binary], {}
    return [binary], {}


def build(target):
    if not shutil.which('flatpak') and os.environ.get('CI') and shutil.which('apt-get'):
        c.build(['sudo', '-n', 'apt-get', 'update', '-q'])
        c.build(['sudo', '-n', 'apt-get', 'install', '-qy', '--no-install-recommends', 'flatpak'])
    if not shutil.which('flatpak'):
        raise RuntimeError('PrusaSlicer for Linux is published on Flathub, install flatpak first')
    flat = target / 'flat'
    env = os.environ | {'FLATPAK_USER_DIR': str(flat)}

    def info(option, name):
        return c.run(['flatpak', 'info', '--user', option, name], env=env, stdout=subprocess.PIPE, check=True).stdout.decode().strip()

    quiet = ['--user', '-y', '--noninteractive', '--no-related']
    c.build(['flatpak', 'remote-add', '--user', '--if-not-exists', 'flathub', 'https://flathub.org/repo/flathub.flatpakrepo'], env=env)
    c.build(['flatpak', 'install', *quiet, 'flathub', APP], env=env)
    if info('--show-commit', APP) != REVISION:
        c.build(['flatpak', 'update', *quiet, f'--commit={REVISION}', APP], env=env)
    files = Path(info('--show-location', APP)).resolve() / 'files'
    runtime = Path(info('--show-location', info('--show-runtime', APP))).resolve() / 'files/lib'
    system = runtime / 'x86_64-linux-gnu'
    libraries = target / 'lib'
    libraries.mkdir()
    shutil.copy2(files / 'bin/prusa-slicer', target)
    listing = c.run([system / LOADER, '--library-path', f'{files / "lib"}:{system}:{runtime}', '--list', target / 'prusa-slicer'],
                    stdout=subprocess.PIPE, check=True).stdout.decode()
    for line in listing.splitlines():
        words = line.split()
        if len(words) > 2 and words[1] == '=>':
            shutil.copy2(words[2], libraries)
    shutil.copy2(system / LOADER, libraries)
    shutil.rmtree(flat)


def command(job):
    config = job.write('config.ini', c.read_ini('prusa.ini') | c.prusa_settings(job.profile))
    return {'args': ['--export-gcode', '--load', config, '--center', job.center, '--dont-arrange',
                     '--threads', job.threads, '--output', job.output, job.model], 'threads': 'native'}


c.Slicer(
    __file__,
    command=command,
    launch=launch,
    build=build,
    version=(['--help'], r'PrusaSlicer-(\d+(?:\.\d+)+)'),
    binaries={
        'linux-x64': ['prusa-slicer'],
        'macos-arm64': ['*.app/Contents/MacOS/PrusaSlicer'],
        'windows-x64': ['prusa-slicer-console.exe', '*/prusa-slicer-console.exe'],
    },
    companions=['PrusaSlicer.dll'],
    packages={
        'macos-arm64': (RELEASE + 'PrusaSlicer-2.9.8.dmg', '5197755e24f3f11d354b8920b95dbaed20049ad4cea70656d2a7f7e98171a2c3'),
        'windows-x64': (RELEASE + 'PrusaSlicer-2.9.8.zip', '225b91c988d06b0d6a41baf3bbe213dd6c0b6d4d3513f2f693d564207d080246'),
    },
    legacy=['prusa-built', 'prusa'],
    local=['/mnt/4TB/scratch/realworld-slicer-bench/work/prusa-built'],
    commands=['prusa-slicer', 'PrusaSlicer'],
).main()
