import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

RELEASE = 'https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v2.5.4/'


def launch(binary):
    script = binary.parents[1] / 'AppRun'
    return [script if binary.parent.name == 'bin' and script.exists() else binary], {}


c.Slicer(
    __file__,
    command=c.orca_plate,
    launch=launch,
    version=(['--help'], r'OrcaSlicer-([\w.\-]+)'),
    binaries={
        'linux-x64': ['squashfs-root/bin/orca-slicer'],
        'macos-arm64': ['*.app/Contents/MacOS/OrcaSlicer'],
        'windows-x64': ['orca-slicer.exe', '*/orca-slicer.exe'],
    },
    companions=['OrcaSlicer.dll'],
    packages={
        'linux-x64': (RELEASE + 'OrcaSlicer_Linux_AppImage_Ubuntu2404_V2.5.4.AppImage', 'aea86c5739040cec064a9e39b60ed3ac2eaa9e8955d2f5a72a2dc021cb91f594'),
        'macos-arm64': (RELEASE + 'OrcaSlicer_Mac_universal_V2.5.4.dmg', 'f66f3cc9879bdbc829a813a7e7890c62b163a28606b17742aa93426630cc7c64'),
        'windows-x64': (RELEASE + 'OrcaSlicer_Windows_V2.5.4_x64_portable.zip', '8378dc73f1915dd7bb7dae8fcb6c660e6e8aa875e47cdc4ba5340d344bebcf2d'),
    },
    legacy=['orca'],
    local=['/mnt/4TB/scratch/realworld-slicer-bench/work/orca'],
    commands=['orca-slicer', 'OrcaSlicer'],
).main()
