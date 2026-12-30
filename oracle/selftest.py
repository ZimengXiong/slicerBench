#!/usr/bin/env python3
import math
import os
import struct
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build as builder
from grade import grade_gcode

ROOT = HERE.parent
WIDTH, HEIGHT = 0.45, 0.2
BEAD = HEIGHT * (WIDTH - HEIGHT * (1 - math.pi / 4))
FILAMENT = math.pi * 1.75 ** 2 / 4
CENTER = 175.0


def write_stl(path, boxes):
    faces = ((0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7))
    out = bytearray(80) + struct.pack("<I", 12 * len(boxes))
    for x0, y0, z0, x1, y1, z1 in boxes:
        corner = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
        for face in faces:
            out += struct.pack("<3f", 0, 0, 0)
            for k in face:
                out += struct.pack("<3f", *corner[k])
            out += b"\0\0"
    Path(path).write_bytes(out)


def write_ascii(path, boxes):
    write_stl(path, boxes)
    data = Path(path).read_bytes()
    lines = ["solid part"]
    for i in range(struct.unpack("<I", data[80:84])[0]):
        v = struct.unpack("<9f", data[96 + 50 * i:132 + 50 * i])
        lines += ["facet normal 0 0 0", "outer loop"] + ["vertex %g %g %g" % v[k:k + 3] for k in (0, 3, 6)] + ["endloop", "endfacet"]
    Path(path).write_text("\n".join(lines + ["endsolid part"]) + "\n")


class Writer:
    def __init__(self, tags=True):
        self.lines = ["M140 S60", "M104 S210", "M109 S210", "G28", "G21", "G90", "M83", "G92 E0"]
        self.tags, self.role, self.shift, self.lift = tags, None, CENTER, 0.0

    def raw(self, text):
        self.lines.append(text)

    def layer(self, z):
        self.z = z
        if self.tags:
            self.lines += [";LAYER_CHANGE", f";Z:{z:.3f}", f";HEIGHT:{HEIGHT}"]
        self.lines.append(f"G1 Z{z + self.lift:.3f} F600")

    def path(self, points, role="Outer wall", flow=1.0):
        if self.tags and role != self.role:
            self.lines += [f";TYPE:{role}", f";WIDTH:{WIDTH}"]
        self.role = role
        x, y = points[0]
        self.lines += ["G1 E-0.8 F1800", f"G0 X{x + self.shift:.3f} Y{y + self.shift:.3f} F9000", "G1 E0.8 F1800", "G1 F3000"]
        for u, v in points[1:]:
            self.lines.append(f"G1 X{u + self.shift:.3f} Y{v + self.shift:.3f} E{math.hypot(u - x, v - y) * BEAD * flow / FILAMENT:.5f}")
            x, y = u, v

    def loop(self, box, inset, role, flow=1.0, skip=None):
        x0, y0, x1, y1 = box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset
        if x1 - x0 < 0.05 or y1 - y0 < 0.05:
            return
        points = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
        if skip:
            points = points[1:]
        self.path(points, role, flow)

    def fill(self, box, inset, step, role, along="x", flow=1.0, trim=(0, 0)):
        x0, y0, x1, y1 = box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset
        if x1 - x0 < 0.2 or y1 - y0 < 0.2:
            return
        size = y1 - y0 if along == "x" else x1 - x0
        n = max(1, round(size / step))
        for i in range(n):
            t = (i + 0.5) * size / n
            a, b = ((x0 + trim[0], y0 + t), (x1 - trim[1], y0 + t)) if along == "x" else ((x0 + t, y0 + trim[0]), (x0 + t, y1 - trim[1]))
            self.path([a, b] if i % 2 == 0 else [b, a], role, flow)

    def section(self, box, solid, i, flow=1.0, wall=1.0, skip=None):
        self.loop(box, WIDTH * 1.5, "Inner wall", flow * wall, skip)
        self.loop(box, WIDTH / 2, "Outer wall", flow * wall, skip)
        along = "x" if i % 2 else "y"
        if solid:
            self.fill(box, WIDTH * 2, WIDTH, "Solid infill", along, flow)
        else:
            self.fill(box, WIDTH * 1.9, 3.0, "Sparse infill", along, flow)

    def text(self):
        return "\n".join(self.lines + ["G1 E-0.8 F1800", "M104 S0", "M140 S0", "M84"]) + "\n"


CUBE = (-10, -10, 0, 10, 10, 20)
PIN = (14, -1, 0, 16, 1, 20)
FIN = (10, -0.45, 0, 17, 0.45, 20)
CAP = [(-3, -10, 0, 3, 10, 10), (-12, -10, 10, 12, 10, 12)]
PORTAL = [(-12, -5, 0, -6, 5, 10), (6, -5, 0, 12, 5, 10), (-12, -5, 10, 12, 5, 12)]


def flat(box):
    return box[0], box[1], box[3], box[4]


def cube(tags=True, edit=None, flow=1.0, wall=1.0, top=1.0, layers=range(1, 101), box=None, before=None, lift=0.0, extra=None):
    out = Writer(tags)
    out.lift = lift
    if before:
        before(out)
    for i in layers:
        out.layer(i * HEIGHT)
        solid = i <= 4 or i > 96
        kind = edit(i) if edit else None
        if kind != "gone":
            now = flow * (top if i > 96 else 1.0)
            out.section(flat(box or CUBE), solid, i, now, wall, skip=kind == "open")
            if kind == "twice":
                out.section(flat(box or CUBE), solid, i, now, wall)
        if extra:
            extra(out, i)
    return out.text()


def portal(tags=True, trim=(0, 0)):
    out = Writer(tags)
    for i in range(1, 61):
        out.layer(i * HEIGHT)
        if i <= 50:
            for leg in PORTAL[:2]:
                out.section(flat(leg), i <= 4 or i > 47, i)
            continue
        box = flat(PORTAL[2])
        out.loop(box, WIDTH * 1.5, "Inner wall")
        out.loop(box, WIDTH / 2, "Outer wall")
        out.fill(box, WIDTH * 2, WIDTH, "Bridge" if i == 51 else "Solid infill", "x" if i % 2 else "y", trim=trim if i == 51 else (0, 0))
    return out.text()


def cap(tags=True, start=1, top=49, stray=False, held=True, inside=False):
    out = Writer(tags)
    for i in range(1, 61):
        out.layer(i * HEIGHT)
        if held and start <= i <= top:
            for x0, x1 in ((-12, -3.6), (3.6, 12)):
                out.fill((x0, -10, x1, 10), 0.3, 1.8, "Support", "y")
                out.path([(x0 + 0.3, -9.7), (x1 - 0.3, -9.7)], "Support")
                out.path([(x0 + 0.3, 9.7), (x1 - 0.3, 9.7)], "Support")
            if inside:
                out.path([(-6, 0), (2.5, 0), (2.5, 1), (-6, 1)], "Support")
        if stray and i <= 49:
            out.loop((18, -4, 24, 4), 0.3, "Support")
            out.fill((18, -4, 24, 4), 0.4, 1.8, "Support", "y")
        box = flat(CAP[0] if i <= 50 else CAP[1])
        out.section(box, i <= 4 or i > 47, i)
    return out.text()


def pins(tags=True, skip=False):
    def add(out, i):
        if not skip:
            out.loop(flat(PIN), WIDTH / 2, "Outer wall")
            out.fill(flat(PIN), WIDTH, WIDTH, "Solid infill", "x")
    return cube(tags, extra=add)


def fins(tags=True, skip=False):
    def add(out, i):
        if not skip:
            out.path([(9.8, -0.225), (16.775, -0.225), (16.775, 0.225), (9.8, 0.225)], "Outer wall")
    return cube(tags, extra=add)


def at(layer, action):
    return lambda out, i: action(out) if i == layer else None


def insert(line, layer=30):
    return lambda tags=True: cube(tags, extra=at(layer, lambda out: out.raw(line)))


def absolute(text):
    total, out = 0.0, []
    for line in text.splitlines():
        if line == "M83":
            line = "M82"
        elif " E" in line and line.startswith("G1"):
            head, tail = line.split(" E", 1)
            value, _, rest = tail.partition(" ")
            total += float(value)
            line = f"{head} E{total:.5f}" + (f" {rest}" if rest else "")
        out.append(line)
    return "\n".join(out) + "\n"


def relative(text):
    x = y = z = 0.0
    out = []
    for line in text.splitlines():
        if line == "G90":
            line = "G91"
        elif line.startswith(("G0", "G1")):
            words = []
            for word in line.split():
                if word[0] in "XYZ":
                    value = float(word[1:])
                    old = {"X": x, "Y": y, "Z": z}[word[0]]
                    word = f"{word[0]}{value - old:.3f}"
                    if word[0] == "X":
                        x = value
                    elif word[0] == "Y":
                        y = value
                    else:
                        z = value
                words.append(word)
            line = " ".join(words)
        out.append(line)
    return "\n".join(out) + "\n"


def disc(tags=True, clockwise=False):
    out = Writer(tags)
    out.lines += ["G1 F3000"]
    for i in range(1, 26):
        out.layer(i * HEIGHT)
        if tags:
            out.lines += [";TYPE:Outer wall", f";WIDTH:{WIDTH}"]
        for k in range(22):
            r = 10 - WIDTH * (k + 0.5)
            out.lines += [f"G0 X{CENTER + r:.4f} Y{CENTER} F9000", f"G{2 if clockwise else 3} X{CENTER + r:.4f} Y{CENTER} I{-r:.4f} J0 E{2 * math.pi * r * BEAD / FILAMENT:.5f} F3000"]
    return out.text()


def write_disc(path):
    ring = [(10 * math.cos(2 * math.pi * k / 180), 10 * math.sin(2 * math.pi * k / 180)) for k in range(180)]
    out = bytearray(80) + struct.pack("<I", 720)
    for k in range(180):
        (a, b), (c, d) = ring[k], ring[(k + 1) % 180]
        for face in (((0, 0, 0), (c, d, 0), (a, b, 0)), ((0, 0, 5), (a, b, 5), (c, d, 5)), ((a, b, 0), (c, d, 0), (c, d, 5)), ((a, b, 0), (c, d, 5), (a, b, 5))):
            out += struct.pack("<3f", 0, 0, 0) + b"".join(struct.pack("<3f", *p) for p in face) + b"\0\0"
    Path(path).write_bytes(out)


def hover(out):
    out.path([(16, -4), (24, -4), (24, 4), (16, 4), (16, -4)], "Outer wall")


def spill(out):
    out.path([(-10, 5), (-16, 5), (-16, 7), (-10, 7)], "Outer wall")


HELD = {"supports": True}


def cases():
    yield "clean cube", "cube", lambda: cube(), None, {}
    yield "clean cube, no tags", "cube", lambda: cube(False), None, {}
    yield "clean cube, ASCII STL", "ascii", lambda: cube(), None, {}
    yield "clean cube, absolute E", "cube", lambda: absolute(cube()), None, {}
    yield "clean cube, relative XYZ", "cube", lambda: relative(cube()), None, {}
    yield "clean cube, CRLF", "cube", lambda: cube().replace("\n", "\r\n"), None, {}
    yield "clean disc, G3 arcs", "disc", lambda: disc(), None, {}
    yield "clean disc, G2 arcs, no tags", "disc", lambda: disc(False, True), None, {}
    yield "clean pin", "pin", lambda: pins(), None, {}
    yield "clean fin", "fin", lambda: fins(), None, {}
    yield "clean bridge", "portal", lambda: portal(), None, {}
    yield "clean bridge, no tags", "portal", lambda: portal(False), None, {}
    yield "clean supports", "cap", lambda: cap(), None, HELD
    yield "clean supports, no tags", "cap", lambda: cap(False), None, HELD
    yield "clean cube, centred bed declared", "cube", lambda: shifted(cube().replace("G28", "; bed_shape = -175x-175,175x-175,175x175,-175x175\nG28"), -CENTER), None, {}
    for tags in (True, False):
        tail = "" if tags else ", no tags"
        yield "missing layer" + tail, "cube", lambda tags=tags: cube(tags, lambda i: "gone" if i == 50 else None), "missing_layer", {}
        yield "truncated print" + tail, "cube", lambda tags=tags: cube(tags, layers=range(1, 61)), "missing_layer", {}
        yield "missing wall" + tail, "cube", lambda tags=tags: cube(tags, lambda i: "open" if 40 <= i <= 44 else None), "missing_wall", {}
        yield "missing island" + tail, "pin", lambda tags=tags: pins(tags, True), "missing_island", {}
        yield "missing thin wall" + tail, "fin", lambda tags=tags: fins(tags, True), "hollow_slit_wall", {}
        yield "stray plastic" + tail, "cube", lambda tags=tags: cube(tags, extra=at(30, spill)), "stray_plastic", {}
        yield "wrong size" + tail, "cube", lambda tags=tags: cube(tags, box=(-9.7, -9.7, 0, 9.7, 9.7, 20)), "dimensional_error", {}
        yield "double extrusion" + tail, "cube", lambda tags=tags: cube(tags, lambda i: "twice" if i == 30 else None), "double_extrusion", {}
        yield "overfill" + tail, "cube", lambda tags=tags: cube(tags, flow=1.7), "overfill", {}
        yield "half flow" + tail, "cube", lambda tags=tags: cube(tags, flow=0.5), "half_flow", {}
        yield "half flow walls" + tail, "cube", lambda tags=tags: cube(tags, wall=0.5), "half_flow", {}
        yield "starved top" + tail, "cube", lambda tags=tags: cube(tags, top=0.5), "underfill", {}
        yield "triple volume" + tail, "cube", lambda tags=tags: cube(tags, flow=4.0), "volume_balance", {}
        yield "first layer in air" + tail, "cube", lambda tags=tags: cube(tags, lift=0.6), "first_layer_in_air", {}
        yield "floating extrusion" + tail, "cube", lambda tags=tags: cube(tags, extra=at(60, hover)), "floating_extrusion", {}
        yield "floating after a gap" + tail, "cube", lambda tags=tags: cube(tags, lambda i: "gone" if 50 <= i <= 53 else None), "floating_extrusion", {}
        yield "bridge free at one end" + tail, "portal", lambda tags=tags: portal(tags, (0, 7.5)), "free_bridge_end", {}
        yield "bridge free at both ends" + tail, "portal", lambda tags=tags: portal(tags, (7.5, 7.5)), "unanchored_bridge", {}
        yield "mid-air support" + tail, "cap", lambda tags=tags: cap(tags, start=20), "mid_air_support", HELD
        yield "support fused to the roof" + tail, "cap", lambda tags=tags: cap(tags, top=50), "welded_support", HELD
        yield "stray support" + tail, "cap", lambda tags=tags: cap(tags, stray=True), "stray_exterior_support", HELD
        yield "bare overhang" + tail, "cap", lambda tags=tags: cap(tags, held=False), "bare_overhang", HELD
    yield "support inside a wall", "cap", lambda: cap(inside=True), "welded_support", HELD
    yield "NaN coordinate", "cube", lambda: insert("G1 Xnan Y175 E0.01")(), "bad_number", {}
    yield "infinite coordinate", "cube", lambda: insert("G1 X175 Yinf E0.01")(), "bad_number", {}
    yield "exponent number", "cube", lambda: insert("G1 X1.75e+02 Y175 E0.01")(), "bad_number", {}
    yield "absurd coordinate", "cube", lambda: insert("G1 X1750000 Y175")(), "bad_number", {}
    yield "F0", "cube", lambda: insert("G1 X170 F0")(), "zero_feedrate", {}
    yield "no feedrate", "cube", lambda: "\n".join(" ".join(w for w in line.split() if w[0] != "F" or line[0] == ";") for line in cube().splitlines()) + "\n", "zero_feedrate", {}
    yield "off bed", "cube", lambda: shifted(cube(), 180), "off_bed", {}
    yield "centred file on a corner bed", "cube", lambda: shifted(cube(), -CENTER), "off_bed", {}
    yield "too tall", "cube", lambda: cube(), "off_bed", {"bed": "350x350x15"}
    yield "Z plunge", "cube", lambda: cube(extra=at(60, lambda out: out.lines.extend(["G1 Z4 F600", "G1 X168 Y168 F3000", "G1 Z12.000 F600"]))), "z_order", {}
    yield "E spike", "cube", lambda: insert("G1 X170 Y170 E40 F3000")(), "e_spike", {}
    yield "blob", "cube", lambda: insert("G1 E20 F300")(), "e_spike", {}
    yield "huge retraction", "cube", lambda: cube(extra=at(30, lambda out: out.lines.extend(["G1 E-30 F1800", "G1 X180 F9000", "G1 E30 F1800"]))), "retraction_error", {}
    yield "never primed", "cube", lambda: cube().replace("G1 E0.8 F1800\n", ""), "retraction_error", {}
    yield "cold nozzle", "cube", lambda: insert("M104 S0")(), "temp_error", {}
    yield "nozzle too hot", "cube", lambda: insert("M104 S420")(), "temp_error", {}
    yield "bed too hot", "cube", lambda: insert("M140 S200")(), "temp_error", {}
    yield "garbage bytes", "cube", lambda: insert("\x01\x02G1 X\x7f")(), "syntax_error", {}
    yield "cut-off line", "cube", lambda: cube(layers=range(1, 100)) + "G1 X175.2 Y", "syntax_error", {}
    yield "empty file", "cube", lambda: "G28\nM84\n", "syntax_error", {}


def shifted(text, by):
    out = []
    for line in text.splitlines():
        if line.startswith(("G0", "G1")):
            line = " ".join(f"{w[0]}{float(w[1:]) + by:.3f}" if w[0] in "XY" else w for w in line.split())
        out.append(line)
    return "\n".join(out) + "\n"


def models(folder):
    names = {"cube": [CUBE], "pin": [CUBE, PIN], "fin": [CUBE, FIN], "cap": CAP, "portal": PORTAL}
    for name, boxes in names.items():
        write_stl(folder / f"{name}.stl", boxes)
    write_ascii(folder / "ascii.stl", [CUBE])
    write_disc(folder / "disc.stl")


def check(job):
    folder, number = job
    name, model, text, wanted, options = list(cases())[number]
    path = folder / f"case{number}.gcode"
    path.write_bytes(text().encode("latin-1"))
    report = grade_gcode(folder / f"{model}.stl", path, bed=options.get("bed", "350x350x350"), supports=options.get("supports"))
    faults = {f["class"]: f["severity"] for box in report["categories"].values() for f in box["faults"]}
    if wanted is None:
        good = report["ok"] and report["passed"] and report["grade"] == "A" and not faults
    else:
        good = report["ok"] and faults.get(wanted) == "major" and not report["passed"] and report["grade"] != "A"
    return good, name, wanted or "clean", report, faults


def real_models():
    folders = [os.environ.get("ORACLE_MODELS"), "/mnt/4TB/scratch/wasm-1000-bench/models", ROOT / "parts", ROOT / "work/parts"]
    wanted = [
        ("benchy.gcode", ("benchy.stl", "3DBenchy.stl"), False),
        ("stanford_bunny.gcode", ("StanfordBunny_fixed.stl", "Stanford_Bunny.stl"), False),
        ("stanford_bunny_supports.gcode", ("StanfordBunny_fixed.stl", "Stanford_Bunny.stl"), True),
    ]
    for gcode, names, supports in wanted:
        stl = next((Path(folder) / name for folder in folders if folder for name in names if (Path(folder) / name).is_file()), None)
        yield ROOT / "gcodeASM" / gcode, stl, supports


def main():
    begun = time.perf_counter()
    for path in builder.build().values():
        print(path)
    bad = 0
    with tempfile.TemporaryDirectory(prefix="oracle-") as name:
        folder = Path(name)
        models(folder)
        work = [(folder, number) for number in range(len(list(cases())))]
        with ProcessPoolExecutor(max(2, min(6, (os.cpu_count() or 2) // 2))) as pool:
            results = list(pool.map(check, work))
    for good, title, wanted, report, faults in results:
        bad += not good
        found = " ".join(f"{k}{'' if v == 'major' else ' (minor)'}" for k, v in faults.items()) or "no faults"
        print(f"{'ok  ' if good else 'FAIL'} {title:36} {report['score']:5.1f} {report['grade']}  {found}" + (f"  {report.get('error', '')}" if not report["ok"] else ""))
    for gcode, stl, supports in real_models():
        if not gcode.is_file() or stl is None:
            print(f"skip {gcode.name:36} no {'STL' if gcode.is_file() else 'G-code'} here")
            continue
        report = min((grade_gcode(stl, gcode, supports=supports) for _ in range(3)), key=lambda r: r["oracle_wall_ms"])
        good = report["ok"] and report["passed"] and report["grade"] == "A"
        slow = report["oracle_wall_ms"] >= 1000
        bad += not good
        faults = [f"{f['class']} x{f['count']}" for box in report["categories"].values() for f in box["faults"]]
        print(f"{'ok  ' if good else 'FAIL'} {gcode.name:36} {report['score']:5.1f} {report['grade']}  {report['oracle_wall_ms']:.0f} ms{' (over 1 s)' if slow else ''}  {', '.join(faults) or 'no faults'}")
    print(f"{len(results) - sum(not r[0] for r in results)} of {len(results)} synthetic cases passed, {bad} failures, {time.perf_counter() - begun:.1f} s")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
