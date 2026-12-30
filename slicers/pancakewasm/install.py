import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

SITE = 'https://asm.pancake.cooking/'
FILES = ['panasm.wasm', 'single.wasm', 'portable.wasm', 'portable-mt.wasm', 'runtime/pool.mjs', 'runtime/worker.mjs', 'runtime/preview.mjs']
VERSION_24 = '5d2854fd30e3dbe95c3a81403be6578e49b578ce0a1ec368a1248acbf2fc8f51'


def collect(target):
    for name in FILES:
        c.download(SITE + name, target / name)
    if c.sha256(target / 'panasm.wasm') != VERSION_24:
        raise RuntimeError(f'{SITE} no longer serves PancakeWASM 2.4')


c.install_wasm(__file__, collect)
