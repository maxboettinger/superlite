#!/usr/bin/env python3
"""Parallel probe runner (no agents). Stdlib only, Python >= 3.12.

    probe_run.py --adapter PATH [--root DIR] [--app-type T] [--probes DIR]
                 [--categories deep,numeric,...] [--files a,b | --commit SHA]
                 [--timeout CAP] [--workers N] [--out .superlite/probes/probe-results.json]
                 [--log .superlite/incidents.jsonl] [--raises A,B] [--background]
    probe_run.py [--plan PLAN] --dismiss ID [--reason TEXT]
        --dismiss rules a failure group no defect (ID: a generated test name, a group id of the last results
        file or a probe id): it stores the ruling in <run folder>/probes/dismissed.json, deletes the generated
        test and closes its incident. Later runs list matching groups under results["dismissed"], not in
        "failures": no regression test, no incident, no exit 1.
    probe_run.py --plan PLAN_OR_.superlite_FOLDER [same options]
        --plan fills --root, --adapter, --out and --log from the run folder (explicit options win) and
        reads the Probe entries' `raises=` names; --raises adds names for a hand-written adapter.
        With no adapter and no --adapter it prints `probe_run: no adapter, nothing probed` and exits 0 (#1280); a missing --adapter is exit 2.
        A raised exception whose class (or a base) matches a name is a rejection, like EXPECTED_ERRORS.

Results file (--out, default <root>/.superlite/probes/probe-results.json):
    {"files": [...], "selected_categories": [...], "categories": {cat: {"status", "cached", "probes",
      "files", ...}}, "failures": [group, ...], "stats": {...}, "probes": [probe, ...]}
  probe: id, category, entry (call|run|request|raw), status, file, line, group_id, input_size,
         message (plus detail, size, elapsed, timeout). status is pass | crash | hang | leak |
         wrong-status; also inconsistent (state check failed), skip, error (probe bug), setup-error
         (the plan's `call=` target cannot take the probe's one argument: fix the Probe entry; no
         regression test).
         file and line are the innermost in-repo frame of the failure (null on a pass or when
         none is known); group_id points into "failures"; input_size is the size step reached.
  group (one incident each): group_id, key, category, kind, exc, count, probes, size,
         shrunk_size, file, line, regression_test, incident.

Exit code: 0 all probes passed, 1 at least one failure, 2 usage or adapter error.

How it works
  * Probe generators live in pack/<category>.py; project probes (written by the reviewer from the
    plan's Review Focus) go in a --probes DIR, same format (see pack/_common.py).
  * Workers are persistent subprocesses (one thread of a ThreadPoolExecutor drives each). A worker
    imports the adapter once, runs probes, and keeps one server (started on port 0) for all of its
    server probes. The server is health-checked after every probe and restarted only if it died.
  * A probe that does not answer within its category timeout (call 2 s, run 5 s or 3 x the measured start-up + 1 s
    (at most 60 s), request 10 s; --timeout caps them) is a
    hang: that worker's process tree is killed by PID and the worker is replaced. Only PIDs this
    runner started are ever killed; never by image name.
  * Sized probes step up (e.g. 100, 2000, 10000) and stop at the first failure.
  * Failures are grouped by root cause (kind + exception + innermost in-repo file:line), shrunk by
    bisection (<= 5 s per group), turned into tests/regression/test_probe_<cat>_<n>.py and logged as
    one incident per group. Passing categories log a `verified` entry per file.
  * Passes are cached by (category, file, content hash) in <root>/.superlite/probes/cache.json. The
    hash covers the file, the adapter and the probe sources. Failures are always re-probed.
  * Categories with a `verified` entry (a reviewer's, or this runner's with the same hash) for a
    file are skipped for that file.
"""
from __future__ import annotations

import argparse
import ast
import concurrent.futures as cf
import contextlib
import functools
import hashlib
import importlib.util
import inspect
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import types
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import dismiss  # noqa: E402 | dismissal records, beside this file

IS_WIN = sys.platform == "win32"
NO_ADAPTER = "probe_run: no adapter, nothing probed"  # printed, exit 0, when no adapter exists and none was named (#1280)
SANDBOX_DROP = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_CONFIG_DIR", "SSH_AUTH_SOCK", "SSH_AGENT_PID", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_CONFIG_GLOBAL")  # credential variables the worker and a run= adapter never pass on
ENTRY_TIMEOUT = {"call": 2.0, "run": 5.0, "request": 10.0, "raw": 10.0}
RUN_TIMEOUT_MAX = 60.0
WARM_LIMIT = 60.0
CATEGORY_ORDER = ["deep", "numeric", "encoding", "protocol", "file", "state"]
APP_TYPES = {
    "library": ["deep", "numeric", "encoding", "state"],
    "cli": ["protocol", "encoding", "state", "file"],
    "http": ["protocol", "encoding", "numeric", "state"],
    "web-ui": ["protocol", "encoding"],
    "file-io": ["file", "encoding", "deep"],
    "pipeline": ["numeric", "encoding", "state", "deep"],
    "concurrency": ["state", "protocol"],
    "auth": ["protocol", "state"],
}
APP_ALIASES = {"parser": "library", "evaluator": "library", "server": "http", "service": "http",
               "http-service": "http", "web": "web-ui", "ui": "web-ui", "generator": "file-io",
               "file": "file-io", "data-pipeline": "pipeline"}
TRACE_MARK = "Traceback (most recent call last)"
LEAK_MARKERS = ("root:x:0:0", "for 16-bit app support", "[extensions]")
BENIGN_5XX = {501, 505}
CODE_EXT = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".rb", ".java",
            ".cs", ".php", ".sh"}
SKIP_DIRS = {".git", ".superlite", "tests", "test", "__pycache__", "venv", ".venv", "node_modules",
             "regression", "site-packages", "dist", "build"}
SHRINK_BUDGET = 5.0
FRAME_RE = re.compile(r'File "([^"]+)", line (\d+)')


# ----------------------------------------------------------------------------- helpers
def worker_env(timeout: float) -> dict[str, str]:
    """The probe worker's environment: the caller's without credential variables (#711), plus the probe settings."""
    env = {k: v for k, v in os.environ.items() if k not in SANDBOX_DROP}
    env.update(PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", SUPERLITE_PROBE_TIMEOUT=str(timeout))
    return env


def kill_tree(proc: subprocess.Popen[str]) -> None:
    """Kill the process we started and its descendants, by PID only."""
    pid = proc.pid
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                           timeout=15)
        else:
            import signal
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def load_module(path: Path) -> types.ModuleType:
    name = "_probemod_" + hashlib.md5(str(path).encode()).hexdigest()[:10]
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def probe_modules(extra: Path | None) -> list[Path]:
    mods = [HERE / "pack" / f"{c}.py" for c in CATEGORY_ORDER if (HERE / "pack" / f"{c}.py").exists()]
    if extra and extra.is_dir():
        mods += sorted(p for p in extra.glob("*.py") if not p.name.startswith("_"))
    return mods


def load_catalog(extra: Path | None) -> tuple[list[dict[str, Any]], list[str]]:
    catalog, errors = [], []
    for path in probe_modules(extra):
        try:
            mod = load_module(path)  # first load only
            cat = mod.CATEGORY
            for p in mod.PROBES:
                catalog.append({"id": f"{cat}/{p['name']}", "category": cat, "name": p["name"],
                                "entry": p["entry"], "sizes": p["sizes"] or [None],
                                "module": str(path), "regress": p.get("regress", True),
                                "has_check": p.get("check") is not None})
        except Exception as e:
            errors.append(f"{path.name}: {type(e).__name__}: {e}")
    return catalog, errors


def frames_from_text(text: str) -> list[tuple[str, int]]:
    """Innermost-first frames from a Python traceback, a faulthandler dump or both."""
    if "most recent call first" in text:
        text = text[text.index("most recent call first"):]  # slice
        return [(str(f), int(n)) for f, n in FRAME_RE.findall(text)]
    if TRACE_MARK in text:
        chunk = text[text.rindex(TRACE_MARK):]  # rindex + slice
        return [(str(f), int(n)) for f, n in FRAME_RE.findall(chunk)][::-1]
    return []


def exc_from_text(text: str) -> str:
    for line in reversed([x for x in text.strip().splitlines() if x.strip()]):  # split/filter
        m = re.match(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning)?)\b:?", line)
        if m and not line.startswith((" ", "\t")):
            return str(m.group(1))
    return "Exception"


LATE_DEATH = "server found stopped before the next request probe; restarted"


# ----------------------------------------------------------------------------- worker side
class _WorkerState:
    adapter: Any = None  # the loaded adapter module
    ctx: Any = None
    server_starts = 0
    last_input: Any = None  # repr of the last passing request probe's input
    found_dead = False  # a request probe found the server stopped at its pre-check
    dead_input: Any = None  # last_input as it was then: the step overwrites last_input before it replies
    port: Any = None  # adapter-supplied
    stop: Any = None
    raises: tuple[Any, ...] = ()
    run_kw = False


def _start_server(st: _WorkerState) -> None:
    ad = st.adapter
    r = ad.start_server()
    stop = None
    if isinstance(r, tuple):
        port, stop = r[0], (r[1] if len(r) > 1 else None)
    elif hasattr(r, "server_address"):
        port, stop = r.server_address[1], getattr(r, "shutdown", None)
    else:
        port = int(r)
    st.port, st.stop = port, stop
    st.server_starts += 1
    ad.PORT = port
    os.environ["SUPERLITE_PROBE_PORT"] = str(port)


def _stop_server(st: _WorkerState) -> None:
    if st.stop:
        t = threading.Thread(target=lambda: _safe(st.stop), daemon=True)
        t.start()
        t.join(2)
    st.stop = None


def _safe(fn: Callable[[], object]) -> None:
    try:
        fn()
    except Exception:
        pass


def _healthy(st: _WorkerState) -> bool:
    if hasattr(st.adapter, "health"):
        try:
            return bool(st.adapter.health())
        except Exception:
            return False
    try:
        socket.create_connection(("127.0.0.1", st.port), 1.0).close()
        return True
    except OSError:
        return False


def _raw_request(port: int, data: bytes, timeout: float) -> int:
    with socket.create_connection(("127.0.0.1", port), timeout) as s:
        s.settimeout(timeout)
        try:
            s.sendall(data)
            s.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        buf = b""
        try:
            while len(buf) < 65536:
                chunk = s.recv(4096)  # recv, blocks <=timeout
                if not chunk:
                    break
                buf += chunk  # copy, buf <=64KB
                if b"\r\n" in buf and len(buf) > 12:  # rescan, bounded by 64KB
                    break
        except (ConnectionResetError, ConnectionAbortedError):
            pass
    m = re.match(rb"HTTP/\d\.\d (\d{3})", buf)  # anchored regex
    return int(m.group(1)) if m else 0


def _bad_status(status: int, expect: dict[str, Any] | None) -> str | None:  # k = expected statuses
    if expect and expect.get("status"):
        return None if status in expect["status"] else f"status {status} not in {sorted(expect['status'])}"  # membership; sorted only on mismatch
    if 500 <= status < 600 and status not in BENIGN_5XX:
        return f"status {status}"
    return None


def named_raise(e: BaseException, names: Iterable[str]) -> bool:  # k = names
    """True when a class in e's MRO is named in `names` (bare, qualified or module-dotted)."""
    for c in type(e).__mro__:
        mod = getattr(c, "__module__", "")
        if {c.__name__, c.__qualname__, f"{mod}.{c.__qualname__}"} & set(names):  # set build + intersect
            return True
    return False


def _exec_one(st: _WorkerState, entry: str, item: object, expect: dict[str, Any] | None, timeout: float, first: bool = True) -> tuple[tuple[object, ...] | None, dict[str, Any] | None]:
    """Return (normalized_result, problem|None). problem = dict(status, detail, ...)."""
    ad = st.adapter
    expected = tuple(getattr(ad, "EXPECTED_ERRORS", (ValueError,)))  # k = expected error types
    named = st.raises
    payload: Any = item  # the shape depends on the entry kind
    try:
        if entry in ("request", "raw") and (st.port is None or not _healthy(st)):
            if st.port is not None:
                # first item only: a death between the items of a Seq is this probe's, not the previous one's
                dead = not _healthy(st)
                if first and dead:  # the server died after the previous probe answered
                    st.found_dead, st.dead_input = True, st.last_input
                _stop_server(st)
                _start_server(st)
                if dead and not first:  # an earlier item of this Seq killed it
                    return None, {"status": "crash", "exc": "ServerDied", "frames": [],
                                  "detail": "server stopped during the sequence; restarted"}
            else:
                _start_server(st)
        if entry == "call":
            try:
                r = ad.call(payload)
                res, text = ("ok", repr(r)[:500]), repr(r)
            except expected as e:
                res, text = ("err", type(e).__name__), ""
            except Exception as e:  # a domain error named in the Probe entry's raises= is a rejection
                if not named_raise(e, named):
                    raise
                res, text = ("err", type(e).__name__), ""
        elif entry == "run":
            try:
                rc, out, err = ad.run(*payload, timeout=timeout) if st.run_kw else ad.run(*payload)
            except expected as e:
                return ("err", type(e).__name__), None
            except Exception as e:  # named in raises=
                if not named_raise(e, named):
                    raise
                return ("err", type(e).__name__), None
            out = out.decode("utf-8", "replace") if isinstance(out, bytes) else str(out)
            err = err.decode("utf-8", "replace") if isinstance(err, bytes) else str(err)
            res, text = ("rc", rc, out[:500]), out  # slice 500
            if rc < 0 or rc >= 0xC0000000 or TRACE_MARK in err:
                return res, {"status": "crash", "exc": exc_from_text(err) if TRACE_MARK in err
                             else f"exit {rc}", "detail": err.strip()[-200:] or f"exit code {rc}",
                             "frames": frames_from_text(err)}
        elif entry == "request":
            try:
                status, js = ad.request(*payload)
            except expected as e:
                return ("err", type(e).__name__), None
            except Exception as e:  # named in raises=
                if not named_raise(e, named):
                    raise
                return ("err", type(e).__name__), None
            res, text = ("status", status), "" if js is None else json.dumps(js, default=str)  # json.dumps
            bad = _bad_status(status, expect)
            if bad:
                return res, {"status": "wrong-status", "detail": bad, "http": status}
        else:  # raw
            status = _raw_request(st.port, payload, timeout)  # network I/O
            res, text = ("status", status), ""
            bad = None if status == 0 else _bad_status(status, expect)
            if bad:
                return res, {"status": "wrong-status", "detail": bad, "http": status}
    except BaseException as e:  # noqa: BLE001 - any unexpected exception is a crash
        if isinstance(e, subprocess.TimeoutExpired):  # the adapter's own subprocess timeout is a hang, not a crash
            return None, {"status": "hang", "detail": f"adapter timed out after {e.timeout:g}s", "timeout": timeout,
                          "frames": [(f.filename, f.lineno) for f in traceback.extract_tb(e.__traceback__)][::-1]}
        if getattr(e, "probe_setup_error", False):  # the adapter's own verdict: the plan's entry is wrong, the code under test is not
            return None, {"status": "setup-error", "exc": type(e).__name__, "detail": str(e)[:200], "frames": []}
        frames = [(f.filename, f.lineno) for f in traceback.extract_tb(e.__traceback__)][::-1]
        return None, {"status": "crash", "exc": type(e).__name__, "detail": str(e)[:200],
                      "frames": frames}
    if TRACE_MARK in text:
        return res, {"status": "leak", "detail": "stack trace in output", "leak": "traceback"}
    for mark in LEAK_MARKERS:
        if mark in text:
            return res, {"status": "leak", "detail": f"system file content served ({mark})",
                         "leak": "file-disclosure"}
    return res, None


def _step(st: _WorkerState, msg: dict[str, Any], modules: dict[str, Any]) -> dict[str, Any]:
    import faulthandler  # cached import
    path = msg["module"]
    if path not in modules:
        modules[path] = load_module(Path(path))  # first load per module
    probe = next(p for p in modules[path].PROBES if p["name"] == msg["name"])  # linear scan of module probes per step
    entry, size, timeout = probe["entry"], msg["size"], msg["timeout"]
    out = {"status": "pass", "detail": "", "size": size}
    os.environ["SUPERLITE_PROBE_TIMEOUT"] = str(timeout)
    faulthandler.dump_traceback_later(max(0.2, timeout * 0.8), file=sys.stderr)
    t0 = time.perf_counter()
    inp = None
    try:
        try:
            inp = probe["make"](size, st.ctx)
        except BaseException as e:  # noqa: BLE001
            if type(e).__name__ == "Skip":
                return {"status": "skip", "detail": str(e), "size": size}
            return {"status": "error", "detail": f"make failed: {type(e).__name__}: {e}"[:200],
                    "size": size}
        items = list(inp) if type(inp).__name__ == "Seq" else [inp]
        results: list[Any] = []
        for item in items:
            res, problem = _exec_one(st, entry, item, probe.get("expect"), timeout, first=not results)
            results.append(res)
            if problem:
                out.update(problem)
                break
        else:
            if probe.get("check"):
                try:
                    why = probe["check"](results, st.ctx)
                except BaseException as e:  # noqa: BLE001
                    why = f"check raised {type(e).__name__}: {e}"
                if why:
                    out.update(status="inconsistent", detail=str(why)[:200])
            if out["status"] == "pass":
                out["detail"] = " ".join(str(x) for x in results[-1][:2]) if results and results[-1] else "ok"
                if entry == "request" or entry == "raw":
                    out["detail"] = f"status {results[-1][1]}"
        if entry in ("request", "raw") and st.port is not None:
            if not _healthy(st):
                _stop_server(st)
                _start_server(st)  # restart only on a crash
                if out["status"] == "pass":
                    out.update(status="crash", exc="ServerDied",
                               detail="server stopped responding after this probe; restarted", frames=[])
    finally:
        faulthandler.cancel_dump_traceback_later()
    if out["status"] not in ("pass", "skip") and inp is not None:
        r = repr(inp)
        out["input"] = r if len(r) <= 200_000 else None
    if entry in ("request", "raw"):
        if out["status"] == "pass" and inp is not None:
            r = repr(inp)
            st.last_input = r if len(r) <= 200_000 else None
        else:
            st.last_input = None
    out["elapsed"] = round(time.perf_counter() - t0, 4)
    return out


def _warm(st: _WorkerState, timeout: float) -> dict[str, Any]:
    os.environ["SUPERLITE_PROBE_TIMEOUT"] = str(timeout)
    t0 = time.perf_counter()
    try:
        if st.run_kw:
            st.adapter.run(st.ctx.good_args, st.ctx.good_stdin, timeout=timeout)
        else:
            st.adapter.run(st.ctx.good_args, st.ctx.good_stdin)
    except BaseException as e:  # noqa: BLE001
        return {"ok": False, "elapsed": round(time.perf_counter() - t0, 3), "error": f"{type(e).__name__}: {e}"[:200]}
    return {"ok": True, "elapsed": round(time.perf_counter() - t0, 3)}


def worker_main(a: argparse.Namespace) -> int:
    proto_in = os.fdopen(os.dup(0), "r", encoding="utf-8")
    proto_out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 0)
    os.dup2(null, 1)
    sys.stdin = open(os.devnull, "r")
    sys.stdout = open(os.devnull, "w")
    import faulthandler
    faulthandler.enable(file=sys.stderr)

    def send(obj: object) -> None:
        proto_out.write(json.dumps(obj) + "\n")
        proto_out.flush()

    root = Path(a.root).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="probe-"))
    os.environ["SUPERLITE_PROBE_SANDBOX"] = str(tmp)  # the adapter's run puts its scratch folders here; the parent removes them with tmp
    st = _WorkerState()
    try:
        for p in (root / "src", root):
            if p.is_dir() and str(p) not in sys.path:
                sys.path.insert(1, str(p))
        adapter_path = Path(a.adapter).resolve()
        if str(adapter_path.parent) not in sys.path:
            sys.path.insert(1, str(adapter_path.parent))
        st.adapter = load_module(adapter_path)  # import
        st.raises = tuple(n for n in (getattr(a, "raises", None) or "").split(",") if n)
        ad = st.adapter
        try:
            st.run_kw = "timeout" in inspect.signature(ad.run).parameters
        except Exception:
            st.run_kw = False
        st.ctx = types.SimpleNamespace(
            adapter=ad, tmp=tmp, good_input=getattr(ad, "GOOD_INPUT", "1"),
            good_args=list(getattr(ad, "GOOD_ARGS", [])), good_stdin=getattr(ad, "GOOD_STDIN", ""),
            good_path=getattr(ad, "GOOD_PATH", "/"))
        entries = {"call": callable(getattr(ad, "call", None)),
                   "run": callable(getattr(ad, "run", None)),
                   "request": callable(getattr(ad, "request", None)),
                   "raw": callable(getattr(ad, "start_server", None))}
        send({"ready": True, "pid": os.getpid(), "tmp": str(tmp), "entries": entries})
    except BaseException as e:  # noqa: BLE001
        send({"ready": False, "error": f"{type(e).__name__}: {e}"})
        return 2
    modules: dict[str, Any] = {}
    for line in proto_in:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if msg.get("op") == "quit":
            break
        try:
            rep = _warm(st, float(msg["timeout"])) if msg.get("op") == "warm" else _step(st, msg, modules)
        except BaseException as e:  # noqa: BLE001
            rep = {"status": "error", "detail": f"worker failure: {type(e).__name__}: {e}"[:200],
                   "size": msg.get("size")}
        rep["server"] = {"starts": st.server_starts, "port": st.port, "found_dead": st.found_dead,
                         "prev_input": st.dead_input if st.found_dead else None}
        st.found_dead = False
        send(rep)
    _stop_server(st)
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


# ----------------------------------------------------------------------------- parent side
class Cfg:
    out_root: Path  # set by main only; readers fall back to root

    def __init__(self, root: Path, adapter: Path, probes_dir: Path | None, timeout: float) -> None:
        self.root, self.adapter, self.probes_dir, self.timeout = root, adapter, probes_dir, timeout
        self.stats_lock = threading.Lock()
        self.killed_pids: list[int] = []
        self.server_starts: dict[int, int] = {}
        self.late_inputs: dict[tuple[Any, ...], Any] = {}  # (probe id, size) -> repr of the input of a late death
        self.late_deaths: list[Any] = []  # (meta, size) of passing request probes whose server was found dead next
        self.server_ports: set[int] = set()
        self.workers_started = 0
        self.raises: list[str] = []
        self.run_timeout: float | None = None

    def in_repo(self, filename: str) -> bool:
        try:
            p = Path(filename).resolve()  # resolve syscall
        except (OSError, ValueError):
            return False
        if not p.is_relative_to(self.root) or p.is_relative_to(HERE) or p == self.adapter:
            return False
        if self.probes_dir and p.is_relative_to(self.probes_dir):
            return False
        return not ({"site-packages", ".venv", "venv", "node_modules", "__pycache__"} & set(p.parts))

    def rel(self, filename: str) -> str:
        try:
            return Path(filename).resolve().relative_to(self.root).as_posix()
        except ValueError:
            return Path(filename).as_posix()


@functools.lru_cache(maxsize=1)  # one load per process: the sync memo (#1145) lives in that module
def _pyrun_module() -> types.ModuleType:
    """scripts/_pyrun.py loaded by path under a private name (no clash). It is a flat shim: its `import _moved` needs
    scripts/_moved.py, loaded by path first (it puts <root>/src on sys.path, as every flat shim does)."""
    if "_moved" not in sys.modules:
        mspec = importlib.util.spec_from_file_location("_moved", HERE.parent / "scripts" / "_moved.py")
        assert mspec is not None and mspec.loader is not None
        moved = importlib.util.module_from_spec(mspec)
        sys.modules["_moved"] = moved
        mspec.loader.exec_module(moved)
    spec = importlib.util.spec_from_file_location(
        "_superlite_pyrun", HERE.parent / "scripts" / "_pyrun.py")
    assert spec is not None and spec.loader is not None  # a .py path always gets a loader
    pyrun = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pyrun)
    return pyrun


def project_python(root: Path) -> str:  # file lookups; one uv sync per tree (#1145)
    """The project's own interpreter by _pyrun.tree_python: root/.venv; for a linked worktree or task tree
    without one, its own .venv synced once instead of the main checkout's (#1145); VIRTUAL_ENV; else ours.
    A copy of this file without the scripts folder falls back to sys.executable."""
    try:
        python: str = _pyrun_module().tree_python(root, "probe_run")
        return python
    except Exception:  # missing or broken _pyrun
        return sys.executable


class Worker:
    def __init__(self, cfg: Cfg) -> None:
        self.cfg = cfg
        self.dead = False
        self.last_request: tuple[dict[str, Any], Any] | None = None  # this worker's previous passing request probe
        self.errf = tempfile.NamedTemporaryFile(prefix="probe-worker-", suffix=".err", delete=False)
        cmd = [project_python(getattr(cfg, "out_root", cfg.root)), "-X", "utf8", str(HERE / "probe_run.py"), "--worker",  # project interpreter: the project's .venv, not a --commit checkout's
               "--root", str(cfg.root), "--adapter", str(cfg.adapter)]
        if getattr(cfg, "raises", []):
            cmd += ["--raises", ",".join(cfg.raises)]
        kw: dict[str, Any] = {}
        if IS_WIN:
            kw["creationflags"] = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | NEW_PROCESS_GROUP
        else:
            kw["start_new_session"] = True
        env = worker_env(timeout_for({"entry": "run"}, cfg))
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=self.errf, text=True, encoding="utf-8", bufsize=1,
                                  cwd=str(cfg.root), env=env, **kw)
        self.q: queue.Queue[Any] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.tmp = None
        self.real_pid = None
        self.entries: dict[str, Any] = {}
        with cfg.stats_lock:
            cfg.workers_started += 1
        try:
            ready = self.q.get(timeout=60)
        except queue.Empty:
            ready = None
        if not ready or not ready.get("ready"):
            err = (ready or {}).get("error") or self._stderr_tail()  # tail read
            self.close(kill=True)
            raise RuntimeError(f"adapter failed to load: {err.strip()[-400:]}")
        self.real_pid, self.tmp, self.entries = ready["pid"], ready["tmp"], ready["entries"]

    def _read(self) -> None:
        try:
            assert self.p.stdout is not None  # PIPE
            for line in self.p.stdout:
                try:
                    self.q.put(json.loads(line))  # json parse
                except ValueError:
                    pass
        except Exception:
            pass
        self.q.put(None)

    def _err_size(self) -> int:
        try:
            return os.path.getsize(self.errf.name)
        except OSError:
            return 0

    def _stderr_tail(self, off: int = 0) -> str:
        try:
            with open(self.errf.name, "rb") as f:
                f.seek(off)
                return f.read().decode("utf-8", "replace")
        except OSError:
            return ""

    def _kill(self) -> None:
        pids = [x for x in (self.p.pid, self.real_pid) if x]
        kill_tree(self.p)
        with self.cfg.stats_lock:
            self.cfg.killed_pids.extend(pids)
        self.dead = True

    def step(self, meta: dict[str, Any], size: int | None, timeout: float) -> dict[str, Any]:
        off = self._err_size()
        msg = {"op": "step", "module": meta["module"], "name": meta["name"], "size": size,
               "timeout": timeout}
        t0 = time.perf_counter()
        try:
            assert self.p.stdin is not None  # PIPE
            self.p.stdin.write(json.dumps(msg) + "\n")
            self.p.stdin.flush()
            rep = self.q.get(timeout=timeout)
        except queue.Empty:
            tail = self._stderr_tail(off)
            self._kill()
            return {"status": "hang", "detail": f"no response within {timeout:g}s",
                    "timeout": timeout, "size": size, "frames": frames_from_text(tail),
                    "elapsed": round(time.perf_counter() - t0, 3),
                    "killed_pids": [x for x in (self.p.pid, self.real_pid) if x]}
        except OSError:
            rep = None
        if rep is None:
            code = self.p.poll()
            tail = self._stderr_tail(off)
            self._kill()
            return {"status": "crash", "exc": "WorkerDied", "size": size,
                    "detail": f"worker process exited ({code}) {tail.strip()[-150:]}",
                    "frames": frames_from_text(tail), "elapsed": round(time.perf_counter() - t0, 3)}
        srv = rep.pop("server", None)
        if srv:
            with self.cfg.stats_lock:
                self.cfg.server_starts[self.p.pid] = srv["starts"]
                if srv["port"]:
                    self.cfg.server_ports.add(srv["port"])
                if srv.get("found_dead") and self.last_request is not None:
                    self.cfg.late_deaths.append(self.last_request)
                    self.cfg.late_inputs[self.last_request[0]["id"], self.last_request[1]] = srv.get("prev_input")
        self.last_request = (meta, size) if meta["entry"] in ("request", "raw") and rep["status"] == "pass" else None
        if rep["status"] in ("crash", "wrong-status", "leak") and not any(
                self.cfg.in_repo(f) for f, _ in rep.get("frames", [])):
            rep["frames"] = rep.get("frames", []) + frames_from_text(self._stderr_tail(off))
        return rep

    def warm(self, timeout: float) -> dict[str, Any]:  # blocks <=timeout + 5s
        try:
            assert self.p.stdin is not None  # PIPE
            self.p.stdin.write(json.dumps({"op": "warm", "timeout": timeout}) + "\n")
            self.p.stdin.flush()
            rep = self.q.get(timeout=timeout + 5)  # blocks <=timeout + 5s
        except queue.Empty:
            self._kill()
            return {"ok": False, "elapsed": timeout, "error": f"no answer within {timeout:g}s"}
        except OSError:
            rep = None
        if rep is None:
            self._kill()
            return {"ok": False, "elapsed": 0.0, "error": "worker process exited"}
        return rep

    def close(self, kill: bool = False) -> None:
        if not kill:
            try:
                assert self.p.stdin is not None  # PIPE
                self.p.stdin.write(json.dumps({"op": "quit"}) + "\n")
                self.p.stdin.flush()
                self.p.wait(timeout=4)
            except Exception:
                kill = True
        if kill and self.p.poll() is None:
            self._kill()
        try:
            self.errf.close()
            os.unlink(self.errf.name)
        except OSError:
            pass
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)


class Pool:
    def __init__(self, cfg: Cfg, size: int) -> None:
        self.cfg, self.max = cfg, max(1, size)
        self.idle: queue.Queue[Any] = queue.Queue()
        self.all: list[Worker | types.SimpleNamespace | None] = []  # None: reserved slot
        self.lock = threading.Lock()

    def acquire(self) -> Worker:  # a = workers ever spawned, + worker spawn
        try:
            idle: Worker = self.idle.get_nowait()
            return idle
        except queue.Empty:
            pass
        with self.lock:
            live = sum(1 for w in self.all if w is None or not w.dead)  # rescans all slots incl. dead workers
            spawn = live < self.max
            live_slot = -1  # set below when spawn
            if spawn:
                live_slot = len(self.all)
                self.all.append(None)  # reserve
        if spawn:
            try:
                w = Worker(self.cfg)
            except Exception:
                with self.lock:
                    self.all[live_slot] = types.SimpleNamespace(dead=True, close=lambda kill=False: None)
                raise
            with self.lock:
                self.all[live_slot] = w
            return w
        waited: Worker = self.idle.get()  # blocks until a worker is idle
        return waited  # blocks until a worker is idle

    def release(self, w: Worker) -> None:
        if not w.dead:
            self.idle.put(w)

    def close(self) -> None:
        for w in self.all:
            if w is not None and not w.dead:
                w.close()
            elif w is not None and hasattr(w, "errf"):
                w.close(kill=True)


class Lease:
    def __init__(self, pool: Pool) -> None:
        self.pool, self.w = pool, None

    def step(self, meta: dict[str, Any], size: int | None, timeout: float) -> dict[str, Any]:
        try:
            if self.w is None:
                self.w = self.pool.acquire()
        except RuntimeError as e:
            return {"status": "error", "detail": str(e)[:200], "size": size}
        out = self.w.step(meta, size, timeout)
        if self.w.dead:
            self.w.close(kill=True)
            self.w = None
        return out

    def close(self) -> None:
        if self.w is not None:
            self.pool.release(self.w)
            self.w = None


def run_timeout_from(start: float) -> float:
    return min(RUN_TIMEOUT_MAX, max(ENTRY_TIMEOUT["run"], round(3 * start + 1, 1)))


def timeout_for(meta: dict[str, Any], cfg: Cfg) -> float:
    base = ENTRY_TIMEOUT[meta["entry"]]
    run_timeout = getattr(cfg, "run_timeout", None)
    if meta["entry"] == "run" and run_timeout:
        base = run_timeout
    cap = getattr(cfg, "timeout", None)
    timeout: float = min(base, cap) if cap else base
    return timeout


def calibrate_run(w: Worker, cfg: Cfg) -> dict[str, Any]:  # two adapter run calls, <=2 * (WARM_LIMIT + 5) s
    first = w.warm(WARM_LIMIT)
    second = w.warm(WARM_LIMIT) if first.get("ok") else first
    if not (first.get("ok") and second.get("ok")):
        return {"error": (second if first.get("ok") else first).get("error", "warm-up failed"),
                "timeout": timeout_for({"entry": "run"}, cfg)}
    cfg.run_timeout = run_timeout_from(second["elapsed"])
    return {"first": first["elapsed"], "second": second["elapsed"], "timeout": timeout_for({"entry": "run"}, cfg)}


def run_probe(pool: Pool, cfg: Cfg, meta: dict[str, Any]) -> dict[str, Any]:
    lease = Lease(pool)
    res = {"id": meta["id"], "category": meta["category"], "entry": meta["entry"],
           "status": "pass", "size": None, "detail": "", "elapsed": 0.0}
    t0 = time.perf_counter()
    prev = None
    try:
        for size in meta["sizes"]:
            out = lease.step(meta, size, timeout_for(meta, cfg))
            if out["status"] != "pass":
                res.update(out)
                res["prev_pass_size"] = prev
                res["probe_meta"] = meta
                break
            prev = size
            res.update(status="pass", detail=out.get("detail", ""), size=size)
    finally:
        lease.close()
    res["elapsed"] = round(time.perf_counter() - t0, 3)
    return res


def group_key(res: dict[str, Any], cfg: Cfg) -> tuple[str, tuple[str, int] | None]:
    st = res["status"]
    top: tuple[str, int] | None = next(((f, n) for f, n in res.get("frames", []) if cfg.in_repo(f)), None)
    where = f"{cfg.rel(top[0])}:{top[1]}" if top else f"{res['category']}/{res['entry']}"
    if st == "crash":
        return f"crash|{res.get('exc')}|{where}", top
    if st == "hang":
        return f"hang|{where}", top
    if st == "leak":
        return f"leak|{res.get('leak')}|{where}", top
    if st == "wrong-status":
        return f"wrong-status|{res.get('http')}|{where}", top
    if st == "setup-error":  # one group per cause: every probe fails the same way
        return f"setup-error|{res.get('detail')}", top
    return f"{st}|{res['id']}", top


# ----------------------------------------------------------------------------- regression tests
DIED_CHECK = '''            if not _alive(ad, port):
                return "server stopped after the request"
'''  # spliced into the generated test of a ServerDied group only

REGRESSION_TEMPLATE = '''"""Generated by probe_run.py: {category} {kind} ({key}).
Minimal input shrunk from {orig_size}; probe {probe_id}. Fix the code, keep this test."""
import importlib.util
import pathlib
import socket
import sys
import threading

ROOT = pathlib.Path(__file__).resolve().parents[2]
ADAPTER = pathlib.Path(__file__).resolve().parent / "_probe_adapter.py"
ENTRY = {entry!r}
INPUT = {input_text}
EXPECT = {expect!r}
TIMEOUT = {timeout!r}
RAISES = {raises!r}
TRACE = "Traceback (most recent call last)"


def _load():
    for p in (ROOT / "src", ROOT, ADAPTER.parent):
        sys.path.insert(0, str(p))
    spec = importlib.util.spec_from_file_location("_probe_adapter", ADAPTER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _named(e):
    for c in type(e).__mro__:
        if {{c.__name__, c.__qualname__, f"{{c.__module__}}.{{c.__qualname__}}"}} & set(RAISES):
            return True
    return False


def _server(ad):
    r = ad.start_server()
    if isinstance(r, tuple):
        port, stop = r[0], (r[1] if len(r) > 1 else None)
    elif hasattr(r, "server_address"):
        port, stop = r.server_address[1], getattr(r, "shutdown", None)
    else:
        port, stop = int(r), None
    ad.PORT = port
    return port, stop


def _alive(ad, port):
    if hasattr(ad, "health"):
        try:
            return bool(ad.health())
        except Exception:  # noqa: BLE001
            return False
    try:
        socket.create_connection(("127.0.0.1", port), 1.0).close()
        return True
    except OSError:
        return False


def _problem(ad):
    expected = tuple(getattr(ad, "EXPECTED_ERRORS", (ValueError,)))
    stop = None
    try:
        if ENTRY == "call":
            ad.call(INPUT)
        elif ENTRY == "run":
            rc, out, err = ad.run(*INPUT)  # noqa: RUF059
            if rc < 0 or rc >= 0xC0000000 or TRACE in str(err):
                return f"CLI crashed: exit {{rc}} {{str(err)[-200:]}}"
        else:
            port, stop = _server(ad)
            if ENTRY == "request":
                status = ad.request(*INPUT)[0]
            else:
                with socket.create_connection(("127.0.0.1", port), 5) as s:
                    s.sendall(INPUT)
                    s.shutdown(socket.SHUT_WR)
                    head = s.recv(64)
                status = int(head[9:12]) if head[:5] == b"HTTP/" else 0
{died_check}            allowed = EXPECT.get("status") if EXPECT else None
            if allowed and status not in allowed:
                return f"status {{status}} not in {{allowed}}"
            if not allowed and 500 <= status < 600 and status not in (501, 505):
                return f"status {{status}}"
    except expected:
        return None
    except Exception as e:
        if _named(e):
            return None
        raise
    finally:
        if stop:
            threading.Thread(target=stop, daemon=True).start()
    return None


def test_{test_name}():
    ad = _load()
    box = {{}}

    def go():
        try:
            box["p"] = _problem(ad)
        except BaseException as e:  # noqa: BLE001
            box["p"] = f"{{type(e).__name__}}: {{e}}"

    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(TIMEOUT)
    assert not t.is_alive(), f"hang: no result within {{TIMEOUT}}s"
    assert box["p"] is None, box["p"]
'''


_reg_lock = threading.Lock()


def write_regression(cfg: Cfg, group: dict[str, Any], rep: dict[str, Any], shrunk_size: object) -> str | None:
    with _reg_lock:
        return _write_regression(cfg, group, rep)  # under lock


def _copy_adapter(cfg: Cfg, outdir: Path) -> None:
    """Copy the adapter next to the generated tests, ROOT rewritten to the repository root."""
    outdir.mkdir(parents=True, exist_ok=True)
    lines = cfg.adapter.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    for i, ln in enumerate(lines):  # first ROOT line only
        if ln.startswith("ROOT = "):
            lines[i] = "ROOT = Path(__file__).resolve().parents[2]\n"
            if not re.search(r"^\s*from pathlib import .*\bPath\b", "".join(lines[:i]), re.M):
                lines.insert(i, "from pathlib import Path\n")
            break
    text = "# ruff: noqa\n# flake8: noqa\n" + "".join(lines)
    dest = outdir / "_probe_adapter.py"
    if not dest.exists() or dest.read_text(encoding="utf-8", errors="replace") != text:
        dest.write_text(text, encoding="utf-8")


def _write_regression(cfg: Cfg, group: dict[str, Any], rep: dict[str, Any]) -> str | None:  # total, t = existing tests, B = bytes per test
    meta = rep.get("probe_meta") or {}
    if not meta.get("regress", True) or meta.get("has_check") or not rep.get("input"):
        return None
    if rep["status"] in ("leak", "inconsistent", "setup-error"):
        return None
    expect = None
    try:
        mod = load_module(Path(meta["module"]))  # first load, cached after
        expect = next(p for p in mod.PROBES if p["name"] == meta["name"]).get("expect")  # linear scan of module probes
    except Exception:
        pass
    cat = group["category"]
    out_root = getattr(cfg, "out_root", cfg.root)
    outdir = out_root / "tests" / "regression"
    existing = sorted(outdir.glob(f"test_probe_{cat}_*.py")) if outdir.is_dir() else []
    numbers = (re.search(r"_(\d+)\.py$", p.name) for p in existing)  # lazy
    n = 1 + max([int(m.group(1)) for m in numbers if m] or [0])  # regex per existing test; a hand-named file has no number
    text = REGRESSION_TEMPLATE.format(  # format
        category=cat, kind=group["kind"], key=group["key"].replace('"', "'"),
        orig_size=group.get("size"), probe_id=group["probe"],
        entry=meta["entry"], input_text=rep["input"], expect=expect,
        died_check=DIED_CHECK if group.get("exc") == "ServerDied" else "",
        timeout=timeout_for(meta, cfg), raises=tuple(getattr(cfg, "raises", [])), test_name=f"probe_{cat}_{n}")
    def body(t: str) -> str:
        return t[t.index("ROOT ="):t.index("def test_")]  # two index scans

    for p in existing:  # same content already written: reuse it
        if body(p.read_text(encoding="utf-8")) == body(text):
            _copy_adapter(cfg, outdir)
            return p.relative_to(out_root).as_posix()
    outdir.mkdir(parents=True, exist_ok=True)
    _copy_adapter(cfg, outdir)
    path = outdir / f"test_probe_{cat}_{n}.py"
    path.write_text(text, encoding="utf-8")
    written: str = path.relative_to(out_root).as_posix()
    return written


def shrink_group(pool: Pool, cfg: Cfg, group: dict[str, Any], rep: dict[str, Any]) -> tuple[object, dict[str, Any]]:
    """Bisect the failing size down; returns (smallest failing size, its failing result)."""
    meta, best, key = rep["probe_meta"], rep, group["key"]
    hi = rep["size"]
    if hi is None or not isinstance(hi, int) or rep["status"] in ("error",):
        return hi, best
    lo = rep.get("prev_pass_size")
    lo = lo if isinstance(lo, int) else 0
    lease = Lease(pool)
    t0 = time.perf_counter()
    try:
        while hi - lo > 1 and time.perf_counter() - t0 < SHRINK_BUDGET:
            mid = (lo + hi) // 2
            out = lease.step(meta, mid, timeout_for(meta, cfg))
            out.setdefault("id", rep["id"])
            out.update(category=rep["category"], entry=rep["entry"], probe_meta=meta)
            if out["status"] != "pass" and out["status"] != "skip" and group_key(out, cfg)[0] == key:
                hi, best = mid, out
            else:
                lo = mid
    finally:
        lease.close()
    return hi, best


# ----------------------------------------------------------------------------- incidents
INCIDENT_SL = HERE.parent / "scripts" / "sl"
_append_lock = threading.Lock()


def _append_incident(log: Path, file: str, line: int, context: str, kind: str,
                     resolution: str | None) -> None:
    entry = {"file": file, "line": line, "context": context, "agent": "probe_run", "kind": kind}
    if resolution:
        entry["resolution"] = resolution
    entry["time"] = time.strftime("%H:%M:%S")
    log.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8")
    with _append_lock:
        fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)


def _log_incidents(log: Path, jobs: list[tuple[Any, ...]]) -> None:  # total, j = jobs; one locked append, no spawns
    """Write incidents (file, line, context, kind, resolution) in one locked append through the
    incident module, imported in process (no sl or Python spawn per entry); fall back to direct
    appends when it cannot be imported or rejects an entry."""
    if not jobs:
        return
    try:
        spec = importlib.util.spec_from_file_location(  # by path, under a private name:
            "_superlite_incident", INCIDENT_SL.parent / "incident.py")  # no sys.path change, no clash
        assert spec is not None and spec.loader is not None  # a .py path always gets a loader
        incident = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(incident)
        incident.append(str(log), [incident.make_entry(f, line, ctx, agent="probe_run", kind=kind,
                                                       resolution=res)
                                   for f, line, ctx, kind, res in jobs])
        return
    except Exception:  # missing or broken incident module, a rejected entry, I/O
        pass
    for f, line, ctx, kind, res in jobs:
        ctx = ctx if len(ctx) <= 200 else ctx[:199] + "…"
        _append_incident(log, f, line, ctx, kind, res)


def read_log(log: Path) -> list[dict[str, Any]]:
    out = []
    if log.is_file():
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


# ----------------------------------------------------------------------------- files, cache
def norm_file(root: Path, f: str) -> str:
    f = f.strip().replace("\\", "/")
    p = Path(f)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(root).as_posix()
        except ValueError:
            return p.as_posix()
    return re.sub(r"^(\./)+", "", f)


def discover_files(root: Path, adapter: Path, probes_dir: Path | None) -> list[str]:
    base = root / "src" if (root / "src").is_dir() else root
    found = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fn in sorted(filenames):
            p = Path(dirpath) / fn
            if p.suffix in CODE_EXT and p.resolve() != adapter and not (
                    probes_dir and p.resolve().is_relative_to(probes_dir)):
                found.append(p.relative_to(root).as_posix())
    return found


def commit_files(root: Path, sha: str, work: Path | None = None) -> list[str]:
    r = subprocess.run(["git", "-C", str(root), "diff-tree", "--no-commit-id", "--name-only", "-r",
                        "--root", "-z", "--relative", sha], capture_output=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"git diff-tree failed: {r.stderr.decode(errors='replace').strip()}")
    names = [n for n in r.stdout.decode("utf-8", "replace").split("\0") if n]
    keep = []
    for n in names:
        p = Path(n)
        if p.suffix in CODE_EXT and not (set(p.parts[:-1]) & SKIP_DIRS) and ((work or root) / n).exists():
            keep.append(p.as_posix())
    return keep


def sha_bytes(*parts: bytes) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(hashlib.sha256(p).digest())
    return h.hexdigest()


def load_cache(path: Path) -> dict[str, Any]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d.get("entries"), dict) else {"version": 1, "entries": {}}
    except (OSError, ValueError, AttributeError):
        return {"version": 1, "entries": {}}


def save_cache(path: Path, new_entries: dict[str, Any]) -> None:  # read + merge + write
    cache = load_cache(path)  # re-read | re-read: another background run may have written meanwhile
    cache["entries"].update(new_entries)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    os.replace(tmp, path)


# ----------------------------------------------------------------------------- main run
def select_categories(a: argparse.Namespace, catalog: list[dict[str, Any]]) -> list[str]:
    if a.categories:
        return [c.strip() for c in a.categories.split(",") if c.strip()]
    if a.app_type:
        t = APP_ALIASES.get(a.app_type.lower(), a.app_type.lower())
        if t not in APP_TYPES:
            raise SystemExit(f"probe_run: unknown --app-type {a.app_type!r}; "
                             f"use one of {', '.join(APP_TYPES)}")
        return list(APP_TYPES[t])
    extra: list[str] = sorted({p["category"] for p in catalog} - set(CATEGORY_ORDER))  # set comp + sort
    return CATEGORY_ORDER + extra


def verified_index(entries: list[dict[str, Any]], root: Path) -> dict[tuple[str, str], list[tuple[Any, str | None]]]:
    idx: dict[tuple[str, str], list[tuple[Any, str | None]]] = {}
    for e in entries:
        if e.get("kind") != "verified":
            continue
        m = re.match(r"probe (\w+)", str(e.get("context", "")))
        if m:
            sm = re.search(r"\[sha:([0-9a-f]+)\]", e.get("context", ""))
            idx.setdefault((m.group(1), norm_file(root, str(e.get("file", "")))), []).append(
                (e.get("agent"), sm.group(1) if sm else None))
    return idx


def is_verified(idx: dict[tuple[str, str], list[tuple[Any, str | None]]], cat: str, f: str, sha: str) -> bool:
    for agent, s in idx.get((cat, f), []):
        if agent != "probe_run" or (s and sha.startswith(s)):
            return True
    return False


def checkout_commit(root: Path, sha: str) -> tuple[Path, Path | None]:  # git spawn (worktree add, else archive + tar extract)
    """Materialise `sha` in a fresh temp dir: `git worktree add --detach`, else `git archive | tar`.
    Returns (tree, worktree_repo_or_None); remove it with remove_checkout."""
    tree = Path(tempfile.mkdtemp(prefix="probe-commit-")).resolve() / "tree"
    r = subprocess.run(["git", "-C", str(root), "worktree", "add", "--detach", str(tree), sha],
                       capture_output=True, timeout=120)
    if r.returncode == 0:
        return tree, root
    shutil.rmtree(tree.parent, ignore_errors=True)
    tree = Path(tempfile.mkdtemp(prefix="probe-commit-")).resolve() / "tree"
    tree.mkdir()
    arc = subprocess.run(["git", "-C", str(root), "archive", "--format=tar", sha],
                         capture_output=True, timeout=120)
    if arc.returncode != 0:
        shutil.rmtree(tree.parent, ignore_errors=True)
        raise RuntimeError(f"cannot check out {sha}: {arc.stderr.decode(errors='replace').strip()}")
    import io
    import tarfile
    with tarfile.open(fileobj=io.BytesIO(arc.stdout)) as tf:
        if hasattr(tarfile, "data_filter"):
            tf.extractall(tree, filter="data")
        else:
            tf.extractall(tree)
    return tree, None


def remove_checkout(tree: Path, repo: Path | None) -> None:
    if repo is not None:
        subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(tree)],
                       capture_output=True, timeout=120)
        subprocess.run(["git", "-C", str(repo), "worktree", "prune"], capture_output=True, timeout=60)
    shutil.rmtree(tree.parent, ignore_errors=True)


def adapter_consts(adapter: Path) -> dict[str, Any]:
    """The adapter's top-level ENTRIES and PLAN literals; {} on any error (a hand-written adapter has none)."""
    try:
        consts = {}
        for node in ast.parse(adapter.read_text(encoding="utf-8", errors="replace")).body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                    and node.targets[0].id in ("ENTRIES", "PLAN"):
                consts[node.targets[0].id] = ast.literal_eval(node.value)
        return consts
    except Exception:  # noqa: BLE001
        return {}


@contextlib.contextmanager
def _load_script(name: str, private: str) -> Generator[types.ModuleType]:
    """Yield scripts/<name>.py loaded by path under a private module name; sys.path and sys.modules are restored on exit."""
    saved = list(sys.path)  # the scripts put their folder first on sys.path
    try:
        spec = importlib.util.spec_from_file_location(private, HERE.parent / "scripts" / f"{name}.py")
        assert spec is not None and spec.loader is not None  # a .py path always gets a loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules[private] = mod  # its dataclasses look their module up here
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.path[:] = saved
        sys.modules.pop(private, None)


def plan_raises(plan: Path) -> list[str]:
    """Exception names from every Probe entry's `raises=` part, first-seen order; [] when unreadable."""
    try:
        with _load_script("pt_review", "_superlite_pt_review") as pt:
            entries = pt.parse_plan(plan).probe_entries
        names: list[str] = []
        for entry in entries:
            for part in entry.split("·"):
                key, _, val = part.partition("=")
                if key.strip().lower() != "raises":
                    continue
                for n in val.replace("`", " ").replace(",", " ").split():
                    if n not in names:
                        names.append(n)
        return names
    except Exception:  # noqa: BLE001
        return []


def stale_adapter(adapter: Path) -> bool:
    """True when a generated adapter's recorded Probe entries differ from the plan it was built from now (#177).
    A hand-written adapter (no ENTRIES and PLAN constants), a missing plan or a copy of this file without the
    scripts folder is never stale: the check only ever stops a run it is sure about."""
    try:
        consts = adapter_consts(adapter)
        plan = Path(consts["PLAN"])
        if not plan.is_file():
            return False
        with _load_script("pt_review", "_superlite_pt_review") as pt:
            stale: bool = pt.plan_entries(pt.parse_plan(plan)) != consts["ENTRIES"]
            return stale
    except Exception:  # noqa: BLE001 | no verdict: probe as before
        return False


def unsandboxed_adapter(adapter: Path) -> bool:  # #711: a generated adapter with a run= entry built before the sandbox
    """True only for a generated adapter whose ENTRIES hold a `run` entry while its text lacks SANDBOX_DROP; any error is False."""
    try:
        entries = adapter_consts(adapter).get("ENTRIES")
        return isinstance(entries, list) and any(isinstance(e, dict) and "run" in e for e in entries) \
            and "SANDBOX_DROP" not in adapter.read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return False


def run_folder(plan: Path) -> Path:
    """The .superlite folder a --plan path (file or folder) belongs to."""
    try:
        with _load_script("state", "_superlite_state") as st:
            folder: Path = st.plan_dir(plan)
            return folder
    except Exception:  # noqa: BLE001
        if plan.name == ".superlite":
            return plan
        return plan / ".superlite" if plan.is_dir() else plan.parent / ".superlite"


def root_base(a: argparse.Namespace, root: Path) -> Path:
    """The run folder of this invocation (--plan's folder, else <root>/.superlite)."""
    return run_folder(Path(a.plan).resolve()) if a.plan else root / ".superlite"


def run_main(a: argparse.Namespace) -> int:  # total; one git checkout per --commit run
    folder, plan = None, None
    if a.plan:
        plan = Path(a.plan).resolve()
        if not plan.exists():
            print(f"probe_run: --plan not found: {a.plan}", file=sys.stderr)
            return 2
        folder = run_folder(plan)
    root = Path(a.root or (folder.parent if folder else os.getcwd())).resolve()
    base = folder or root / ".superlite"
    if a.out is None:
        a.out = str(base / "probes" / "probe-results.json") if folder else ".superlite/probes/probe-results.json"
    if a.log is None:
        a.log = str(base / "incidents.jsonl") if folder else ".superlite/incidents.jsonl"
    if a.dismiss:
        under = lambda p: Path(p) if Path(p).is_absolute() else root / p  # noqa: E731
        return dismiss.run(a.dismiss, a.reason, base, root, under(a.out), under(a.log), _log_incidents)
    adapter = Path(a.adapter).resolve() if a.adapter else base / "probes" / "adapter.py"
    a.raises_all = [n for n in (a.raises or "").split(",") if n]
    for n in plan_raises(plan) if plan and plan.is_file() else plan_raises(Path(adapter_consts(adapter).get("PLAN", ""))):
        if n not in a.raises_all:
            a.raises_all.append(n)
    if not adapter.is_file():
        if not a.adapter:
            print(NO_ADAPTER)
            return 0
        print(f"probe_run: adapter not found: {adapter}", file=sys.stderr)
        return 2
    if stale_adapter(adapter):  # the plan's Probe entry changed after the adapter was built: probing it tests the wrong target
        print("probe_run: adapter is stale (plan entry changed); rebuild with plan_tools adapter", file=sys.stderr)
        return 2
    if unsandboxed_adapter(adapter):  # a run= adapter without the sandbox would run the command in the user's environment (#711)
        print("probe_run: adapter's run= predates the sandbox; rebuild with plan_tools adapter", file=sys.stderr)
        return 2
    if not a.commit:
        return _run_main(a, root, root, adapter)
    # --commit: probe that commit's tree, not the working tree. The adapter is usually untracked
    # (.superlite/), so a copy goes to the same relative place in the checkout for its relative ROOT.
    try:
        tree, repo = checkout_commit(root, a.commit)
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        print(f"probe_run: {e}", file=sys.stderr)
        return 2
    try:
        run_adapter = adapter
        try:
            rel = adapter.relative_to(root)
            run_adapter = tree / rel
            run_adapter.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(adapter, run_adapter)
        except ValueError:
            pass
        return _run_main(a, root, tree, run_adapter)
    finally:
        remove_checkout(tree, repo)


def _run_main(a: argparse.Namespace, root: Path, work: Path, adapter: Path) -> int:
    """Probe the tree at `work` (== root, or a checkout of --commit); logs, cache, results and
    regression tests always go under `root`."""
    t_start = time.time()
    probes_dir = Path(a.probes).resolve() if a.probes else None
    if probes_dir and not probes_dir.is_dir():
        print(f"probe_run: --probes is not a directory: {probes_dir}", file=sys.stderr)
        return 2

    def under_root(p: str) -> Path:
        return Path(p) if Path(p).is_absolute() else root / p

    out_path, log_path = under_root(a.out), under_root(a.log)
    cache_path = root / ".superlite" / "probes" / "cache.json"
    cfg = Cfg(work, adapter, probes_dir, a.timeout)
    cfg.out_root = root
    cfg.raises = list(getattr(a, "raises_all", []))
    records = dismiss.load(root_base(a, root))  # stored dismissals

    if a.commit:
        try:
            files = commit_files(root, a.commit, work)
        except (RuntimeError, OSError) as e:
            print(f"probe_run: {e}", file=sys.stderr)
            return 2
    elif a.files:
        files = [norm_file(root, f) for f in a.files.split(",") if f.strip()]
    else:
        files = discover_files(work, adapter, probes_dir) or [cfg.rel(str(adapter))]  # tree walk

    catalog, load_errors = load_catalog(probes_dir)
    try:
        selected = select_categories(a, catalog)
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 2

    pack_digest = sha_bytes(*[p.read_bytes() for p in probe_modules(probes_dir)])
    adapter_bytes = adapter.read_bytes()
    file_sha = {f: sha_bytes((work / f).read_bytes() if (work / f).is_file() else b"<missing>",  # adapter/pack rehashed per file
                             adapter_bytes, pack_digest.encode()) for f in files}
    log_entries = read_log(log_path)
    vidx = verified_index(log_entries, root)
    cache = load_cache(cache_path)["entries"]

    nworkers = a.workers or os.cpu_count() or 2
    pool = Pool(cfg, nworkers)
    results_run_seconds = 0.0
    results: dict[str, Any] = {"version": 1, "root": str(root), "adapter": cfg.rel(str(adapter)),
                     **({"commit": a.commit} if a.commit else {}),
                     "files": files, "selected_categories": selected, "categories": {},
                     "probes": [], "failures": [], "dismissed": [], "load_errors": load_errors, "raises": cfg.raises}
    try:
        try:
            w0 = pool.acquire()
        except RuntimeError as e:
            print(f"probe_run: {e}", file=sys.stderr)
            return 2
        entries = dict(w0.entries)
        pool.release(w0)

        pending: dict[str, list[str]] = {}
        for cat in selected:
            cprobes = [p for p in catalog if p["category"] == cat and entries.get(p["entry"])]  # catalog scan per category
            if not cprobes:
                results["categories"][cat] = {"status": "n/a", "probes": 0,
                                              "reason": "no probe applies to this adapter's entries"}
                continue
            todo, skipped_v, cached = [], [], []
            for f in files:
                sha = file_sha[f]
                if f"{cat}|{f}|{sha}" in cache:  # dict lookup
                    cached.append(f)
                elif is_verified(vidx, cat, f, sha):
                    skipped_v.append(f)
                else:
                    todo.append(f)
            if todo:
                pending[cat] = todo
            elif cached:
                results["categories"][cat] = {"status": "pass", "cached": True, "probes": 0,
                                              "files": cached, "skipped_verified": skipped_v}
            else:
                results["categories"][cat] = {"status": "skipped", "probes": 0, "files": skipped_v,
                                              "reason": "verified" if skipped_v else "no files"}

        tasks = [p for cat in pending for p in catalog  # catalog rescan per pending category
                 if p["category"] == cat and entries.get(p["entry"])]
        order = {p["id"]: i for i, p in enumerate(tasks)}
        done: list[dict[str, Any]] = []
        if any(p["entry"] == "run" for p in tasks):
            w = pool.acquire()
            results["run_warmup"] = calibrate_run(w, cfg)
            if w.dead:
                w.close(kill=True)
            elif cfg.run_timeout and cfg.run_timeout != ENTRY_TIMEOUT["run"]:  # new workers get the measured timeout in their env
                w.close()
                w.dead = True
            else:
                pool.release(w)
        t_run = time.time()
        if tasks:
            with cf.ThreadPoolExecutor(max_workers=min(nworkers, len(tasks))) as ex:
                done = list(ex.map(lambda m: run_probe(pool, cfg, m), tasks))  # wall-clock, probes run in parallel
        done.sort(key=lambda r: order[r["id"]])
        for dmeta, dsize in cfg.late_deaths:
            for r in done:
                if r["id"] == dmeta["id"] and r["status"] == "pass":
                    r.update(status="crash", exc="ServerDied", detail=LATE_DEATH, frames=[], size=dsize,
                             probe_meta=dmeta, prev_pass_size=None, input=cfg.late_inputs.get((dmeta["id"], dsize)))
        results_run_seconds = round(time.time() - t_run, 3)

        # group failures by root cause
        groups: dict[str, dict[str, Any]] = {}
        for r in done:
            if r["status"] in ("pass", "skip"):
                continue
            key, top = group_key(r, cfg)
            g = groups.setdefault(key, {"group_id": f"g{len(groups) + 1}", "key": key, "category": r["category"], "kind": r["status"],
                                        "exc": r.get("exc"), "count": 0, "probe": r["id"],
                                        "size": r.get("size"), "detail": r.get("detail", ""),
                                        "file": cfg.rel(top[0]) if top else None,
                                        "line": top[1] if top else 0, "probes": [], "_rep": r})
            g["count"] += 1
            g["probes"].append(r["id"])
            r["_group"] = groups[key]

        # shrink + regression tests, in parallel (one lease per group)
        def finish_group(g: dict[str, Any]) -> dict[str, Any]:
            rep = g.pop("_rep")
            if rep["status"] in ("crash", "hang", "wrong-status", "leak") and "probe_meta" in rep:
                size, best = shrink_group(pool, cfg, g, rep)  # <=5s
            else:
                size, best = rep.get("size"), rep
            g["shrunk_size"] = size
            try:
                g["regression_test"] = write_regression(cfg, g, best, size)  # regression write
            except Exception as e:  # a failed test write must not lose the incident
                g["regression_test"] = None
                g["regression_error"] = f"{type(e).__name__}: {e}"
            return g

        glist = []
        for g in groups.values():
            rec = dismiss.matches(records, g)
            if rec:
                g.pop("_rep", None)
                g["dismissed"] = rec["id"]
                results["dismissed"].append(g)
            else:
                glist.append(g)
        dismissed_ids = {x for g in results["dismissed"] for x in g["probes"]}
        if glist:
            with cf.ThreadPoolExecutor(max_workers=min(nworkers, len(glist))) as ex:
                glist = list(ex.map(finish_group, glist))
        results["failures"] = glist
    finally:
        pool.close()

    # per-category status, verified entries, cache
    failed_files: dict[str, set[str]] = {}
    unattributed: set[str] = set()
    for g in results["failures"] + results["dismissed"]:
        (failed_files.setdefault(g["category"], set()).add(g["file"]) if g["file"]
         else unattributed.add(g["category"]))
    new_cache, verified_jobs = {}, []
    for cat, todo in pending.items():
        cres = [r for r in done if r["category"] == cat]  # rescan of done per category
        bad = [r for r in cres if r["status"] not in ("pass", "skip") and r["id"] not in dismissed_ids]
        entry_kinds = sorted({r["entry"] for r in cres})
        status = "fail" if bad else "pass"
        results["categories"][cat] = {"status": status, "cached": False, "probes": len(cres),
                                      "skipped_probes": sum(r["status"] == "skip" for r in cres),
                                      "failed_probes": len(bad), "files": todo, "entries": entry_kinds}
        has_error = any(r["status"] == "error" for r in cres)
        for f in todo:
            if has_error or cat in unattributed or f in failed_files.get(cat, set()):
                continue
            if any(r["status"] == "skip" for r in cres) and all(r["status"] == "skip" for r in cres):  # loop-invariant, repeated per file
                continue
            new_cache[f"{cat}|{f}|{file_sha[f]}"] = {"time": int(time.time()), "probes": len(cres)}
            maxsize = max([s for r in cres for s in [r.get("size")] if isinstance(s, int)] or [0])  # loop-invariant, repeated per file
            verified_jobs.append((
                f, f"probe {cat}: {len(cres)} probes pass ({'/'.join(entry_kinds)}), "
                   f"sizes up to {maxsize} [sha:{file_sha[f][:12]}]"))
    results["probes"] = []
    for r in done:
        g = r.get("_group")
        entry = {k: v for k, v in r.items()
                 if k not in ("probe_meta", "input", "frames", "prev_pass_size", "_group")}
        entry.update(file=g["file"] if g else None, line=g["line"] if g else None,
                     group_id=g["group_id"] if g else None, input_size=r.get("size"),
                     message=r.get("detail", ""))
        results["probes"].append(entry)

    # incidents: one per group (deduplicated against the log), one verified per category+file
    seen = {(e.get("file"), e.get("line"), e.get("context")) for e in log_entries}
    jobs = []
    for g in results["failures"]:
        what = g.get("exc") or g["kind"]
        ctx = (f"probe {g['category']} {g['kind']} {what}: {g['detail'][:70]} "
               f"(size {g['shrunk_size']}, {g['count']} probe(s), e.g. {g['probe']})")
        if g.get("regression_test"):
            ctx += f"; test {g['regression_test']}"
        ctx = ctx if len(ctx) <= 200 else ctx[:199] + "…"
        f = g["file"] or cfg.rel(str(adapter))
        g["incident"] = (f, g["line"], ctx)
        kind = {"crash": "exception", "leak": "exception", "hang": "perf", "setup-error": "spec-ambiguity"}.get(g["kind"], "test-failure")
        if (f, g["line"], ctx) not in seen:
            jobs.append((f, g["line"], ctx, kind, "open"))
    for f, ctx in verified_jobs:
        jobs.append((f, 0, ctx, "verified", None))
    if jobs:
        _log_incidents(log_path, jobs)
    for g in results["failures"]:
        g["incident"] = {"file": g["incident"][0], "line": g["incident"][1]}
    results["verified_logged"] = [{"file": f, "category": c.split(":")[0].split()[1]} for f, c in verified_jobs]
    if new_cache:
        save_cache(cache_path, new_cache)

    results["stats"] = {
        "elapsed": round(time.time() - t_start, 3), "run_seconds": results_run_seconds,
        "probes_run": len(done), "run_timeout": timeout_for({"entry": "run"}, cfg),
        "workers_started": cfg.workers_started, "server_starts": sum(cfg.server_starts.values()),
        "server_found_dead": len(cfg.late_deaths),
        "server_ports": sorted(cfg.server_ports), "killed_pids": cfg.killed_pids,
        "failure_groups": len(results["failures"]), "dismissed_groups": len(results["dismissed"]),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")  # json dump + write
    nfail = len(results["failures"]) + sum(r["status"] == "error" and r["id"] not in dismissed_ids for r in done)
    print(f"probe_run: {len(done)} probes, {len(results['failures'])} failure group(s), "
          f"{results['stats']['elapsed']}s -> {out_path}"
          + (f"; {len(results['dismissed'])} dismissed" if results["dismissed"] else ""))
    return 1 if nfail else 0


def spawn_background(argv: list[str]) -> int:
    args = [x for x in argv if x != "--background"]
    kw: dict[str, Any] = {}
    if IS_WIN:
        kw["creationflags"] = 0x00000200 | 0x08000000  # NEW_GROUP | CREATE_NO_WINDOW; never DETACHED, it overrides NO_WINDOW
    else:
        kw["start_new_session"] = True
    p = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), *args],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True, **kw)
    print(json.dumps({"started": p.pid}))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--adapter", help="adapter module (default <root>/.superlite/probes/adapter.py)")
    ap.add_argument("--root", help="project root (default: cwd)")
    ap.add_argument("--app-type", help=f"one of {', '.join(APP_TYPES)}")
    ap.add_argument("--probes", help="directory of project probe modules")
    ap.add_argument("--categories", help="comma list; overrides --app-type")
    ap.add_argument("--files", help="comma list of files under test, relative to --root")
    ap.add_argument("--commit", help="probe only the files this commit touched")
    ap.add_argument("--timeout", type=float, default=None, help="cap on per-probe timeouts (s), default none")
    ap.add_argument("--workers", type=int, default=0, help="default: CPU count")
    ap.add_argument("--out", default=None, help="results file, relative to --root (default <run folder>/probes/probe-results.json)")
    ap.add_argument("--log", default=None, help="incident log (default <run folder>/incidents.jsonl)")
    ap.add_argument("--plan", help="plan file or .superlite folder: sets the run folder, root, adapter, out, log and raises=")
    ap.add_argument("--raises", help="comma list of exception names to treat as rejections (adds to the plan's raises=)")
    ap.add_argument("--dismiss", help="rule a failure group no defect: test name, group id or probe id")
    ap.add_argument("--reason", default="ruled no defect", help="why --dismiss was ruled (default: ruled no defect)")
    ap.add_argument("--background", action="store_true", help="detach and return at once")
    ap.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.worker:
        return worker_main(a)
    if a.background:
        return spawn_background(argv)
    return run_main(a)


if __name__ == "__main__":
    sys.exit(main())
