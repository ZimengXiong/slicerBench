import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c


def command(job):
    p = job.profile
    config = job.write('config.ini', {'layer_height': p['layer_height'], 'walls': p['walls'], 'infill': p['infill_density']})
    return {'args': ['--config', config, '--threads', job.threads, '-o', job.output, job.model], 'threads': 'native'}


c.Slicer(
    __file__,
    command=command,
    version=(['--version'], r'(\d+(?:\.\d+)+)'),
    binaries={
        'linux-x64': ['myslicer'],
        'macos-arm64': ['*.app/Contents/MacOS/MySlicer'],
        'windows-x64': ['myslicer.exe'],
    },
    packages={
        'linux-x64': ('https://github.com/owner/myslicer/releases/download/v1.0.0/myslicer-linux.tar.gz', None),
        'macos-arm64': ('https://github.com/owner/myslicer/releases/download/v1.0.0/myslicer-macos.dmg', None),
        'windows-x64': ('https://github.com/owner/myslicer/releases/download/v1.0.0/myslicer-windows.zip', None),
    },
    commands=['myslicer'],
).main()
