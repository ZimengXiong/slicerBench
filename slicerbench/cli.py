from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path

from . import planner, registry, report, runner, schema, site_export, suites

RUNNERS = {"linux-x64": "ubuntu-24.04", "macos-arm64": "macos-15", "windows-x64": "windows-2025", "wasm": "ubuntu-24.04"}


def work_dir(args):
    path = Path(args.work_dir or os.environ.get("SLICERBENCH_WORK") or registry.ROOT / "work").resolve()
    path.mkdir(parents=True, exist_ok=True)
    os.environ["SLICERBENCH_WORK"] = str(path)
    return path


def say(text):
    print(text, flush=True)


def size(value):
    return f"{value / 1048576:.1f} MB" if value else "-"


def targets(platform):
    if platform == "all":
        return list(schema.PLATFORMS)
    return [platform] if platform else [registry.current_platform(), "wasm"]


def here(adapters, platforms):
    return [adapter for adapter in adapters.values() if any(adapter.runs_on(p) for p in platforms)]


def list_command(args):
    adapters = registry.discover()
    chosen = here(adapters, targets(args.platform))
    local = {registry.current_platform(), "wasm"}
    testable = [adapter for adapter in chosen if any(adapter.runs_on(p) for p in local)]
    found = registry.detect_all(testable, work_dir(args))
    rows = []
    for adapter in chosen:
        state = found.get(adapter.name) or {"available": False, "version": adapter.version, "detail": "not for this machine"}
        rows.append({
            "name": adapter.name, "display_name": adapter.display_name, "kind": adapter.kind, "language": adapter.language,
            "platforms": adapter.platforms, "capabilities": adapter.capabilities, "available": state["available"],
            "version": state["version"], "binary": state.get("binary") or None,
            "binary_size_bytes": state.get("binary_size_bytes") or None, "detail": state.get("detail") or ""})
    if args.json:
        say(json.dumps(rows, indent=2))
        return 0
    if not rows:
        say("No slicers found in slicers/.")
        return 0
    lines = [("name", "kind", "available", "version", "size", "detail")]
    lines += [(r["name"], r["kind"], "yes" if r["available"] else "no", r["version"] or "-", size(r["binary_size_bytes"]),
               " ".join(r["detail"].split())[:80]) for r in rows]
    widths = [max(len(line[i]) for line in lines) for i in range(len(lines[0]))]
    for line in lines:
        say("  ".join(cell.ljust(width) for cell, width in zip(line, widths)).rstrip())
    return 0


def install_command(args):
    work = work_dir(args)
    adapters = registry.discover()
    if args.slicers == "all":
        chosen = here(adapters, [registry.current_platform(), "wasm"])
    else:
        chosen = registry.named(adapters, args.slicers)
    failed = 0
    for adapter in chosen:
        try:
            result = adapter.install(work)
        except registry.AdapterError as error:
            result = {"ok": False, "detail": str(error)}
        failed += not result["ok"]
        if result["ok"]:
            say(f"{adapter.name}: {result.get('version') or adapter.version}, {size(result.get('binary_size_bytes') or result.get('bundle_bytes'))}")
        else:
            say(f"{adapter.name}: failed: {result.get('detail') or result.get('error') or 'no reason given'}")
    return 1 if failed else 0


def run_command(args):
    work = work_dir(args)
    adapters = registry.discover()
    cases = suites.select(args.suite, args.cases)
    modes = tuple(dict.fromkeys(mode.strip() for mode in args.modes.split(",") if mode.strip()))
    if not modes or set(modes) - {"1t", "mt"}:
        raise ValueError("--modes takes 1t, mt or both")
    if args.slicers in ("auto", "all"):
        chosen = here(adapters, ["wasm"] if args.suite == "wasm" else [registry.current_platform(), "wasm"])
        if args.slicers == "auto":
            found = registry.detect_all(chosen, work)
            chosen = [adapter for adapter in chosen if found[adapter.name]["available"]]
    else:
        chosen = registry.named(adapters, args.slicers)
        wrong = [a.name for a in chosen if a.kind != "wasm" and not a.runs_on(registry.current_platform())]
        if wrong:
            raise registry.AdapterError(f"not for {registry.current_platform()}: {', '.join(wrong)}")
    if not chosen:
        raise registry.AdapterError("no slicers to run, try list or install")
    out = Path(args.out_dir) if args.out_dir else work / "results" / time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    bench = runner.Runner(work, out, args.suite, modes, args.repeats, args.timeout, args.threads, not args.no_oracle,
                          args.keep_gcode, args.install_missing, args.browser, say)
    rows = []
    for case in cases:
        for adapter in chosen:
            row = bench.run(adapter, case)
            rows.append(row)
            say(f"{case.name:<26} {adapter.name:<16} {runner.short(row)}")
    report.build([bench.out / "results.jsonl"], bench.out)
    if args.site_dir:
        bundle_path, n_runs, n_faults = site_export.export_site(
            [bench.out / "results.jsonl"], args.site_dir, work_dir=work, suite_name=args.suite)
        say(f"site: {bundle_path} ({n_runs} runs, {n_faults} faults)")
    say(f"results: {bench.out}")
    good = sum(row["status"] == schema.OK for row in rows)
    broken = [row for row in rows if row["status"] not in (schema.OK, schema.UNSUPPORTED)]
    if broken:
        say(f"{len(broken)} of {len(rows)} failed")
    return 1 if not good or (args.strict and broken) else 0


def oracle_command(args):
    work = work_dir(args)
    settings = schema.load_profile(args.profile)
    path = work / "profiles" / f"oracle-{os.getpid()}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    try:
        result = runner.grade(runner.oracle_ready(), Path(args.stl).resolve(strict=True), Path(args.gcode).resolve(strict=True), path)
    finally:
        path.unlink()
    say(json.dumps({"oracle": result, "planner": planner.plan(args.gcode)}, indent=2))
    return 0 if result.get("ok") and result.get("passed") else 1


def report_command(args):
    written, rows = report.build(args.inputs, args.out_dir, args.charts)
    say(f"{len(rows)} results")
    for path in written:
        say(str(path))
    if args.site_dir:
        work = Path(args.work_dir).resolve() if args.work_dir else None
        bundle_path, n_runs, n_faults = site_export.export_site(
            args.inputs, args.site_dir, work_dir=work, max_faults=args.max_faults)
        say(f"site: {bundle_path} ({n_runs} runs, {n_faults} faults)")
    return 0


def matrix_command(args):
    include = []
    for platform in targets(args.platform):
        if args.suite == "wasm" and platform != "wasm":
            continue
        names = [adapter.name for adapter in here(registry.discover(), [platform])]
        shards = min(args.shards or len(names), len(names))
        for index in range(shards):
            include.append({
                "id": f"{platform}-{index + 1}", "platform": platform, "os": RUNNERS[platform], "suite": args.suite,
                "slicers": ",".join(names[index::shards]), "shard": index + 1, "shards": shards})
    say(json.dumps(include, separators=(",", ":")))
    return 0


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def parser():
    top = argparse.ArgumentParser(prog="bench.py")
    commands = top.add_subparsers(dest="command", required=True)

    def add(name, handler):
        sub = commands.add_parser(name)
        sub.set_defaults(handler=handler)
        return sub

    sub = add("list", list_command)
    sub.add_argument("--platform", choices=[*schema.PLATFORMS, "all"])
    sub.add_argument("--json", action="store_true")
    sub.add_argument("--work-dir")

    sub = add("install", install_command)
    sub.add_argument("--slicers", required=True)
    sub.add_argument("--work-dir")

    sub = add("run", run_command)
    sub.add_argument("--slicers", default="auto")
    sub.add_argument("--suite", choices=list(suites.SUITES), default="smoke")
    sub.add_argument("--cases")
    sub.add_argument("--modes", default="1t,mt")
    sub.add_argument("--repeats", type=positive)
    sub.add_argument("--threads", type=positive)
    sub.add_argument("--timeout", type=float, default=900)
    sub.add_argument("--work-dir")
    sub.add_argument("--out-dir")
    sub.add_argument("--no-oracle", action="store_true")
    sub.add_argument("--keep-gcode", action="store_true")
    sub.add_argument("--install-missing", action="store_true")
    sub.add_argument("--browser", action="store_true")
    sub.add_argument("--strict", action="store_true")
    sub.add_argument("--site-dir")

    sub = add("oracle", oracle_command)
    sub.add_argument("--stl", required=True)
    sub.add_argument("--gcode", required=True)
    sub.add_argument("--profile", default="standard")
    sub.add_argument("--work-dir")

    sub = add("report", report_command)
    sub.add_argument("--inputs", nargs="+", required=True)
    sub.add_argument("--out-dir", required=True)
    sub.add_argument("--charts", action="store_true")
    sub.add_argument("--site-dir")
    sub.add_argument("--work-dir")
    sub.add_argument("--max-faults", type=positive, default=12)

    sub = add("matrix", matrix_command)
    sub.add_argument("--platform", choices=[*schema.PLATFORMS, "all"], default="all")
    sub.add_argument("--suite", choices=list(suites.SUITES), default="ci")
    sub.add_argument("--shards", type=positive)
    return top


def main(argv=None):
    registry.no_core()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    args = parser().parse_args(argv)
    try:
        return args.handler(args)
    except (registry.AdapterError, runner.OracleMissing, OSError, ValueError) as error:
        print(f"bench.py: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
