from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import registry, report, schema, suites

ROOT = Path(__file__).resolve().parents[1]


def load_evidence_module():
    oracle_dir = str(ROOT / "oracle")
    if oracle_dir not in sys.path:
        sys.path.insert(0, oracle_dir)
    import evidence
    return evidence


def support_mode_of(row):
    if row.get("support_mode"):
        return row["support_mode"]
    name = row.get("profile") or "standard"
    if name in schema.PROFILES:
        return schema.PROFILES[name].get("support_mode", "off")
    if "tree" in name:
        return "tree"
    if "support" in name:
        return "normal"
    return "off"


def find_gcode(row, input_dirs):
    rel = row.get("gcode_path")
    if rel:
        for base in input_dirs:
            cand = base / rel
            if cand.is_file():
                return cand
    name = f"{row['slicer']}__{row['case']}.gcode"
    for base in input_dirs:
        cand = base / "gcode" / name
        if cand.is_file():
            return cand
    return None


def pick_reference(case_rows, input_dirs):
    ranked = sorted(
        (r for r in case_rows if r.get("status") == schema.OK and find_gcode(r, input_dirs)),
        key=lambda r: (
            0 if r["slicer"] == "orcaslicer" else 1 if r["slicer"] == "prusaslicer" else 2,
            0 if r.get("oracle_passed") else 1,
            -(r.get("oracle_score") or 0.0),
        ),
    )
    if not ranked:
        return None, None
    return ranked[0]["slicer"], find_gcode(ranked[0], input_dirs)


def pick_parity_ref(case_rows):
    ok_rows = [r for r in case_rows if r.get("status") == schema.OK and (r.get("planner") or {}).get("filament_g")]
    if not ok_rows:
        return None
    for preferred in ("orcaslicer", "prusaslicer", "bambustudio", "pancakeslicer"):
        for r in ok_rows:
            if r["slicer"] == preferred:
                return r
    return ok_rows[0]


def pct_delta(val, ref):
    if val is None or ref is None or ref <= 0:
        return None
    return round((val - ref) / ref * 100.0, 2)


def export_site(inputs, site_data_dir, work_dir=None, suite_name=None, max_faults=12):
    paths = report.files(inputs)
    if not paths:
        raise FileNotFoundError("no results.jsonl found")
    rows, _ = report.read(paths)
    input_dirs = list(dict.fromkeys(p.parent for p in paths))
    out = Path(site_data_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    ev_dir = out / "evidence"
    if ev_dir.exists():
        shutil.rmtree(ev_dir)
    ev_dir.mkdir(parents=True, exist_ok=True)

    adapters = registry.discover()
    hardware = {}
    slicer_map = {}
    case_map = {}

    for row in rows:
        plat = row.get("platform") or "unknown"
        if plat not in hardware and row.get("cpu"):
            hardware[plat] = row["cpu"]
        sname = row["slicer"]
        adapter = adapters.get(sname)
        if sname not in slicer_map:
            slicer_map[sname] = {
                "name": sname,
                "display_name": row.get("display_name") or (adapter.display_name if adapter else sname),
                "kind": row.get("kind") or (adapter.kind if adapter else "native"),
                "language": row.get("language") or (adapter.language if adapter else "cpp"),
                "version": row.get("version") or (adapter.version if adapter else ""),
                "repo": adapter.repo if adapter else "",
                "platforms": sorted({plat}),
                "binary_size_bytes": row.get("binary_size_bytes"),
            }
        else:
            entry = slicer_map[sname]
            if plat not in entry["platforms"]:
                entry["platforms"] = sorted({*entry["platforms"], plat})
            if row.get("binary_size_bytes") and not entry.get("binary_size_bytes"):
                entry["binary_size_bytes"] = row["binary_size_bytes"]
            if row.get("version") and row.get("status") == schema.OK:
                entry["version"] = row["version"]
        cname = row["case"]
        if cname not in case_map:
            case_map[cname] = {
                "id": cname,
                "title": row.get("title") or cname,
                "triangles": row.get("stl_triangles") or 0,
                "support_mode": support_mode_of(row),
                "profile": row.get("profile") or "standard",
            }
        elif row.get("stl_triangles") and not case_map[cname]["triangles"]:
            case_map[cname]["triangles"] = row["stl_triangles"]

    by_case = {}
    for row in rows:
        by_case.setdefault(row["case"], []).append(row)

    evidence_mod = None
    work = Path(work_dir).resolve() if work_dir else None
    all_faults = []
    seen_fault_ids = set()
    precomputed = {}
    for base in input_dirs:
        fpath = base / "faults.jsonl"
        if fpath.is_file():
            for line in fpath.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                key = (rec.get("slicer"), rec.get("case"), rec.get("support_mode", "off"), rec.get("platform"))
                precomputed.setdefault(key, []).append(rec)
                img = rec.get("image")
                if img:
                    src = base / img
                    if src.is_file():
                        dst = out / img
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dst)

    site_runs = []
    for cname, case_rows in by_case.items():
        parity_ref = pick_parity_ref(case_rows)
        ref_fil = (parity_ref.get("planner") or {}).get("filament_g") if parity_ref else None
        ref_time = (parity_ref.get("planner") or {}).get("print_time_s") if parity_ref else None
        ref_slicer, ref_gcode = pick_reference(case_rows, input_dirs)

        for row in case_rows:
            plat = row.get("platform") or "unknown"
            smode = support_mode_of(row)
            planner = row.get("planner") or {}
            oracle = row.get("oracle") or {}
            summary = oracle.get("summary") or {}
            cats = oracle.get("categories") or {}
            cat_scores = {}
            for cat_name, cat_val in cats.items():
                if isinstance(cat_val, dict):
                    cat_scores[cat_name] = {
                        "passed": bool(cat_val.get("passed", True)),
                        "major": int(cat_val.get("major", 0)),
                        "minor": int(cat_val.get("minor", 0)),
                    }
            rss_bytes = max(row.get("peak_rss_1t_bytes") or 0, row.get("peak_rss_mt_bytes") or 0) or None
            wasm_bytes = max(row.get("wasm_peak_1t_bytes") or 0, row.get("wasm_peak_mt_bytes") or 0) or None
            bin_bytes = row.get("binary_size_bytes") or row.get("bundle_bytes")
            fil_g = planner.get("filament_g") if planner.get("filament_g") is not None else summary.get("filament_g")
            ptime_s = planner.get("print_time_s")

            run_fault_ids = []
            pkey = (row["slicer"], cname, smode, plat)
            if pkey in precomputed:
                for rec in precomputed[pkey]:
                    fid = rec["id"]
                    if fid not in seen_fault_ids:
                        seen_fault_ids.add(fid)
                        if rec.get("image") and rec["image"].startswith("evidence/"):
                            rec["image"] = "data/" + rec["image"]
                        all_faults.append(rec)
                    run_fault_ids.append(fid)
            elif oracle.get("ok") and (summary.get("major_faults", 0) or summary.get("minor_faults", 0)):
                cand_gcode = find_gcode(row, input_dirs)
                model_name = row.get("model") or (suites.CASES[cname].model if cname in suites.CASES else None)
                stl_path = None
                if work and model_name:
                    candidate_stl = work / "models" / f"{model_name}.stl"
                    if candidate_stl.is_file():
                        stl_path = candidate_stl
                    elif model_name in suites.SYNTHETIC:
                        stl_path, _ = suites.prepare(model_name, work)
                if cand_gcode and stl_path:
                    if evidence_mod is None:
                        evidence_mod = load_evidence_module()
                    lh = schema.PROFILES.get(row.get("profile") or "standard", {}).get("layer_height", 0.20)
                    use_ref_gcode = ref_gcode if ref_slicer and ref_slicer != row["slicer"] else None
                    use_ref_name = ref_slicer if use_ref_gcode else None
                    records = evidence_mod.generate_fault_evidence(
                        stl_path, cand_gcode, oracle, out, row["slicer"], cname, smode,
                        use_ref_gcode, use_ref_name, lh, max_faults)
                    for rec in records:
                        rec["platform"] = plat
                        if plat != "linux-x64" and plat != "wasm":
                            rec["id"] = f"{rec['id']}__{plat}"
                        if rec.get("image") and rec["image"].startswith("evidence/"):
                            rec["image"] = "data/" + rec["image"]
                        if rec["id"] not in seen_fault_ids:
                            seen_fault_ids.add(rec["id"])
                            all_faults.append(rec)
                        run_fault_ids.append(rec["id"])

            is_wasm = row.get("kind") == "wasm"
            site_runs.append({
                "slicer": row["slicer"],
                "platform": plat,
                "case": cname,
                "support_mode": smode,
                "profile": row.get("profile") or "standard",
                "status": row.get("status") or schema.OK,
                "error": row.get("error"),
                "wall_1t_ms": row.get("warm_1t_ms"),
                "wall_mt_ms": None if is_wasm else row.get("mt_ms"),
                "cold_wall_ms": row.get("cold_1t_ms"),
                "wasm_init_ms": row.get("cold_init_1t_ms") if is_wasm else None,
                "wasm_slice_ms": row.get("warm_1t_ms") if is_wasm else None,
                "time_to_preview_ms": row.get("time_to_preview_1t_ms") if is_wasm else None,
                "peak_rss_mb": round(rss_bytes / 1048576.0, 2) if rss_bytes else None,
                "wasm_peak_mb": round(wasm_bytes / 1048576.0, 2) if wasm_bytes else None,
                "binary_size_mb": round(bin_bytes / 1048576.0, 2) if bin_bytes else None,
                "filament_g": round(fil_g, 3) if fil_g is not None else None,
                "filament_delta_pct": pct_delta(fil_g, ref_fil),
                "planner_print_time_s": round(ptime_s, 1) if ptime_s is not None else None,
                "print_time_delta_pct": pct_delta(ptime_s, ref_time),
                "gcode_lines": summary.get("gcode_lines") or planner.get("gcode_lines"),
                "determinism_1t_mt": row.get("determinism_1t_mt_match"),
                "oracle_score": row.get("oracle_score"),
                "oracle_grade": row.get("oracle_grade"),
                "oracle_passed": row.get("oracle_passed"),
                "major_faults": summary.get("major_faults", 0) if oracle.get("ok") else None,
                "minor_faults": summary.get("minor_faults", 0) if oracle.get("ok") else None,
                "category_scores": cat_scores,
                "fault_ids": run_fault_ids,
            })

    bundle = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "suite": suite_name or (rows[0].get("suite") if rows else "ci"),
        "hardware": hardware,
        "slicers": list(slicer_map.values()),
        "cases": list(case_map.values()),
        "runs": site_runs,
        "faults": all_faults,
    }
    target = out / "benchmark.json"
    target.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
    return target, len(site_runs), len(all_faults)
