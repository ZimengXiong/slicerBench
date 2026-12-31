import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

RELEASE = 'https://github.com/OrcaSlicer/OrcaSlicer/releases/download/nightly-builds/'


def launch(binary):
    script = binary.parents[1] / 'AppRun'
    return [script if binary.parent.name == 'bin' and script.exists() else binary], {}


c.Slicer(
    __file__,
    command=c.orca_plate,
    launch=launch,
    version=(['--help'], r'OrcaSlicer[- ]([\w.\-]+)'),
    binaries={
        'linux-x64': ['squashfs-root/bin/orca-slicer'],
    },
    packages={
        'linux-x64': (RELEASE + 'OrcaSlicer_Linux_AppImage_Ubuntu2404_nightly.AppImage', None),
    },
    local=['/mnt/4TB/scratch/slicerbench-local/orca-pr18768/nightly'],
).main()
