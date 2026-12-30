import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

RELEASE = 'https://github.com/supermerill/SuperSlicer/releases/download/2.5.59.13/'


def launch(binary):
    return [binary], {'LD_LIBRARY_PATH': str(binary.parent)} if c.SYSTEM == 'Linux' else {}


def command(job):
    values = c.read_ini('super.ini') | c.prusa_settings(job.profile)
    values.pop('brim_type')
    values.pop('support_material_bottom_contact_distance', None)
    config = job.write('config.ini', values)
    return {'args': ['--export-gcode', '--load', config, '--center', job.center, '--dont-arrange',
                     '--output', job.output, job.model]}


c.Slicer(
    __file__,
    command=command,
    launch=launch,
    version=(['--help'], r'SuperSlicer[_-](\d+(?:\.\d+)+)'),
    binaries={
        'linux-x64': ['bin/superslicer', '*/bin/superslicer'],
        'macos-arm64': ['*.app/Contents/MacOS/SuperSlicer'],
        'windows-x64': ['superslicer_console.exe', '*/superslicer_console.exe'],
    },
    companions=['SuperSlicer.dll'],
    packages={
        'linux-x64': (RELEASE + 'SuperSlicer_2.5.59.13_linux64_240701.tar.zip', None),
        'macos-arm64': (RELEASE + 'SuperSlicer_2.5.59.13_macos_arm_240701.dmg', None),
        'windows-x64': (RELEASE + 'SuperSlicer_2.5.59.13_win64_240701.zip', None),
    },
    legacy=['super'],
    local=['/mnt/4TB/scratch/realworld-slicer-bench/work/super'],
    commands=['superslicer', 'SuperSlicer'],
).main()
