import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

RELEASE = 'https://github.com/Ultimaker/Cura/releases/download/5.14.1/'
LOADER = Path('/lib64/ld-linux-x86-64.so.2')


def launch(binary):
    if c.SYSTEM == 'Linux' and binary.parent.name == 'squashfs-root':
        return [LOADER, binary], {'LD_LIBRARY_PATH': str(binary.parent)}
    return [binary], {}


def definitions(binary):
    places = [Path(value) for value in os.environ.get('CURA_ENGINE_SEARCH_PATH', '').split(os.pathsep) if value]
    places += [parent / folder for parent in list(binary.parents)[:3] for folder in (
        'share/cura/resources/definitions', 'Resources/share/cura/resources/definitions', 'resources/definitions')]
    for place in places:
        if (place / 'fdmprinter.def.json').is_file():
            return place
    bundle = next((parent for parent in binary.parents if parent.suffix == '.app'), None)
    if bundle and (found := next(bundle.rglob('fdmprinter.def.json'), None)):
        return found.parent
    raise RuntimeError('fdmprinter.def.json not found, set CURA_ENGINE_SEARCH_PATH')


def command(job):
    if job.model.suffix.lower() != '.stl':
        raise RuntimeError('CuraEngine reads STL files only')
    folder = definitions(job.binary)
    values = c.read_json('cura.json') | c.cura_settings(job.profile)
    job.write('settings.json', values)
    settings = c.flags(values, '-s')
    return {'args': ['slice', f'-m{job.threads}', '-j', folder / 'fdmprinter.def.json', *settings, '-e0', *settings,
                     '-o', job.output, '-l', job.model],
            'env': {'CURA_ENGINE_SEARCH_PATH': folder, 'OMP_NUM_THREADS': job.threads}, 'threads': 'native'}


c.Slicer(
    __file__,
    command=command,
    launch=launch,
    version=(['help'], r'version (\d+(?:\.\d+)+)'),
    binaries={
        'linux-x64': ['squashfs-root/CuraEngine'],
        'macos-arm64': ['*.app/Contents/Frameworks/CuraEngine', '*.app/Contents/MacOS/CuraEngine'],
        'windows-x64': ['CuraEngine.exe'],
    },
    packages={
        'linux-x64': (RELEASE + 'UltiMaker-Cura-5.14.1-linux-X64.AppImage', 'fd0979f43ae902caad727b39bd774d478138cb9aed95a8f2f011766d1daf94d8'),
        'macos-arm64': (RELEASE + 'UltiMaker-Cura-5.14.1-macos-ARM64.dmg', '9c0e722f2ee3d77ceca984b39f341cc62c7284ea3ffd8836776ffdd6f034f3c5'),
        'windows-x64': (RELEASE + 'UltiMaker-Cura-5.14.1-win64-X64.exe', 'a81e9f821e798597922d451acff0e01ce8759141751893a3da2cfd6f135b9c66',
                        'CuraEngine.exe', '*.dll', 'share/cura/resources/definitions'),
    },
    legacy=['cura'],
    local=['/mnt/4TB/scratch/realworld-slicer-bench/work/cura'],
    commands=['CuraEngine', 'curaengine'],
).main()
