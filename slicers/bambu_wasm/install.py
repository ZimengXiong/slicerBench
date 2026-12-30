import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _common as c

RELEASE = 'https://github.com/perierhq/slicer-engine-wasm/releases/download/v0.2.0/'
FILES = {
    'bambu-engine-core.mjs': 'fd2083e4f2399aa0b6db7ddaf85d718c4145000b817c73bcca80f13c891da440',
    'engine-mt.mjs': '9984dc5d48a6674c037a82a67f4e1001f78e583071d7bcc93369cfe873857aa1',
    'engine-mt.wasm': '977f92aeb18b94d75fc30f0680651e6e83b4f5362c9dc081cabfe1c6fbdcaaf2',
}
CACHE = '/mnt/4TB/scratch/wasm-bench-bear3/slicers/gantry'


def collect(target):
    c.collect_files(target, {name: (RELEASE + name, checksum, name) for name, checksum in FILES.items()}, CACHE)


c.install_wasm(__file__, collect)
