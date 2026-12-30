from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import platform
import shutil
import signal
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import planner, registry, schema, suites
from .registry import AdapterError, no_core

ROOT = registry.ROOT
ORACLE = ROOT / "oracle"
LINUX = sys.platform.startswith("linux")
WINDOWS = os.name == "nt"


class OracleMissing(RuntimeError):
    pass


def cpus():
    try:
        return sorted(os.sched_getaffinity(0))
    except AttributeError:
        return list(range(os.cpu_count() or 1))


def cores(count):
    first, second, seen = [], [], set()
    for cpu in cpus():
        try:
            key = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list").read_text()
        except OSError:
            key = str(cpu)
        (second if key in seen else first).append(cpu)
        seen.add(key)
    return [*first, *second][:count]


def default_threads():
    return min(len(cpus()), 16)


def status_fields(pid):
    values = {}
    try:
        with open(f"/proc/{pid}/status", encoding="ascii", errors="replace") as file:
            for line in file:
                key, _, value = line.partition(":")
                if key in ("VmHWM", "VmPeak", "VmRSS"):
                    values[key] = int(value.split()[0]) * 1024
                elif key == "Threads":
                    values[key] = int(value)
    except (OSError, ValueError, IndexError):
        pass
    return values


def children(pid):
    found = []
    try:
        for task in os.listdir(f"/proc/{pid}/task"):
            with open(f"/proc/{pid}/task/{task}/children", encoding="ascii") as file:
                found += [int(word) for word in file.read().split()]
    except (OSError, ValueError):
        pass
    return found


class Poller(threading.Thread):
    def __init__(self, pid):
        super().__init__(daemon=True)
        self.pid = pid
        self.done = threading.Event()
        self.rss = self.virtual = self.threads = 0

    def run(self):
        began = time.monotonic()
        while not self.done.is_set():
            waiting, threads = [self.pid], 0
            while waiting:
                pid = waiting.pop()
                values = status_fields(pid)
                self.rss = max(self.rss, values.get("VmHWM", 0))
                self.virtual = max(self.virtual, values.get("VmPeak", 0))
                threads += values.get("Threads", 0) if values.get("VmHWM") else 0
                waiting += children(pid)
            self.threads = max(self.threads, threads)
            self.done.wait(0.001 if time.monotonic() - began < 0.5 else 0.01)


def probe_rss(args, env, cwd, timeout):
    libc = ctypes.CDLL(None)
    if libc.prctl(36, 1, 0, 0, 0):
        return None
    pid = None
    try:
        shell = subprocess.run(["sh", "-c", 'ulimit -c 0; "$@" >/dev/null 2>&1 & echo $!', "sh", *args], env=env, cwd=cwd,
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=10, preexec_fn=no_core)
        pid = int(shell.stdout)
        limit = time.monotonic() + timeout
        while time.monotonic() < limit:
            done, status, usage = os.wait4(pid, os.WNOHANG)
            if done:
                pid = None
                return usage.ru_maxrss * 1024 if not status else None
            time.sleep(0.002)
        return None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    finally:
        if pid:
            try:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            except OSError:
                pass
        libc.prctl(36, 0, 0, 0, 0)


def measure_posix(args, env, cwd, log, timeout, affinity):
    def before():
        no_core()
        if affinity and LINUX:
            os.sched_setaffinity(0, affinity)

    floor = status_fields("self").get("VmRSS", 0) + (2 << 20)
    start = time.perf_counter_ns()
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env, cwd=cwd,
                               start_new_session=True, preexec_fn=before)
    expired = threading.Event()

    def stop():
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def expire():
        expired.set()
        stop()

    timer = threading.Timer(timeout, expire)
    timer.daemon = True
    timer.start()
    poller = Poller(process.pid) if LINUX else None
    if poller:
        poller.start()
    try:
        _, status, usage = os.wait4(process.pid, 0)
        wall = time.perf_counter_ns() - start
        process.returncode = os.waitstatus_to_exitcode(status)
    except BaseException:
        stop()
        process.wait()
        raise
    finally:
        timer.cancel()
        if poller:
            poller.done.set()
            poller.join()
    stop()
    peak = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    source = "ru_maxrss"
    if poller and peak <= floor:
        probe = probe_rss(args, env, cwd, 10) if wall < 1e9 and not process.returncode else None
        if probe:
            peak, source = max(probe, poller.rss), "probe"
        elif poller.rss:
            peak, source = poller.rss, "vmhwm"
        else:
            source = "upper_bound"
    elif poller:
        peak = max(peak, poller.rss)
    return {
        "exit_code": process.returncode, "timed_out": expired.is_set(), "wall_ms": wall / 1e6,
        "cpu_ms": (usage.ru_utime + usage.ru_stime) * 1000, "peak_rss_bytes": peak, "rss_source": source,
        "peak_virtual_bytes": poller.virtual or None if poller else None,
        "threads_observed": poller.threads or None if poller else None,
    }


def measure_windows(args, env, cwd, log, timeout, affinity):
    from ctypes import wintypes

    class Accounting(ctypes.Structure):
        _fields_ = [("user", ctypes.c_int64), ("kernel", ctypes.c_int64), ("period_user", ctypes.c_int64),
                    ("period_kernel", ctypes.c_int64), ("faults", wintypes.DWORD), ("processes", wintypes.DWORD),
                    ("active", wintypes.DWORD), ("terminated", wintypes.DWORD)]

    class Memory(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    *((name, ctypes.c_size_t) for name in (
                        "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                        "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage"))]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    kernel.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
    kernel.SetErrorMode(0x8003)
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    process = None
    try:
        start = time.perf_counter_ns()
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env, cwd=cwd, creationflags=0x4)
        handle = int(process._handle)
        if not kernel.AssignProcessToJobObject(job, handle):
            raise ctypes.WinError(ctypes.get_last_error())
        if affinity and max(affinity) < 64:
            kernel.SetProcessAffinityMask(handle, sum(1 << cpu for cpu in affinity))
        ntdll.NtResumeProcess(handle)
        expired = False
        try:
            process.wait(timeout)
        except subprocess.TimeoutExpired:
            expired = True
        wall = time.perf_counter_ns() - start
        usage, memory = Accounting(), Memory(cb=ctypes.sizeof(Memory))
        kernel.QueryInformationJobObject(job, 1, ctypes.byref(usage), ctypes.sizeof(usage), None)
        kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.cb)
    finally:
        kernel.TerminateJobObject(job, 1)
        if process:
            process.kill()
            process.wait()
        kernel.CloseHandle(job)
    return {
        "exit_code": process.returncode, "timed_out": expired, "wall_ms": wall / 1e6,
        "cpu_ms": (usage.user + usage.kernel) / 1e4, "peak_rss_bytes": memory.PeakWorkingSetSize or None,
        "rss_source": "PeakWorkingSetSize", "peak_virtual_bytes": memory.PeakPagefileUsage or None,
        "threads_observed": None,
    }


measure = measure_windows if WINDOWS else measure_posix


def normalized_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for line in file:
            code = line.partition(b";")[0].strip()
            if code:
                digest.update(code + b"\n")
    return digest.hexdigest()


def tail(path, size=1200):
    try:
        return Path(path).read_bytes()[-size * 2:].decode("utf-8", "replace").strip()[-size:]
    except OSError:
        return ""


def machine():
    model = platform.processor()
    memory = None
    try:
        if LINUX:
            lines = Path("/proc/cpuinfo").read_text().splitlines()
            model = next((line.split(":", 1)[1].strip() for line in lines if line.startswith("model name")), model)
            memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        elif sys.platform == "darwin":
            read = lambda key: subprocess.run(["sysctl", "-n", key], stdout=subprocess.PIPE, text=True).stdout.strip()
            model, memory = read("machdep.cpu.brand_string"), int(read("hw.memsize"))
    except (OSError, ValueError):
        pass
    return {"os": platform.platform(terse=True), "cpu": model, "cpu_count": os.cpu_count(), "memory_bytes": memory}


def oracle_ready():
    script = ORACLE / "grade.py"
    if not script.is_file():
        raise OracleMissing("oracle/grade.py is missing, use --no-oracle to run without it")
    binary = ORACLE / "bin" / ("oracle_geom.exe" if WINDOWS else "oracle_geom")
    if not binary.is_file() and (ORACLE / "build.py").is_file():
        done = subprocess.run([sys.executable, str(ORACLE / "build.py")], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
        if done.returncode or not binary.is_file():
            raise OracleMissing(f"oracle/build.py failed: {done.stdout.decode('utf-8', 'replace').strip()[-1200:]}")
    return script


def grade(script, stl, gcode, profile, timeout=900):
    try:
        return registry.run_json([sys.executable, script, "--stl", stl, "--gcode", gcode, "--profile", profile,
                                  "--bed", schema.bed_text()], timeout)
    except AdapterError as error:
        return {"ok": False, "error": str(error)}


class RunFailed(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def median(values):
    values = [value for value in values if value is not None]
    return statistics.median(values) if values else None


def peak(runs, key):
    return max((run[key] for run in runs if run.get(key)), default=None)


class Runner:
    def __init__(self, work, out, suite, modes=("1t", "mt"), repeats=None, timeout=900, threads=None,
                 oracle=True, keep=False, install=False, browser=False, say=print):
        self.work, self.out = Path(work).resolve(), Path(out).resolve()
        self.suite, self.modes = suite, modes
        self.repeats = repeats or suites.REPEATS[suite]
        self.timeout = timeout
        self.threads = threads or default_threads()
        self.keep, self.install, self.browser, self.say = keep, install, browser, say
        self.out.mkdir(parents=True, exist_ok=True)
        self.oracle = oracle_ready() if oracle else None
        self.machine = machine()
        self.found = {}
        self.models = {}

    def append(self, name, row):
        with (self.out / name).open("a", encoding="utf-8") as file:
            file.write(json.dumps(row) + "\n")
            file.flush()
            os.fsync(file.fileno())

    def available(self, adapter):
        if adapter.name not in self.found:
            found = adapter.detect(self.work)
            if not found["available"] and self.install:
                self.say(f"installing {adapter.name}")
                try:
                    done = adapter.install(self.work)
                    found = adapter.detect(self.work) if done["ok"] else {**found, "detail": done.get("detail") or done.get("error") or "install failed"}
                except AdapterError as error:
                    found["detail"] = str(error)
            self.found[adapter.name] = found
        return self.found[adapter.name]

    def model(self, name):
        if name not in self.models:
            self.models[name] = suites.prepare(name, self.work)
        return self.models[name]

    def environment(self, adapter):
        env = {**os.environ, "SLICERBENCH_WORK": str(self.work)}
        if adapter.kind == "native" and not WINDOWS:
            home = self.work / "home" / adapter.name
            home.mkdir(parents=True, exist_ok=True)
            env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_CACHE_HOME=str(home / ".cache"),
                       XDG_DATA_HOME=str(home / ".local/share"))
        return env

    def launch(self, args, env, cwd, folder, label, threads):
        log = folder / f"{label}.log"
        with log.open("wb") as file:
            result = measure([str(arg) for arg in args], env, cwd, file, self.timeout, cores(threads))
        return result, log

    def fail(self, status, message, log, label):
        kept = self.out / "logs" / f"{log.parent.parent.name}__{log.parent.name}__{label}.log"
        kept.parent.mkdir(exist_ok=True)
        shutil.copyfile(log, kept)
        raise RunFailed(status, f"{label}: {message}")

    def native(self, adapter, case, model, profile, folder, label, threads):
        gcode = folder / f"{label}.gcode"
        plan = adapter.command(self.work, model, gcode, profile, threads)
        output = Path(plan["output_path"])
        output.unlink(missing_ok=True)
        env = {**self.environment(adapter), **plan["env"]}
        result, log = self.launch(plan["cmd"], env, plan.get("cwd") or folder, folder, label, threads)
        if result["timed_out"]:
            self.fail(schema.TIMEOUT, f"stopped after {self.timeout:g} s", log, label)
        if result["exit_code"] or not output.is_file() or not output.stat().st_size:
            reason = f"exit code {result['exit_code']}" if result["exit_code"] else "no G-code written"
            self.fail(schema.ERROR, f"{reason}: {tail(log)}".rstrip(": "), log, label)
        if output != gcode:
            os.replace(output, gcode)
        result.update(
            threads=threads, threads_supported=plan.get("threads_supported"), gcode_bytes=gcode.stat().st_size,
            gcode_sha256=normalized_sha256(gcode), version=plan.get("version"), binary_size_bytes=plan.get("binary_size_bytes"))
        self.append("runs.jsonl", {"slicer": adapter.name, "case": case.name, "run": label, **result})
        return result, gcode

    def run_native(self, adapter, case, model, profile, folder, row):
        single, multi, primary = [], [], None
        if "1t" in self.modes:
            shutil.rmtree(self.work / "home" / adapter.name, ignore_errors=True)
            for index in range(self.repeats + 1):
                label = f"1t_{index}" if index else "cold"
                result, gcode = self.native(adapter, case, model, profile, folder, label, 1)
                if primary:
                    primary.unlink()
                primary = gcode
                single.append(result)
            warm = single[1:]
            row.update(
                cold_1t_ms=single[0]["wall_ms"], warm_1t_ms=median(r["wall_ms"] for r in warm),
                warm_1t_runs_ms=[r["wall_ms"] for r in warm], cpu_1t_ms=median(r["cpu_ms"] for r in warm),
                peak_rss_1t_bytes=peak(single, "peak_rss_bytes"), peak_virtual_1t_bytes=peak(single, "peak_virtual_bytes"),
                threads_observed_1t=peak(single, "threads_observed"), gcode_sha256_1t=single[-1]["gcode_sha256"],
                determinism_repeat_match=len({r["gcode_sha256"] for r in single}) == 1,
                threads_supported=single[-1]["threads_supported"])
        if "mt" in self.modes and adapter.threads and self.threads > 1:
            for index in range(self.repeats):
                result, gcode = self.native(adapter, case, model, profile, folder, f"mt_{index + 1}", self.threads)
                if primary:
                    gcode.unlink()
                else:
                    primary = gcode
                multi.append(result)
            row.update(
                mt_ms=median(r["wall_ms"] for r in multi), mt_runs_ms=[r["wall_ms"] for r in multi], mt_threads=self.threads,
                cpu_mt_ms=median(r["cpu_ms"] for r in multi), peak_rss_mt_bytes=peak(multi, "peak_rss_bytes"),
                peak_virtual_mt_bytes=peak(multi, "peak_virtual_bytes"), threads_observed_mt=peak(multi, "threads_observed"),
                gcode_sha256_mt=multi[-1]["gcode_sha256"])
        runs = single + multi
        if runs:
            row.update(version=runs[-1]["version"] or row["version"],
                       binary_size_bytes=runs[-1]["binary_size_bytes"] or row["binary_size_bytes"],
                       gcode_bytes=primary.stat().st_size)
        return primary

    def wasm(self, adapter, case, model, profile, folder, label, threads):
        gcode = folder / f"{label}.gcode"
        browser = self.browser and "browser" in adapter.runtime
        args = [registry.find_node(), registry.WASM_HOST, "bench", adapter.entry, "--work-dir", self.work, "--model", model,
                "--output", gcode, "--profile", profile, "--threads", threads, "--warmups", 1, "--repeats", self.repeats,
                *(["--browser"] if browser else [])]
        result, log = self.launch(args, self.environment(adapter), None, folder, label, threads)
        if result["timed_out"]:
            self.fail(schema.TIMEOUT, f"stopped after {self.timeout:g} s", log, label)
        try:
            host = registry.last_json(log.read_text(encoding="utf-8", errors="replace"))
        except ValueError:
            self.fail(schema.ERROR, f"exit code {result['exit_code']}: {tail(log)}", log, label)
        if host.get("status") != schema.OK or not gcode.is_file():
            self.fail(schema.ERROR, str(host.get("error") or "no G-code written")[-1200:], log, label)
        result.update(host)
        if host["runtime"] == "browser":
            result["peak_virtual_bytes"] = None
        result.update(threads=threads, gcode_sha256=normalized_sha256(gcode))
        self.append("runs.jsonl", {"slicer": adapter.name, "case": case.name, "run": label, **result})
        return result, gcode

    def run_wasm(self, adapter, case, model, profile, folder, row):
        primary = last = None
        plans = [("1t", 1)] if "1t" in self.modes else []
        if "mt" in self.modes and adapter.threads and self.threads > 1:
            plans.append(("mt", self.threads))
        for mode, threads in plans:
            last, gcode = self.wasm(adapter, case, model, profile, folder, mode, threads)
            row.update({
                f"peak_rss_{mode}_bytes": last["peak_rss_bytes"], f"wasm_peak_{mode}_bytes": last.get("wasm_peak_bytes"),
                f"threads_observed_{mode}": last["threads_observed"], f"gcode_sha256_{mode}": last["gcode_sha256"],
                f"time_to_preview_{mode}_ms": last["time_to_preview_ms"], f"cold_init_{mode}_ms": last["cold_init_ms"],
                f"cold_slice_{mode}_ms": last["cold_slice_ms"]})
            if mode == "1t":
                row.update(cold_1t_ms=last["time_to_preview_ms"], warm_1t_ms=last["warm_slice_ms"],
                           warm_1t_runs_ms=last.get("warm_runs_ms"), determinism_repeat_match=last.get("determinism_repeat_match"))
            else:
                row.update(cold_mt_ms=last["time_to_preview_ms"], mt_ms=last["warm_slice_ms"],
                           mt_runs_ms=last.get("warm_runs_ms"), mt_threads=threads)
            if primary:
                gcode.unlink()
            else:
                primary = gcode
        if last:
            row.update(version=last.get("version") or row["version"], bundle_bytes=last.get("bundle_bytes"),
                       binary_size_bytes=last.get("bundle_bytes") or row["binary_size_bytes"],
                       runtime=last.get("runtime", "node"), runtime_fallback=last.get("fallback_reason"),
                       gcode_bytes=primary.stat().st_size)
        return primary

    def run(self, adapter, case):
        row = {
            "schema_version": schema.SCHEMA_VERSION, "slicer": adapter.name, "display_name": adapter.display_name,
            "kind": adapter.kind, "language": adapter.language, "version": adapter.version,
            "platform": "wasm" if adapter.kind == "wasm" else registry.current_platform(), "host": registry.current_platform(),
            **self.machine, "suite": self.suite, "case": case.name, "title": case.title, "model": case.model,
            "profile": case.profile, "support_mode": schema.PROFILES.get(case.profile, {}).get("support_mode", "off"),
            "modes": list(self.modes), "repeats": self.repeats, "status": schema.OK, "error": None,
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "binary_size_bytes": None,
        }
        folder = self.work / "runs" / adapter.name / case.name
        try:
            if not adapter.supports(case.profile):
                raise RunFailed(schema.UNSUPPORTED, f"no {case.profile} profile")
            found = self.available(adapter)
            if not found["available"]:
                raise RunFailed(schema.UNAVAILABLE, found.get("detail") or "not installed")
            row.update(version=found["version"], binary_size_bytes=found.get("binary_size_bytes"))
            model, facts = self.model(case.model)
            row.update(facts)
            profile = schema.write_profile(case.profile, self.work / "profiles")
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            run = self.run_wasm if adapter.kind == "wasm" else self.run_native
            primary = run(adapter, case, model, profile, folder, row)
            if not primary:
                raise RunFailed(schema.UNSUPPORTED, "no run for the requested modes")
            if row.get("gcode_sha256_1t") and row.get("gcode_sha256_mt"):
                row["determinism_1t_mt_match"] = row["gcode_sha256_1t"] == row["gcode_sha256_mt"]
            if row.get("warm_1t_ms") and row.get("mt_ms"):
                row["mt_speedup"] = row["warm_1t_ms"] / row["mt_ms"]
            row["planner"] = planner.plan(primary)
            if self.oracle:
                row["oracle"] = grade(self.oracle, model, primary, profile)
                row.update(oracle_score=row["oracle"].get("score"), oracle_grade=row["oracle"].get("grade"),
                           oracle_passed=row["oracle"].get("passed"))
            if self.keep:
                target = self.out / "gcode" / f"{adapter.name}__{case.name}.gcode"
                target.parent.mkdir(exist_ok=True)
                shutil.move(str(primary), target)
                row["gcode_path"] = str(target.relative_to(self.out))
        except RunFailed as error:
            row.update(status=error.status, error=str(error))
        except (AdapterError, OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
            row.update(status=schema.ERROR, error=f"{type(error).__name__}: {error}")
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        self.append("results.jsonl", {key: round(value, 4) if isinstance(value, float) and math.isfinite(value) else value
                                      for key, value in row.items()})
        return row


def short(row):
    if row["status"] != schema.OK:
        return f"{row['status']}: {(row['error'] or '').splitlines()[0][:160] if row['error'] else ''}"
    parts = []
    for key, label in (("cold_1t_ms", "cold"), ("warm_1t_ms", "warm"), ("mt_ms", "mt")):
        if row.get(key) is not None:
            parts.append(f"{label} {row[key]:.1f} ms")
    memory = max(row.get("peak_rss_1t_bytes") or 0, row.get("peak_rss_mt_bytes") or 0)
    if memory:
        parts.append(f"{memory / 1048576:.0f} MB")
    if "oracle" in row:
        parts.append(f"oracle {row['oracle_grade']} {row['oracle_score']}" if row["oracle"].get("ok") else "oracle failed")
    if row.get("determinism_1t_mt_match") is False:
        parts.append("1t and mt differ")
    return ", ".join(parts)
