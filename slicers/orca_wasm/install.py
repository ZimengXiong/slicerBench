import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

RELEASE = 'https://github.com/Hiosdra/OrcaWasm/releases/download/wasm-v2.4.2-patch29-multithreaded/'
FILES = {
    'slicer-mt.js': '2ec6dced8758befae27f0e7adc7cb18273b14fb5db49f90c61876656ba2500fc',
    'slicer-mt.wasm': '34614074e543bf51ca923606279673efaf8b628f80b513b96cb51c923ed574b0',
}
CACHE = '/mnt/4TB/scratch/wasm-bench-bear3/slicers/hiosdra'


def collect(target):
    c.collect_files(target, {name: (RELEASE + name, checksum, name) for name, checksum in FILES.items()}, CACHE)
    (target / 'package.json').write_text('{"type": "commonjs"}\n')


c.install_wasm(__file__, collect)
