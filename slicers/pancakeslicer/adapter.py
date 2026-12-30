import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

RELEASE = 'https://github.com/ZimengXiong/PancakeSlicer/releases/download/v0.6.2-dev/PancakeSlicer-0.6.2-dev-'
SKIP = {'type', 'name', 'from', 'instantiation', 'compatible_printers', 'printer_settings_id',
        'print_settings_id', 'filament_settings_id'}


def command(job):
    values = {}
    for config in c.orca_configs(job.profile):
        values |= {key: ','.join(value) if isinstance(value, list) else value for key, value in config.items() if key not in SKIP}
    job.write('settings.json', values)
    catalog = job.binary.parent / 'catalog'
    return {'args': ['--center', job.center, '--profiles', job.binary.parent / 'resources/profiles',
                     *(['--catalog', catalog] if catalog.is_dir() else []),
                     '--printer', 'Voron 2.4 350 0.4 nozzle', '--process', '0.20mm Standard', '--filament', 'Generic PLA',
                     '--force-planar', *c.flags(values, '--set'), '-o', job.output, job.model]}


c.Slicer(
    __file__,
    command=command,
    binaries={
        'linux-x64': ['nonplanar_slice_tool', '**/nonplanar_slice_tool'],
        'macos-arm64': ['**/nonplanar_slice_tool'],
        'windows-x64': ['**/nonplanar_slice_tool.exe'],
    },
    packages={
        'linux-x64': (RELEASE + 'linux-x64.tar.gz', '67c6410a7d1b56c159618ce0f636e4a5723d362a3311b924eac56e336d458280'),
        'macos-arm64': (RELEASE + 'mac-arm64.zip', '35980a8288c9a80884aebd95851007871d64862aa0bc844232d66effdee0922d'),
        'windows-x64': (RELEASE + 'win-x64.zip', 'c33036d8eb6adcc0ad0243adcf285afe07228a8e5f1c410628ac21e58693b7e2'),
    },
    legacy=['dev'],
    local=['/mnt/4TB/scratch/panasm-oracle/engine'],
    commands=['nonplanar_slice_tool'],
).main()
