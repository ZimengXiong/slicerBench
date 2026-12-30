from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from pathlib import Path

from .schema import FILAMENT_DENSITY, FILAMENT_DIAMETER

LIMITS = {
    "default_accel": 5000.0,
    "max_vel": 500.0,
    "max_z_vel": 15.0,
    "max_z_accel": 300.0,
    "max_e_vel": 60.0,
    "max_e_accel": 5000.0,
    "square_corner_velocity": 5.0,
}
WORD = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
AREA = math.pi * FILAMENT_DIAMETER ** 2 / 4
WINDOW = 40000
TAIL = 4000
ARC_STEP = 0.5


class Planner:
    def __init__(self, limits=None):
        unknown = set(limits or {}) - set(LIMITS)
        if unknown:
            raise ValueError(f"unknown limit {', '.join(sorted(unknown))}")
        self.limits = {**LIMITS, **(limits or {})}
        self.print_accel = self.travel_accel = self.limits["default_accel"]
        self.corner = self.limits["square_corner_velocity"] ** 2 * (math.sqrt(2) - 1)
        self.length, self.accel, self.speed, self.entry, self.extruding = [], [], [], [], []
        self.start = 0.0
        self.last = None
        self.print_s = self.travel_s = self.retract_s = self.dwell_s = 0.0
        self.print_mm = self.travel_mm = 0.0
        self.moves = self.print_moves = self.retractions = 0
        self.net_e = self.peak_e = 0.0

    def filament(self, amount, feed):
        self.flush()
        limits = self.limits
        speed = min(feed, limits["max_e_vel"])
        accel = limits["max_e_accel"]
        size = abs(amount)
        if speed * speed > size * accel:
            self.retract_s += 2 * math.sqrt(size / accel)
        else:
            self.retract_s += size / speed + speed / accel
        self.moves += 1
        self.retractions += amount < 0
        self.net_e += amount
        if self.net_e > self.peak_e:
            self.peak_e = self.net_e

    def move(self, dx, dy, dz, de, feed):
        size = math.sqrt(dx * dx + dy * dy + dz * dz)
        if size < 1e-9:
            if de:
                self.filament(de, feed)
            return
        limits = self.limits
        accel = self.print_accel if de > 0 else self.travel_accel
        speed = limits["max_vel"]
        if feed < speed:
            speed = feed
        ux, uy, uz = dx / size, dy / size, dz / size
        if dz:
            share = abs(uz)
            speed = min(speed, limits["max_z_vel"] / share)
            accel = min(accel, limits["max_z_accel"] / share)
        if de:
            share = abs(de) / size
            if speed * share > limits["max_e_vel"]:
                speed = limits["max_e_vel"] / share
            self.net_e += de
            if self.net_e > self.peak_e:
                self.peak_e = self.net_e
        square = speed * speed
        entry = 0.0
        last = self.last
        if last:
            cosine = -(ux * last[0] + uy * last[1] + uz * last[2])
            if cosine < 0.999999:
                if cosine < -0.999999:
                    cosine = -0.999999
                sine = math.sqrt(0.5 * (1.0 - cosine))
                tangent = 0.5 * sine / math.sqrt(0.5 * (1.0 + cosine))
                entry = min(square, last[3], self.corner * sine / (1.0 - sine), tangent * size * accel, tangent * last[4])
        self.last = (ux, uy, uz, square, size * accel)
        self.length.append(size)
        self.accel.append(accel)
        self.speed.append(square)
        self.entry.append(entry)
        self.extruding.append(de > 0)
        self.moves += 1
        if de > 0:
            self.print_moves += 1
            self.print_mm += size
        else:
            self.travel_mm += size
        if len(self.length) >= WINDOW:
            self.drain(TAIL)

    def flush(self):
        if self.length:
            self.drain(0)
        self.last = None

    def drain(self, keep):
        length, accel, speed, entry = self.length, self.accel, self.speed, self.entry
        count = len(length)
        reach = [0.0] * (count + 1)
        follow = 0.0
        for i in range(count - 1, -1, -1):
            follow = min(entry[i], follow + 2.0 * accel[i] * length[i])
            reach[i] = follow
        first = self.start
        root = math.sqrt(first)
        printing = travel = 0.0
        for i in range(count - keep):
            size, rate = length[i], accel[i]
            gain = 2.0 * rate * size
            final = min(reach[i + 1], first + gain)
            top = min(speed[i], (first + final + gain) / 2)
            peak = math.sqrt(top)
            end = math.sqrt(final)
            spent = (2 * peak - root - end) / rate + max(0.0, size - (2 * top - first - final) / (2 * rate)) / peak
            if self.extruding[i]:
                printing += spent
            else:
                travel += spent
            first, root = final, end
        self.print_s += printing
        self.travel_s += travel
        self.start = first if keep else 0.0
        for values in (length, accel, speed, entry, self.extruding):
            del values[:count - keep]

    def arc(self, clockwise, x, y, z, e, nx, ny, nz, de, words, feed):
        i, j = words.get("I", 0.0), words.get("J", 0.0)
        if "R" in words:
            radius = words["R"]
            dx, dy = nx - x, ny - y
            chord = math.hypot(dx, dy)
            if not chord:
                return
            lift = math.sqrt(max(0.0, radius * radius - chord * chord / 4)) / chord
            if clockwise != (radius < 0):
                lift = -lift
            i, j = dx / 2 - dy * lift, dy / 2 + dx * lift
        cx, cy = x + i, y + j
        radius = math.hypot(i, j)
        start = math.atan2(y - cy, x - cx)
        sweep = math.atan2(ny - cy, nx - cx) - start
        if clockwise and sweep >= -1e-9:
            sweep -= 2 * math.pi
        elif not clockwise and sweep <= 1e-9:
            sweep += 2 * math.pi
        steps = max(1, math.ceil(abs(sweep) * radius / ARC_STEP))
        px, py = x, y
        for step in range(1, steps + 1):
            if step == steps:
                qx, qy = nx, ny
            else:
                angle = start + sweep * step / steps
                qx, qy = cx + radius * math.cos(angle), cy + radius * math.sin(angle)
            self.move(qx - px, qy - py, (nz - z) / steps, de / steps, feed)
            px, py = qx, qy


def words_of(parts, code):
    try:
        return {part[0]: float(part[1:]) for part in parts[1:]}
    except ValueError:
        return {letter.upper(): float(value) for letter, value in WORD.findall(code.partition("*")[0])}


def plan(path, limits=None):
    began = time.perf_counter()
    path = Path(path)
    planner = Planner(limits)
    move = planner.move
    x = y = z = e = 0.0
    feed = 25.0
    relative = relative_e = False
    lines = top = 0
    with path.open(encoding="latin-1") as file:
        for line in file:
            lines += 1
            code = line.partition(";")[0]
            parts = code.split()
            if not parts:
                continue
            op = parts[0]
            if op[0] in "Nn" and len(parts) > 1 and op[1:].isdigit():
                parts = parts[1:]
                code = " ".join(parts)
                op = parts[0]
            if op not in COMMANDS:
                match = WORD.match(op)
                if not match:
                    continue
                name = match[1].upper() + match[2]
                op = SHORT.get(name, name)
                if op not in COMMANDS or not op[0] in "GM":
                    continue
                parts = [op, *(a + b for a, b in WORD.findall(code)[1:])]
            if op == "G1" or op == "G0":
                nx, ny, nz, de = x, y, z, 0.0
                try:
                    for part in parts[1:]:
                        letter = part[0]
                        value = float(part[1:])
                        if letter == "X":
                            nx = x + value if relative else value
                        elif letter == "Y":
                            ny = y + value if relative else value
                        elif letter == "E":
                            if relative or relative_e:
                                de = value
                            else:
                                de = value - e
                        elif letter == "F":
                            if value > 0:
                                feed = value / 60.0
                        elif letter == "Z":
                            nz = z + value if relative else value
                except ValueError:
                    words = words_of(parts, code)
                    nx = words.get("X", 0.0 if relative else x) + (x if relative else 0.0)
                    ny = words.get("Y", 0.0 if relative else y) + (y if relative else 0.0)
                    nz = words.get("Z", 0.0 if relative else z) + (z if relative else 0.0)
                    if "E" in words:
                        de = words["E"] if relative or relative_e else words["E"] - e
                    if words.get("F", 0.0) > 0:
                        feed = words["F"] / 60.0
                move(nx - x, ny - y, nz - z, de, feed)
                x, y, z = nx, ny, nz
                e += de
                if de > 0 and z > top:
                    top = z
            elif op == "G2" or op == "G3":
                words = words_of(parts, code)
                nx = words.get("X", 0.0 if relative else x) + (x if relative else 0.0)
                ny = words.get("Y", 0.0 if relative else y) + (y if relative else 0.0)
                nz = words.get("Z", 0.0 if relative else z) + (z if relative else 0.0)
                de = 0.0
                if "E" in words:
                    de = words["E"] if relative or relative_e else words["E"] - e
                if words.get("F", 0.0) > 0:
                    feed = words["F"] / 60.0
                planner.arc(op == "G2", x, y, z, e, nx, ny, nz, de, words, feed)
                x, y, z = nx, ny, nz
                e += de
                if de > 0 and z > top:
                    top = z
            elif op == "G92":
                words = words_of(parts, code)
                if not words:
                    x = y = z = e = 0.0
                x, y, z, e = words.get("X", x), words.get("Y", y), words.get("Z", z), words.get("E", e)
            elif op == "G90":
                relative = False
            elif op == "G91":
                relative = True
            elif op == "M82":
                relative_e = False
            elif op == "M83":
                relative_e = True
            elif op == "M204":
                words = words_of(parts, code)
                both = words.get("S", 0.0)
                planner.print_accel = max(0.0, words.get("P", 0.0)) or (both if both > 0 else planner.print_accel)
                planner.travel_accel = max(0.0, words.get("T", 0.0)) or (both if both > 0 else planner.travel_accel)
            elif op == "SET_VELOCITY_LIMIT":
                found = re.search(r"\bACCEL\s*=\s*([\d.]+)", code)
                if found and float(found[1]) > 0:
                    planner.print_accel = planner.travel_accel = float(found[1])
            elif op == "G4":
                words = words_of(parts, code)
                planner.flush()
                planner.dwell_s += words["S"] if "S" in words else words.get("P", 0.0) / 1000
            elif op == "G28":
                planner.flush()
                axes = {part[0].upper() for part in parts[1:]} & {"X", "Y", "Z"} or {"X", "Y", "Z"}
                x, y, z = (0.0 if axis in axes else value for axis, value in (("X", x), ("Y", y), ("Z", z)))
    planner.flush()
    volume = planner.peak_e * AREA
    return {
        "print_time_s": round(planner.print_s + planner.travel_s + planner.retract_s + planner.dwell_s, 3),
        "extrude_time_s": round(planner.print_s, 3),
        "travel_time_s": round(planner.travel_s, 3),
        "retract_time_s": round(planner.retract_s, 3),
        "dwell_time_s": round(planner.dwell_s, 3),
        "filament_mm": round(planner.peak_e, 3),
        "filament_mm3": round(volume, 3),
        "filament_g": round(volume / 1000 * FILAMENT_DENSITY, 4),
        "extrude_distance_mm": round(planner.print_mm, 3),
        "travel_distance_mm": round(planner.travel_mm, 3),
        "moves": planner.moves,
        "extrude_moves": planner.print_moves,
        "retractions": planner.retractions,
        "max_z_mm": round(top, 4),
        "gcode_lines": lines,
        "gcode_bytes": path.stat().st_size,
        "planner_wall_ms": round((time.perf_counter() - began) * 1000, 3),
    }


SHORT = {"G00": "G0", "G01": "G1", "G02": "G2", "G03": "G3", "G04": "G4"}
COMMANDS = {"G0", "G1", "G2", "G3", "G4", "G28", "G90", "G91", "G92", "M82", "M83", "M204", "SET_VELOCITY_LIMIT"}


def main():
    parser = argparse.ArgumentParser(prog="python3 -m slicerbench.planner")
    parser.add_argument("gcode", nargs="+")
    for name, value in LIMITS.items():
        parser.add_argument(f"--{name.replace('_', '-')}", type=float, default=value)
    args = parser.parse_args()
    limits = {name: getattr(args, name) for name in LIMITS}
    for path in args.gcode:
        print(json.dumps({"gcode": path, **plan(path, limits)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
