from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLICERS = ROOT / "slicers"
WASM_HOST = Path(__file__).resolve().with_name("wasm_host.mjs")
REQUIRED = ("name", "kind", "platforms", "entry")


class AdapterError(RuntimeError):
    pass


def no_core():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ImportError, ValueError, OSError):
        pass


def current_platform():
    system = {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}.get(platform.system(), platform.system().lower())
    machine = platform.machine().lower()
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64"}.get(machine, machine)
    return f"{system}-{arch}"


def find_node():
    return os.environ.get("SLICERBENCH_NODE") or shutil.which("node")


def last_json(text):
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except ValueError:
        pass
    for line in reversed(text.splitlines()):
        if line.lstrip().startswith("{"):
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                return value
    raise ValueError("no JSON object in output")


def run_json(args, timeout, env=None, cwd=None):
    options = {} if os.name == "nt" else {"preexec_fn": no_core}
    try:
        done = subprocess.run([str(a) for a in args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout, env=env, cwd=cwd, **options)
    except subprocess.TimeoutExpired:
        raise AdapterError(f"no answer after {timeout:g} s: {Path(str(args[1])).name}") from None
    except OSError as error:
        raise AdapterError(str(error)) from None
    text = done.stdout.decode("utf-8", "replace")
    try:
        return last_json(text)
    except ValueError:
        tail = (done.stderr.decode("utf-8", "replace") or text).strip()[-1200:]
        raise AdapterError(f"exit code {done.returncode} without JSON: {tail}") from None


@dataclass
class Adapter:
    name: str
    display_name: str
    kind: str
    platforms: list
    folder: Path
    entry: Path
    language: str = ""
    version: str = ""
    repo: str = ""
    capabilities: dict = field(default_factory=dict)
    installer: Path | None = None
    runtime: list = field(default_factory=list)

    @property
    def threads(self):
        return bool(self.capabilities.get("threads"))

    def supports(self, profile):
        if profile == "supports" and self.capabilities.get("supports") is False:
            return False
        return profile in self.capabilities.get("profiles", ["standard"])

    def runs_on(self, target):
        return target in self.platforms

    def native(self, action, work, *extra, timeout):
        env = {**os.environ, "SLICERBENCH_WORK": str(work)}
        return run_json([sys.executable, self.entry, action, "--work-dir", work, *extra], timeout, env, work)

    def detect(self, work, timeout=120):
        try:
            if self.kind == "wasm":
                node = find_node()
                if not node:
                    raise AdapterError("node is not installed")
                found = run_json([node, WASM_HOST, "detect", self.entry, "--work-dir", work], timeout, cwd=work)
                found.setdefault("binary_size_bytes", found.get("bundle_bytes"))
            else:
                found = self.native("detect", work, timeout=timeout)
        except AdapterError as error:
            found = {"available": False, "detail": str(error)}
        found["available"] = bool(found.get("available"))
        found["version"] = found.get("version") or self.version
        return found

    def install(self, work, timeout=3600):
        if self.kind != "wasm":
            result = self.native("install", work, timeout=timeout)
        elif self.installer:
            env = {**os.environ, "SLICERBENCH_WORK": str(work)}
            result = run_json([sys.executable, self.installer, "--work-dir", work], timeout, env, work)
        else:
            found = self.detect(work)
            result = {"ok": found["available"], **found}
        result["ok"] = bool(result.get("ok"))
        return result

    def command(self, work, model, output, profile, threads, timeout=300):
        plan = self.native("command", work, "--model", model, "--output", output, "--profile", profile,
                           "--threads", threads, timeout=timeout)
        if not plan.get("cmd"):
            raise AdapterError(str(plan.get("error") or plan.get("detail") or "adapter returned no command")[-1200:])
        plan["cmd"] = [str(part) for part in plan["cmd"]]
        plan["env"] = {str(k): str(v) for k, v in (plan.get("env") or {}).items()}
        plan["output_path"] = str(plan.get("output_path") or output)
        return plan


def load(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    missing = [key for key in REQUIRED if not data.get(key)]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")
    if data["kind"] not in ("native", "wasm"):
        raise ValueError(f"unknown kind {data['kind']!r}")
    entry = path.parent / data["entry"]
    if not entry.is_file():
        raise ValueError(f"entry {data['entry']} does not exist")
    return Adapter(
        name=data["name"], display_name=data.get("display_name") or data["name"], kind=data["kind"],
        platforms=list(data["platforms"]), folder=path.parent, entry=entry, language=data.get("language", ""),
        version=str(data.get("version", "")), repo=data.get("repo", ""), capabilities=data.get("capabilities") or {},
        installer=path.parent / data["installer"] if data.get("installer") else None,
        runtime=list(data.get("runtime") or ["node"]) if data["kind"] == "wasm" else [],
    )


def discover(folder=None):
    folder = Path(folder or os.environ.get("SLICERBENCH_SLICERS") or SLICERS).resolve()
    found = {}
    for path in sorted(folder.glob("*/manifest.json")):
        if path.parent.name.startswith("_"):
            continue
        try:
            adapter = load(path)
            if adapter.name in found:
                raise ValueError(f"duplicate name {adapter.name!r}")
            found[adapter.name] = adapter
        except (ValueError, OSError) as error:
            print(f"skipping {path.parent.name}: {error}", file=sys.stderr)
    return found


def detect_all(adapters, work):
    adapters = list(adapters)
    if not adapters:
        return {}
    with ThreadPoolExecutor(min(8, len(adapters))) as pool:
        return dict(zip((a.name for a in adapters), pool.map(lambda a: a.detect(work), adapters)))


def named(adapters, text):
    names = [name.strip() for name in text.split(",") if name.strip()]
    unknown = [name for name in names if name not in adapters]
    if unknown:
        known = ", ".join(adapters) or "none found in slicers/"
        raise AdapterError(f"unknown slicer {', '.join(unknown)} (known: {known})")
    return [adapters[name] for name in dict.fromkeys(names)]
