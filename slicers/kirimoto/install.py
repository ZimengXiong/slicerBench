import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

SITE = 'https://grid.space/'
FILES = {
    'lib/pack/kiri-eng.js': '98fbe23d9a39a668e0c667aefb9c2224df6da0c10ce2c8b32c546a971f03fd5a',
    'lib/pack/kiri-work.js': 'f4244ef5a77aca962bc27c1100352f7bb6819062f83d6124fc19443ed761a78a',
    'lib/pack/kiri-pool.js': 'c8ae18f7ba53b1faa3d5566c8d48cf0058799b8e09a13cd94b08a6ff23fe8e93',
    'wasm/kiri-geo.wasm': '63c092e18e7e1b98a2fef7e81a1f098994711b7826df160c1046926bcdd39f2a',
    'wasm/manifold.wasm': '8f8cb69137af5dd87950b60aa88d7613cde48e4af45b43b8464473191cc9dbe6',
}
CACHE = '/mnt/4TB/scratch/wasm-bench-bear3/slicers/kiri-release'


def collect(target):
    c.collect_files(target, {name: (SITE + name, checksum, name) for name, checksum in FILES.items()}, CACHE)
    (target / 'package.json').write_text('{"type": "module"}\n')


c.install_wasm(__file__, collect)
