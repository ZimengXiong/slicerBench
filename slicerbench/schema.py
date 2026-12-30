from __future__ import annotations

import json
from pathlib import Path

SCHEMA_VERSION = 1

BED = (350.0, 350.0, 350.0)
CENTER = (175.0, 175.0)
FILAMENT_DIAMETER = 1.75
FILAMENT_DENSITY = 1.24

MACHINE = {
    "bed_x": BED[0],
    "bed_y": BED[1],
    "bed_z": BED[2],
    "center_x": CENTER[0],
    "center_y": CENTER[1],
    "nozzle_diameter": 0.4,
    "filament_diameter": FILAMENT_DIAMETER,
    "filament_type": "PLA",
    "filament_density": FILAMENT_DENSITY,
    "nozzle_temperature": 210,
    "bed_temperature": 60,
}

STANDARD = {
    "layer_height": 0.20,
    "first_layer_height": 0.20,
    "line_width": 0.45,
    "walls": 2,
    "top_layers": 4,
    "bottom_layers": 4,
    "infill_density": 15,
    "infill_pattern": "grid",
    "supports": False,
    "support_mode": "off",
    "support_on_build_plate_only": False,
    "brim_width": 0,
    "skirt_loops": 0,
    "wall_generator": "classic",
    "outer_wall_speed": 200,
    "inner_wall_speed": 200,
    "infill_speed": 270,
    "travel_speed": 500,
    "default_accel": 5000,
}

OVERRIDES = {
    "standard": {},
    "supports": {"supports": True, "support_mode": "normal", "support_on_build_plate_only": False},
    "tree": {"supports": True, "support_mode": "tree", "support_type": "tree", "support_on_build_plate_only": False},
    "fine": {"layer_height": 0.12, "first_layer_height": 0.20},
    "functional": {"walls": 4, "infill_density": 40, "infill_pattern": "gyroid"},
    "everyday": {"infill_pattern": "gyroid", "wall_generator": "arachne"},
}

PROFILES = {name: {"name": name, **MACHINE, **STANDARD, **extra} for name, extra in OVERRIDES.items()}

PLATFORMS = ("linux-x64", "macos-arm64", "windows-x64", "wasm")

OK = "ok"
ERROR = "error"
TIMEOUT = "timeout"
UNSUPPORTED = "unsupported"
UNAVAILABLE = "unavailable"


def profile(name):
    if name not in PROFILES:
        raise KeyError(f"unknown profile {name!r}, expected one of {', '.join(PROFILES)}")
    return dict(PROFILES[name])


def bed_text():
    return "x".join(f"{size:g}" for size in BED)


def write_profile(name, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.json"
    path.write_text(json.dumps(profile(name), indent=2) + "\n", encoding="utf-8")
    return path.resolve()


def load_profile(value):
    if value in PROFILES:
        return profile(value)
    return {**PROFILES["standard"], **json.loads(Path(value).read_text(encoding="utf-8"))}
