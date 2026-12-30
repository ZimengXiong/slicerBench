import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

NPM = 'https://registry.npmjs.org/cura-wasm/-/cura-wasm-1.5.2.tgz'
ENGINE = '8791062e9fee4b4b301e0f93b1b957f4e46ceb8c0b53e14dc9f5c8f565136f0f'
CACHE = Path('/mnt/4TB/scratch/wasm-bench-bear3/slicers')


def collect(target):
    try:
        package = c.download(NPM, target / 'package.tgz')
    except OSError as error:
        if not (CACHE / 'cura.cjs').is_file():
            raise
        shutil.copyfile(CACHE / 'cura.cjs', target / 'cura.cjs')
        shutil.copyfile(CACHE / 'cura-defs.json', target / 'cura-defs.json')
        return f'copied from local cache, npm failed: {error}'
    c.untar(package, target)
    source = target / 'package/src'
    if c.sha256(source / 'CuraEngine.js') != ENGINE:
        raise RuntimeError('unexpected cura-wasm engine')
    code = (source / 'CuraEngine.js').read_text(encoding='utf-8')
    (target / 'cura.cjs').write_text(code.replace('export default CuraEngine;', 'module.exports=CuraEngine;'), encoding='utf-8')
    names = ('fdmprinter', 'fdmextruder')
    definitions = {name: json.loads((source / f'definitions/{name}.def.json').read_text(encoding='utf-8')) for name in names}
    (target / 'cura-defs.json').write_text(json.dumps(definitions), encoding='utf-8')
    shutil.rmtree(target / 'package')
    package.unlink()


c.install_wasm(__file__, collect)
