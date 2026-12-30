import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

RELEASE = 'https://github.com/bambulab/BambuStudio/releases/download/v02.09.02.65/'


def launch(binary):
    script = binary.parents[1] / 'AppRun'
    return [script if binary.parent.name == 'bin' and script.exists() else binary], {}


def command(job):
    return c.orca_plate(job, bambu=True)


c.Slicer(
    __file__,
    command=command,
    launch=launch,
    version=(['--help'], r'BambuStudio-([\w.\-]+)'),
    binaries={
        'linux-x64': ['squashfs-root/bin/bambu-studio'],
        'macos-arm64': ['*.app/Contents/MacOS/BambuStudio'],
        'windows-x64': ['bambu-studio.exe', '*/bambu-studio.exe'],
    },
    companions=['BambuStudio.dll'],
    packages={
        'linux-x64': (RELEASE + 'BambuStudio_ubuntu24.04-v02.09.02.65-20261208142859.AppImage', '7a94fed5e851157dd6ec18877a7657dd6d6407284c592736d3144555ed5bc04c'),
        'macos-arm64': (RELEASE + 'Bambu_Studio_v02.09.02.65-20261207204539.dmg', '9e7b79a3f78fa1513fc9521db5f8d38b8d96140660b318cdfe978df53e02f1c8'),
        'windows-x64': (RELEASE + 'Bambu_Studio_v02.09.02.65-20261207204539.zip', 'bd011efb3be7dcd3038e78b24469db97e57c21fe08599ad658668261b3f0cd9b'),
    },
    legacy=['bambu'],
    local=['/mnt/4TB/scratch/realworld-slicer-bench/work/bambu'],
    commands=['bambu-studio', 'BambuStudio'],
).main()
