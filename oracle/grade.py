#!/usr/bin/env python3
import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import build as builder

CATEGORIES = ("geometry", "volume", "air_grounding", "supports", "firmware_motion")
CRITICAL = {
    "missing_layer", "missing_island", "missing_wall", "half_flow", "floating_extrusion", "first_layer_in_air",
    "mid_air_support", "bad_number", "zero_feedrate", "off_bed", "z_order", "syntax_error",
}
COST = {"critical": 25.0, "major": 15.0, "minor": 2.0}
GRADES = ((90, "A"), (80, "B"), (70, "C"), (60, "D"), (0, "F"))
PRESETS = {
    "standard": {}, "everyday": {}, "classic": {},
    "fine": {"layer_height": 0.12},
    "tree": {"enable_support": 1},
}
METRICS = {
    "geometry": ("layer_count", "height_mm", "stl_height_mm", "stl_volume_mm3", "stl_triangles", "stl_open_edges", "offset_x_mm", "offset_y_mm", "clipped_bottom_mm", "dim_error_mm", "dim_error_median_mm", "dim_error_max_mm", "layer_iou", "layer_iou_worst", "layer_iou_worst_z", "outline_mm", "bare_outline_mm", "tagged", "grid_mm"),
    "volume": ("part_mm3", "expected_low_mm3", "expected_high_mm3", "volume_ratio", "fill_ratio", "solid_density", "wall_flow_ratio", "starved_outline_mm"),
    "air_grounding": ("first_layer_bottom_mm", "bridge_spans", "loose_bridge_ends", "model_cantilever_ends", "model_unsupported_islands_mm2"),
    "supports": ("supports_present", "support_mm3", "support_layer_count", "overhang_mm2", "overhang_held_mm2", "idle_support_mm3"),
}
LOCK = threading.Lock()


def quiet_cores():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ImportError, ValueError, OSError):
        pass


def load_profile(profile):
    if not profile:
        return {}
    if isinstance(profile, dict):
        return dict(profile)
    if str(profile) in PRESETS:
        return dict(PRESETS[str(profile)])
    path = Path(profile)
    if not path.is_file():
        raise ValueError(f"no profile file or preset called {profile}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    return data


def pick(profile, names, other):
    for name in names:
        value = profile.get(name)
        if isinstance(value, (list, tuple)):
            value = value[0] if value else None
        if value is None or isinstance(value, bool):
            continue
        try:
            number = float(str(value).strip())
        except ValueError:
            continue
        if number > 0:
            return number
    return other


def switch(profile, *names):
    for name in names:
        value = profile.get(name)
        if isinstance(value, (list, tuple)):
            value = value[0] if value else None
        if value is not None:
            return str(value).strip().lower() in ("1", "true", "yes", "on")
    return False


def run(command):
    process = subprocess.Popen([str(part) for part in command], stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def finish(timeout=600):
        try:
            out, err = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            return {"ok": False, "error": f"{Path(command[0]).name} took longer than {timeout} s"}
        try:
            return json.loads(out)
        except ValueError:
            return {"ok": False, "error": f"{Path(command[0]).name} exited with {process.returncode}: {err.decode(errors='replace')[-500:]}"}
    return finish


def grade_gcode(stl_path, gcode_path, profile=None, bed="350x350x350", work_dir=None, supports=None, build_plate_only=None):
    quiet_cores()
    settings = load_profile(profile)
    with LOCK:
        tools = builder.build()
    begun = time.perf_counter()
    density = pick(settings, ("filament_density", "material_density"), 1.24)
    diameter = pick(settings, ("filament_diameter", "material_diameter"), 1.75)
    only = switch(settings, "support_on_build_plate_only", "support_material_buildplate_only") if build_plate_only is None else build_plate_only
    held = switch(settings, "enable_support", "support_material", "support_enable", "supports") if supports is None else supports
    only = only and (held or bool(build_plate_only))
    geometry = [
        tools["oracle_geom"], stl_path, gcode_path, "--json", "--filament", diameter,
        "--line-width", pick(settings, ("line_width", "extrusion_width", "wall_line_width"), 0.45),
        "--layer-height", pick(settings, ("layer_height",), 0.2),
    ]
    if held or only:
        geometry.append("--supports")
    if only:
        geometry.append("--support-build-plate-only")
    motion = [
        tools["oracle_vm"], gcode_path, "--json", "--bed", bed, "--filament", diameter,
        "--nozzle-max", pick(settings, ("nozzle_max",), 300), "--bed-max", pick(settings, ("bed_max",), 130),
    ]
    finish = [run(geometry), run(motion)]
    geom, vm = finish[0](), finish[1]()
    elapsed = (time.perf_counter() - begun) * 1000

    errors = [part.get("error", "failed") for part in (geom, vm) if not part.get("ok")]
    gm, vmm = geom.get("metrics", {}), vm.get("metrics", {})
    categories = {name: {"passed": True, "major": 0, "minor": 0, "metrics": {key: gm[key] for key in METRICS.get(name, ()) if key in gm}, "faults": []} for name in CATEGORIES}
    categories["firmware_motion"]["metrics"] = vmm
    score = 100.0
    for fault in geom.get("faults", []) + vm.get("faults", []):
        box = categories[fault["category"]]
        severity = fault["severity"]
        box["faults"].append({key: value for key, value in fault.items() if key != "category"})
        box[severity] += 1
        score -= COST["critical" if severity == "major" and fault["class"] in CRITICAL else severity]
    for box in categories.values():
        box["passed"] = box["major"] == 0
    score = 0.0 if errors else round(max(0.0, score), 1)
    majors, minors = (sum(box[key] for box in categories.values()) for key in ("major", "minor"))
    volume = vmm.get("extruded_mm3", 0)
    report = {
        "ok": not errors,
        "score": score,
        "grade": next(letter for floor, letter in GRADES if score >= floor),
        "passed": not errors and majors == 0,
        "categories": categories,
        "summary": {
            "major_faults": majors,
            "minor_faults": minors,
            "layer_count": gm.get("layer_count", 0),
            "height_mm": gm.get("height_mm", 0),
            "stl_height_mm": gm.get("stl_height_mm", 0),
            "dim_error_mm": gm.get("dim_error_mm", 0),
            "layer_iou": gm.get("layer_iou", 0),
            "volume_ratio": gm.get("volume_ratio", 0),
            "extruded_mm3": volume,
            "filament_mm": vmm.get("filament_mm", 0),
            "filament_g": round(volume * density / 1000, 3),
            "gcode_lines": vmm.get("gcode_lines", 0),
            "gcode_bytes": vmm.get("gcode_bytes", 0),
        },
        "oracle_wall_ms": round(elapsed, 1),
    }
    if errors:
        report["error"] = "; ".join(errors)
    if work_dir:
        folder = Path(work_dir)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{Path(gcode_path).stem}.oracle.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stl", required=True)
    parser.add_argument("--gcode", required=True)
    parser.add_argument("--profile")
    parser.add_argument("--bed", default="350x350x350")
    parser.add_argument("--supports", action="store_true", default=None)
    parser.add_argument("--support-build-plate-only", action="store_true", default=None)
    parser.add_argument("--work-dir")
    args = parser.parse_args()
    try:
        report = grade_gcode(args.stl, args.gcode, args.profile, args.bed, args.work_dir, args.supports, args.support_build_plate_only)
    except (RuntimeError, OSError, ValueError) as error:
        print(json.dumps({"ok": False, "score": 0.0, "grade": "F", "passed": False, "error": str(error)}, indent=2))
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
