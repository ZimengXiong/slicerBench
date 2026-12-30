from __future__ import annotations

import csv
import json
import math
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

from .schema import OK, UNSUPPORTED

CHARTS = (
    ("time_1t", "geomean_warm_1t_ms", 1, "Mean slicing time, 1 thread (ms)", True),
    ("time_mt", "geomean_mt_ms", 1, "Mean slicing time, multithreaded (ms)", True),
    ("cold_1t", "geomean_cold_1t_ms", 1, "Mean first run, 1 thread (ms)", True),
    ("memory_1t", "peak_rss_1t_bytes", 1048576, "Peak memory, 1 thread (MB)", True),
    ("memory_mt", "peak_rss_mt_bytes", 1048576, "Peak memory, multithreaded (MB)", True),
    ("oracle", "mean_oracle_score", 1, "Mean G-code check score", False),
)


def files(inputs):
    found = []
    for value in inputs:
        path = Path(value)
        if path.is_dir():
            found += sorted(path.rglob("results.jsonl"))
        elif path.is_file():
            found.append(path)
        else:
            raise FileNotFoundError(f"{path} does not exist")
    return list(dict.fromkeys(path.resolve() for path in found))


def read(paths):
    rows, bad = {}, 0
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                key = tuple(row.get(name) for name in ("platform", "host", "slicer", "version", "case", "profile", "runtime"))
                key += (row["status"] == OK,)
            except (ValueError, KeyError, TypeError, AttributeError):
                bad += 1
                continue
            if key not in rows or (row.get("started_at") or "") >= (rows[key].get("started_at") or ""):
                rows[key] = row
    good = {key_of(row) for row in rows.values() if row["status"] == OK}
    kept = [row for row in rows.values() if row["status"] == OK or key_of(row) not in good]
    return sorted(kept, key=lambda r: (group(r), r["case"], r["slicer"])), bad


def key_of(row):
    return group(row), row["slicer"], row["case"]


def group(row):
    platform, host = row.get("platform") or "unknown", row.get("host")
    return f"{platform} on {host}" if platform == "wasm" and host else platform


def flatten(row, prefix=""):
    flat = {}
    for key, value in row.items():
        if isinstance(value, dict):
            flat.update(flatten(value, f"{prefix}{key}."))
        elif isinstance(value, list):
            flat[prefix + key] = json.dumps(value)
        else:
            flat[prefix + key] = value
    return flat


def geomean(values):
    values = [value for value in values if value and value > 0]
    return math.exp(statistics.fmean(math.log(value) for value in values)) if values else None


def summarize(rows):
    result = {}
    for name in sorted({group(row) for row in rows}):
        mine = [row for row in rows if group(row) == name]
        slicers = sorted({row["slicer"] for row in mine})
        done = {slicer: {row["case"]: row for row in mine if row["slicer"] == slicer and row["status"] == OK} for slicer in slicers}
        finished = [set(cases) for cases in done.values() if cases]
        common = sorted(set.intersection(*finished)) if finished else []
        entry = {"cpus": sorted({row["cpu"] for row in mine if row.get("cpu")}), "common_cases": common, "slicers": {}}
        for slicer in slicers:
            own = [row for row in mine if row["slicer"] == slicer]
            shared = [done[slicer][case] for case in common if case in done[slicer]]
            good = list(done[slicer].values())
            scores = [row["oracle_score"] for row in good if row.get("oracle_score") is not None]
            graded = [row for row in good if row.get("oracle_passed") is not None]

            def average(key):
                values = [row.get(key) for row in shared]
                return geomean(values) if values and all(values) else None

            def agreement(key):
                values = [row[key] for row in good if row.get(key) is not None]
                return all(values) if values else None

            entry["slicers"][slicer] = {
                "display_name": own[-1].get("display_name") or slicer, "version": (good or own)[-1].get("version"),
                "kind": own[-1].get("kind"), "binary_size_bytes": (good or own)[-1].get("binary_size_bytes"),
                "cases_ok": len(good), "cases_total": sum(row["status"] != UNSUPPORTED for row in own),
                "statuses": {status: sum(row["status"] == status for row in own) for status in sorted({row["status"] for row in own})},
                "geomean_cold_1t_ms": average("cold_1t_ms"), "geomean_warm_1t_ms": average("warm_1t_ms"),
                "geomean_mt_ms": average("mt_ms"),
                "peak_rss_1t_bytes": max((row.get("peak_rss_1t_bytes") or 0 for row in good), default=0) or None,
                "peak_rss_mt_bytes": max((row.get("peak_rss_mt_bytes") or 0 for row in good), default=0) or None,
                "mean_oracle_score": statistics.fmean(scores) if scores else None,
                "oracle_passed": sum(bool(row["oracle_passed"]) for row in graded), "oracle_graded": len(graded),
                "determinism_1t_mt_match": agreement("determinism_1t_mt_match"),
                "determinism_repeat_match": agreement("determinism_repeat_match"),
            }
        result[name] = entry
    return result


def number(value, scale=1, digits=1):
    return "-" if value is None else f"{value / scale:,.{digits}f}"


def yes(value):
    return "-" if value is None else "yes" if value else "no"


def table(header, rows):
    clean = [[str(cell).replace("|", "\\|").replace("\n", " ") for cell in row] for row in rows]
    rule = [":--"] + ["--:"] * (len(header) - 1)
    return ["| " + " | ".join(row) + " |" for row in (header, rule, *clean)]


def markdown(rows, summary):
    lines = ["# slicerBench results", ""]
    if not rows:
        return "\n".join([*lines, "No results.", ""])
    for name, entry in summary.items():
        lines += [f"## {name}", ""]
        if entry["cpus"]:
            lines += [", ".join(entry["cpus"]), ""]
        common = len(entry["common_cases"])
        lines += [f"Times are geometric means over the {common} case{'s' * (common != 1)} every working slicer finished.", ""]
        order = sorted(entry["slicers"].values(), key=lambda s: (s["geomean_warm_1t_ms"] or s["geomean_mt_ms"] or math.inf, s["display_name"]))
        lines += table(
            ["Slicer", "Version", "Cases", "Cold 1T ms", "Warm 1T ms", "MT ms", "RSS 1T MB", "RSS MT MB", "Oracle score",
             "Oracle passed", "1T = MT", "Repeatable", "Size MB"],
            [[s["display_name"], s["version"] or "-", f"{s['cases_ok']}/{s['cases_total']}", number(s["geomean_cold_1t_ms"]),
              number(s["geomean_warm_1t_ms"]), number(s["geomean_mt_ms"]), number(s["peak_rss_1t_bytes"], 1048576),
              number(s["peak_rss_mt_bytes"], 1048576), number(s["mean_oracle_score"]),
              f"{s['oracle_passed']}/{s['oracle_graded']}" if s["oracle_graded"] else "-", yes(s["determinism_1t_mt_match"]),
              yes(s["determinism_repeat_match"]), number(s["binary_size_bytes"], 1048576)] for s in order])
        lines.append("")
        mine = [row for row in rows if group(row) == name]
        for case in dict.fromkeys(row["case"] for row in mine):
            own = [row for row in mine if row["case"] == case]
            good = sorted((row for row in own if row["status"] == OK), key=lambda r: r.get("warm_1t_ms") or r.get("mt_ms") or math.inf)
            lines += [f"### {own[0].get('title') or case}", ""]
            if good:
                lines += table(
                    ["Slicer", "Cold 1T ms", "Warm 1T ms", "MT ms", "RSS 1T MB", "RSS MT MB", "G-code MB", "Print time min", "Filament g", "Oracle"],
                    [[row.get("display_name") or row["slicer"], number(row.get("cold_1t_ms")), number(row.get("warm_1t_ms")),
                      number(row.get("mt_ms")), number(row.get("peak_rss_1t_bytes"), 1048576), number(row.get("peak_rss_mt_bytes"), 1048576),
                      number(row.get("gcode_bytes"), 1e6, 2), number((row.get("planner") or {}).get("print_time_s"), 60),
                      number((row.get("planner") or {}).get("filament_g"), 1, 2),
                      f"{row.get('oracle_grade') or ''} {number(row['oracle_score'])}".strip() if row.get("oracle_score") is not None else "-"]
                     for row in good])
                lines.append("")
            for row in own:
                if row["status"] != OK:
                    reason = (row.get("error") or "").strip().splitlines() or [""]
                    lines += [f"{row.get('display_name') or row['slicer']}: {row['status']}. {reason[0][:200]}", ""]
    return "\n".join(lines).rstrip() + "\n"


def charts(rows, summary, out):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib is not installed, skipping charts", file=sys.stderr)
        return []
    plt.rcParams.update({
        "font.family": "sans-serif", "font.sans-serif": ["Inter", "Nimbus Sans", "Liberation Sans", "Arial", "Helvetica"],
        "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white", "font.weight": "normal"})
    folder = out / "charts"
    folder.mkdir(exist_ok=True)
    made = []

    def draw(name, title, label, pairs, low=True):
        pairs = sorted((pair for pair in pairs if pair[1] is not None), key=lambda pair: pair[1], reverse=not low)
        if not pairs:
            return
        names, values = zip(*pairs)
        figure, axes = plt.subplots(figsize=(7, 1.3 + 0.32 * len(pairs)), layout="constrained")
        bars = axes.barh(range(len(names)), values, color="tab:blue", height=0.65)
        axes.set_yticks(range(len(names)), names)
        axes.bar_label(bars, [f"{value:,.0f}" if value >= 100 else f"{value:.1f}" for value in values], padding=3)
        axes.invert_yaxis()
        axes.set_xlim(0, (max(values) or 1) * 1.15)
        axes.set_xlabel(label)
        axes.set_title(title)
        made.append(folder / f"{name}.png")
        figure.savefig(made[-1], dpi=300)
        plt.close(figure)

    for name, entry in summary.items():
        prefix = name.replace(" ", "_")
        slicers = list(entry["slicers"].values())
        for key, field, scale, label, low in CHARTS:
            draw(f"{prefix}_{key}", name, label,
                 [(s["display_name"], s[field] / scale if s[field] is not None else None) for s in slicers], low)
        mine = [row for row in rows if group(row) == name and row["status"] == OK]
        for case in dict.fromkeys(row["case"] for row in mine):
            own = [row for row in mine if row["case"] == case]
            draw(f"{prefix}_case_{case}", f"{own[0].get('title') or case}, {name}", "Slicing time, 1 thread (ms)",
                 [(row.get("display_name") or row["slicer"], row.get("warm_1t_ms")) for row in own])
    return made


def build(inputs, out, draw=False):
    paths = files(inputs)
    if not paths:
        raise FileNotFoundError("no results.jsonl found")
    rows, bad = read(paths)
    if bad:
        print(f"skipped {bad} unreadable lines", file=sys.stderr)
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    summary = summarize(rows)
    written = [out / "summary.json", out / "results.csv", out / "REPORT.md"]
    written[0].write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "files": len(paths), "rows": len(rows),
        "platforms": summary, "results": rows}, indent=2) + "\n", encoding="utf-8")
    flat = [flatten(row) for row in rows]
    with written[1].open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(dict.fromkeys(key for row in flat for key in row)))
        writer.writeheader()
        writer.writerows(flat)
    written[2].write_text(markdown(rows, summary), encoding="utf-8")
    return written + (charts(rows, summary, out) if draw else []), rows
