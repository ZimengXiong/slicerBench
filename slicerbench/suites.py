from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import struct
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass
from itertools import repeat, starmap
from pathlib import Path

from .schema import CENTER

MODELS_JSON = Path(__file__).resolve().parents[1] / "bench" / "models.json"
TURNS = {"z+": lambda x, y, z: (x, y, z), "x-": lambda x, y, z: (z, y, [-value for value in x])}
RECORD = struct.Struct("<12fH")
PLACEMENT = 1
DELAYS = (2, 5, 10, 20, 30, None)


def boxes(solids):
    xs, ys, zs = (sorted({box[axis + side] for box in solids for side in (0, 3)}) for axis in range(3))
    filled = {
        (i, j, k)
        for i in range(len(xs) - 1) for j in range(len(ys) - 1) for k in range(len(zs) - 1)
        if any(b[0] <= xs[i] < b[3] and b[1] <= ys[j] < b[4] and b[2] <= zs[k] < b[5] for b in solids)
    }
    faces = []
    for cell in sorted(filled):
        for axis in range(3):
            for side in (0, 1):
                near = list(cell)
                near[axis] += 1 if side else -1
                if tuple(near) in filled:
                    continue
                u, v = (axis + 1) % 3, (axis + 2) % 3
                corners = []
                for du, dv in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    index = list(cell)
                    index[axis] += side
                    index[u] += du
                    index[v] += dv
                    corners.append((xs[index[0]], ys[index[1]], zs[index[2]]))
                if not side:
                    corners.reverse()
                a, b, c, d = corners
                faces += [(a, b, c), (a, c, d)]
    return faces


def cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def area(loop):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(loop, loop[1:] + loop[:1])) / 2


def crosses(a, b, c, d):
    return cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0


def merge_holes(outline, holes):
    loop = list(outline)
    waiting = sorted(holes, key=lambda hole: -max(p[0] for p in hole))
    while waiting:
        hole = waiting.pop(0)
        start = max(range(len(hole)), key=lambda i: hole[i])
        tip = hole[start]
        rings = [loop, hole, *waiting]
        for index in sorted(range(len(loop)), key=lambda i: math.dist(loop[i], tip)):
            if not any(crosses(tip, loop[index], p, q) for ring in rings for p, q in zip(ring, ring[1:] + ring[:1])):
                break
        else:
            raise ValueError("no bridge to hole")
        loop = loop[:index + 1] + hole[start:] + hole[:start + 1] + loop[index:]
    return loop


def ears(loop):
    left = list(range(len(loop)))
    triangles = []
    while len(left) > 3:
        for spot in range(len(left)):
            i, j, k = left[spot - 1], left[spot], left[(spot + 1) % len(left)]
            a, b, c = loop[i], loop[j], loop[k]
            if cross(a, b, c) <= 1e-9:
                continue
            inside = any(
                loop[m] not in (a, b, c) and cross(a, b, loop[m]) >= 0 and cross(b, c, loop[m]) >= 0 and cross(c, a, loop[m]) >= 0
                for m in left
            )
            if not inside:
                triangles.append((a, b, c))
                left.pop(spot)
                break
        else:
            raise ValueError("outline cannot be triangulated")
    triangles.append(tuple(loop[i] for i in left))
    return triangles


def prism(outline, depth, place, holes=()):
    outline = outline if area(outline) > 0 else outline[::-1]
    holes = [hole if area(hole) < 0 else hole[::-1] for hole in holes]
    faces = []
    for a, b, c in ears(merge_holes(outline, holes)):
        faces += [(place(*a, depth), place(*b, depth), place(*c, depth)), (place(*c, 0.0), place(*b, 0.0), place(*a, 0.0))]
    for loop in (outline, *holes):
        for a, b in zip(loop, loop[1:] + loop[:1]):
            faces += [(place(*a, 0.0), place(*b, 0.0), place(*b, depth)), (place(*a, 0.0), place(*b, depth), place(*a, depth))]
    return faces


def circle(x, y, diameter, sides, turn=0.0):
    return [(round(x + diameter / 2 * math.cos(turn + 2 * math.pi * i / sides), 4),
             round(y + diameter / 2 * math.sin(turn + 2 * math.pi * i / sides), 4)) for i in range(sides)]


def cube_20():
    return boxes([(0, 0, 0, 20, 20, 20)])


def thin_wall_comb():
    walls = [(6, 4, 2, 6.5, 26, 14), (13, 4, 2, 13.9, 26, 14), (20, 4, 2, 21.5, 26, 14)]
    pillars = [(31, y, 2, 33, y + 2, 8) for y in (5, 14, 23)]
    return boxes([(0, 0, 0, 40, 30, 2), *walls, *pillars])


def bridge_span():
    return boxes([(0, 0, 0, 10, 12, 16), (34, 0, 0, 44, 12, 16), (0, 0, 16, 44, 12, 18)])


def overhang_tower():
    reach = round(6 * math.sqrt(3), 4)
    side = [
        (-4, 0), (20, 0), (20, 3), (12, 3), (12, 18), (18, 18), (18, 22), (26, 22), (26, 25), (12, 25), (12, 36),
        (0, 36), (0, 23), (-reach, 23), (-reach, 20), (0, 14), (0, 3), (-4, 3),
    ]
    return prism(side, 16.0, lambda u, v, w: (u, -w, v))


def hollow_ring_holes():
    holes = [
        circle(7, 7, 8, 48), circle(16, 7, 8, 48), circle(33, 7, 8, 8, math.pi / 8),
        circle(4, 20, 4, 32), circle(20, 20, 8, 48), circle(26.8, 20, 4, 32), circle(36, 20, 4, 8, math.pi / 8),
        circle(7, 33, 4, 8, math.pi / 8), circle(12, 33, 4, 8, math.pi / 8), circle(24, 33, 8, 8, math.pi / 8), circle(35.2, 33, 8, 48),
    ]
    return prism([(0, 0), (40, 0), (40, 40), (0, 40)], 10.0, lambda u, v, w: (u, v, w), holes)


SYNTHETIC = {f.__name__: f for f in (cube_20, thin_wall_comb, bridge_span, overhang_tower, hollow_ring_holes)}
SYNTHETIC_SHA256 = {
    "cube_20": "062d548a00bc0b8bac246f06ec324df41683afa877d20d7310951c4a8803749d",
    "thin_wall_comb": "368e7d69769f978320864dac39c64635e8d80cfcc28566536b9740561a64346c",
    "bridge_span": "bd47a5cf1546085d10c827dab80328e1f80de65644258af9c12140ae50f68501",
    "overhang_tower": "c42445b0f2bfd60ea6ff2b0d9eae1a03808809612391891281055296176bb599",
    "hollow_ring_holes": "3b838a8cab836745aa2d600694ef4c4429f2f22506a3e3404b86c7d45197bf58",
}


@dataclass(frozen=True)
class Case:
    name: str
    title: str
    model: str
    profile: str = "standard"


CASES = {case.name: case for case in (
    Case("cube_20", "20 mm cube", "cube_20"),
    Case("thin_wall_comb", "Thin wall comb", "thin_wall_comb"),
    Case("bridge_span", "Bridge span", "bridge_span"),
    Case("overhang_tower", "Overhang tower, supports", "overhang_tower", "supports"),
    Case("hollow_ring_holes", "Bolt hole plate", "hollow_ring_holes"),
    Case("benchy", "3DBenchy", "3dbenchy"),
    Case("pi4_case", "Raspberry Pi 4 case", "raspberry_pi4_case"),
    Case("mini_z_bottom", "Prusa MINI Z bottom", "prusa_mini_z_bottom"),
    Case("gridfinity_5x3", "Gridfinity 5x3 baseplate", "gridfinity_weighted_baseplate_5x3"),
    Case("nema23_gearbox", "NEMA 23 gearbox", "nema23_planetary_gearbox_body"),
    Case("moon_tycho", "NASA Moon, Tycho crater", "nasa_moon_tycho_crater"),
    Case("so101_arm", "SO-101 follower arm plate", "so101_follower_arm_plate"),
    Case("moon_tycho_fine", "NASA Moon, 0.12 mm layers", "nasa_moon_tycho_crater", "fine"),
    Case("nema23_gearbox_functional", "NEMA 23 gearbox, 4 walls and 40% gyroid", "nema23_planetary_gearbox_body", "functional"),
    Case("so101_arm_supports", "SO-101 follower arm plate, supports", "so101_follower_arm_plate", "supports"),
)}

SUITES = {
    "smoke": ["cube_20", "bridge_span", "overhang_tower"],
    "ci": ["cube_20", "thin_wall_comb", "bridge_span", "overhang_tower", "benchy", "pi4_case", "mini_z_bottom", "moon_tycho"],
    "wasm": ["cube_20", "thin_wall_comb", "bridge_span", "benchy", "pi4_case", "mini_z_bottom"],
    "full": list(CASES),
}
REPEATS = {"smoke": 1, "ci": 1, "wasm": 3, "full": 3}


def select(suite, names=None):
    chosen = [name.strip() for name in names.split(",") if name.strip()] if names else SUITES[suite]
    unknown = [name for name in chosen if name not in CASES]
    if unknown:
        raise ValueError(f"unknown case {', '.join(unknown)} (known: {', '.join(CASES)})")
    return [CASES[name] for name in dict.fromkeys(chosen)]


def center(faces):
    lows = [min(p[axis] for face in faces for p in face) for axis in range(3)]
    highs = [max(p[axis] for face in faces for p in face) for axis in range(3)]
    shift = (CENTER[0] - (lows[0] + highs[0]) / 2, CENTER[1] - (lows[1] + highs[1]) / 2, -lows[2])
    return [tuple(tuple(p[axis] + shift[axis] for axis in range(3)) for p in face) for face in faces]


def normal(a, b, c):
    u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
    n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    size = math.sqrt(sum(k * k for k in n)) or 1.0
    return [round(k / size, 5) + 0.0 for k in n]


def binary_stl(faces):
    out = bytearray(b"slicerbench".ljust(80, b"\0") + struct.pack("<I", len(faces)))
    for face in faces:
        out += RECORD.pack(*normal(*face), *(value + 0.0 for point in face for value in point), 0)
    return bytes(out)


def synthetic_stl(name):
    faces = [tuple(tuple(round(value, 4) for value in point) for point in face) for face in center(SYNTHETIC[name]())]
    return binary_stl(faces)


def triangles(data):
    count = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
    return count if len(data) >= 84 + 50 * count else 0


def place(data, turn):
    if not triangles(data):
        data = binary_stl(read_faces(data))
    columns = list(zip(*RECORD.iter_unpack(data[84:84 + 50 * triangles(data)])))
    columns = [column for i in range(0, 12, 3) for column in turn(*columns[i:i + 3])]
    for axis in range(3):
        own = range(3 + axis, 12, 3)
        low, high = min(min(columns[i]) for i in own), max(max(columns[i]) for i in own)
        shift = CENTER[axis] - (low + high) / 2 if axis < 2 else 0.0 - low
        for i in own:
            columns[i] = [value + shift for value in columns[i]]
    body = b"".join(starmap(RECORD.pack, zip(*columns, repeat(0))))
    return b"slicerbench".ljust(80, b"\0") + struct.pack("<I", len(body) // 50) + body


def read_faces(data):
    count = triangles(data)
    if count:
        return [(f[0:3], f[3:6], f[6:9]) for f in struct.iter_unpack("<12x9f2x", data[84:84 + 50 * count])]
    points = [tuple(float(v) for v in line.split()[1:4]) for line in data.decode("latin-1").splitlines()
              if line.strip().startswith("vertex")]
    if not points or len(points) % 3:
        raise ValueError("not an STL file")
    return [tuple(points[i:i + 3]) for i in range(0, len(points), 3)]


def inspect(data):
    faces = read_faces(data)
    edges = Counter((face[i], face[(i + 1) % 3]) for face in faces for i in range(3))
    volume = sum(
        a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])
        for a, b, c in faces) / 6
    lows = [min(p[axis] for face in faces for p in face) for axis in range(3)]
    highs = [max(p[axis] for face in faces for p in face) for axis in range(3)]
    return {
        "triangles": len(faces),
        "manifold": all(count == 1 and edges.get((b, a)) == 1 for (a, b), count in edges.items()),
        "degenerate": sum(len(set(face)) < 3 for face in faces),
        "volume_mm3": round(volume, 3),
        "size_mm": [round(high - low, 4) for low, high in zip(lows, highs)],
        "z_min": lows[2],
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_bytes(data)
    os.replace(part, path)


def download(name, folder):
    item = json.loads(MODELS_JSON.read_text(encoding="utf-8"))[name]
    path = folder / "source" / f"{name}.stl"
    if path.is_file():
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == item["sha256"]:
            return data, item
    for delay in DELAYS:
        try:
            with urllib.request.urlopen(item["url"], timeout=60) as reply:
                data = reply.read()
            break
        except (urllib.error.URLError, OSError) as error:
            if delay is None:
                raise RuntimeError(f"{name}: download failed: {error}") from None
            time.sleep(delay * random.uniform(0.7, 1.3))
    found = hashlib.sha256(data).hexdigest()
    if found != item["sha256"]:
        raise RuntimeError(f"{name}: sha256 is {found}, expected {item['sha256']}")
    save(path, data)
    return data, item


def prepare(model, work):
    folder = Path(work).resolve() / "models"
    path = folder / f"{model}.stl"
    note = folder / f"{model}.json"
    origin = SYNTHETIC_SHA256[model] if model in SYNTHETIC else json.loads(MODELS_JSON.read_text(encoding="utf-8"))[model]["sha256"]
    try:
        known = json.loads(note.read_text(encoding="utf-8"))
        if known.pop("origin") == [origin, PLACEMENT] and hashlib.sha256(path.read_bytes()).hexdigest() == known["stl_sha256"]:
            return path, known
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    if model in SYNTHETIC:
        data = synthetic_stl(model)
        found = hashlib.sha256(data).hexdigest()
        if found != SYNTHETIC_SHA256[model]:
            raise RuntimeError(f"{model}: generated sha256 {found} does not match")
    else:
        source, item = download(model, folder)
        data = place(source, TURNS[item.get("turn", "z+")])
    save(path, data)
    facts = {"stl_sha256": hashlib.sha256(data).hexdigest(), "stl_bytes": len(data),
             "stl_triangles": triangles(data)}
    save(note, json.dumps({"origin": [origin, PLACEMENT], **facts}).encode())
    return path, facts


def main():
    parser = argparse.ArgumentParser(prog="python3 -m slicerbench.suites")
    parser.add_argument("--work-dir", default=os.environ.get("SLICERBENCH_WORK", "work"))
    parser.add_argument("--models", help="comma separated, default all synthetic models")
    args = parser.parse_args()
    names = args.models.split(",") if args.models else list(SYNTHETIC)
    bad = 0
    for name in names:
        path, _ = prepare(name, args.work_dir)
        found = inspect(path.read_bytes())
        bad += name in SYNTHETIC and not (found["manifold"] and not found["degenerate"] and found["z_min"] == 0)
        print(json.dumps({"model": name, "path": str(path), **found}))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
