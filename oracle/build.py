#!/usr/bin/env python3
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "src"
OUTPUT = HERE / "bin"
SUFFIX = ".exe" if os.name == "nt" else ""
NAMES = ("oracle_geom", "oracle_vm")


def binaries():
    return {name: OUTPUT / (name + SUFFIX) for name in NAMES}


def stale(path):
    if not path.is_file():
        return True
    built = path.stat().st_mtime
    return any(p.stat().st_mtime > built for p in SOURCE.iterdir() if p.suffix in (".cpp", ".hpp"))


def compilers():
    wanted = [os.environ.get("CXX"), "g++", "clang++", "c++", "cl"]
    found = []
    for name in wanted:
        words = name.split() if name else []
        path = shutil.which(words[0]) if words else None
        if path and [path, *words[1:]] not in found:
            found.append([path, *words[1:]])
    return found


def command(compiler, source, output, folder):
    if Path(compiler[0]).stem.lower() in ("cl", "clang-cl"):
        return [*compiler, "/nologo", "/std:c++20", "/O2", "/EHsc", "/DNOMINMAX", "/D_CRT_SECURE_NO_WARNINGS", f"/Fo{folder}{os.sep}", f"/Fe{output}", str(source)]
    extra = ["-static"] if os.name == "nt" else []
    return [*compiler, "-std=c++20", "-O3", "-pthread", *extra, "-o", str(output), str(source)]


def compile_one(name, target):
    errors = []
    found = compilers()
    if not found:
        raise RuntimeError("no C++20 compiler found, install g++, clang++ or cl or set CXX")
    for compiler in found:
        with tempfile.TemporaryDirectory(dir=OUTPUT, prefix="build-") as folder:
            fresh = Path(folder) / target.name
            run = subprocess.run(command(compiler, SOURCE / f"{name}.cpp", fresh, folder), capture_output=True, text=True, errors="replace")
            if run.returncode == 0 and fresh.is_file():
                os.replace(fresh, target)
                return
            errors.append(f"{' '.join(compiler)}:\n{(run.stdout + run.stderr)[-3000:]}")
    raise RuntimeError(f"could not build {name}\n" + "\n".join(errors))


def build(force=False):
    OUTPUT.mkdir(exist_ok=True)
    targets = binaries()
    todo = [(name, path) for name, path in targets.items() if force or stale(path)]
    with ThreadPoolExecutor(len(NAMES)) as pool:
        for job in [pool.submit(compile_one, *item) for item in todo]:
            job.result()
    return targets


if __name__ == "__main__":
    try:
        for path in build("--force" in sys.argv[1:]).values():
            print(path)
    except (RuntimeError, OSError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
