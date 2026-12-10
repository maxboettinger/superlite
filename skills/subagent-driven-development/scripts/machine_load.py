#!/usr/bin/env python3
"""Machine memory admission (#560, #643): a new agent starts while measured memory leaves room for one more.

`measure` reads one `ps` call (process trees of the agent CLIs in AGENTS, with every descendant; their mean
resident size) and one OS memory read (macOS `sysctl`, Linux `/proc`). `room` admits one more agent when free memory
minus one mean agent stays at or above the floor (`SUPERLITE_MACHINE_FLOOR`, else `<home>/machine.json` `floor`,
else 15 percent; 0 = off) and the memory pressure is not critical (`warn` alone refuses nothing, #916). An optional count cap (`SUPERLITE_MACHINE_LIMIT`, else
`machine.json` `limit`; 0 = none) bounds the agents too. No CPU or load-average check: builds are admitted outside
superlite. `gate` waits up to `wait_s` for room and returns None to go ahead, else the busy line, which names the largest
process outside the agent trees.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history import home  # $SUPERLITE_HOME

AGENTS = ("claude", "codex", "gemini", "opencode", "droid", "cursor-agent", "qwen", "kimi", "copilot", "pi")
DEFAULT_EACH = 1 << 30  # assumed size of one agent when none runs


def _ps() -> list[tuple[int, int, int, str]]:
    try:
        r = subprocess.run(["ps", "-axo", "pid=,ppid=,rss=,comm="], capture_output=True, text=True, errors="replace", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    for line in r.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        try:
            out.append((int(parts[0]), int(parts[1]), int(parts[2]) * 1024, parts[3].strip()))
        except ValueError:
            continue
    return _named(out, _args(out))


RUNTIMES = ("node", "bun", "deno")  # script runtimes whose comm hides the agent CLI


def _args(procs: list[tuple[int, int, int, str]]) -> dict[int, str]:  # one extra ps call, only for runtime processes
    pids = [p[0] for p in procs if os.path.basename(p[3]) in RUNTIMES]
    if not pids:
        return {}
    try:
        r = subprocess.run(["ps", "-o", "pid=,args=", "-p", ",".join(map(str, pids))], capture_output=True, text=True, errors="replace", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return {}
    out = {}
    for line in r.stdout.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            out[int(parts[0])] = parts[1].strip()
    return out


def _named(procs: list[tuple[int, int, int, str]], args_by_pid: dict[int, str]) -> list[tuple[int, int, int, str]]:
    out = []
    for pid, ppid, rss, comm in procs:
        words = args_by_pid.get(pid, "").split()
        if os.path.basename(comm) in RUNTIMES and words:
            for w in words[:2]:  # process.title sets argv[0]; else argv[1] is the script
                name = os.path.basename(w)
                for ext in (".js", ".mjs", ".cjs", ".ts"):
                    if name.endswith(ext):
                        name = name[:-len(ext)]
                        break
                if name in AGENTS:
                    comm = name
                    break
        out.append((pid, ppid, rss, comm))
    return out


def _roots(procs: list[tuple[int, int, int, str]]) -> dict[int, int]:  # pid -> the outermost agent above it (itself included), for each pid inside an agent tree
    info = {p[0]: p for p in procs}
    out = {}
    for pid, *_ in procs:
        seen, cur, top = set(), pid, None
        while cur in info and cur not in seen:  # walk to the outermost agent above
            seen.add(cur)
            if os.path.basename(info[cur][3]) in AGENTS:
                top = cur
            cur = info[cur][1]
        if top is not None:
            out[pid] = top
    return out


def _sums(procs: list[tuple[int, int, int, str]], roots: dict[int, int]) -> list[int]:
    sums = {}
    for pid, _, rss, _ in procs:
        if pid in roots:
            sums[roots[pid]] = sums.get(roots[pid], 0) + rss
    return [sums[k] for k in sorted(sums)]


def _other(procs: list[tuple[int, int, int, str]], roots: dict[int, int]) -> tuple[str, int] | None:  # (name, rss) of the largest process outside every agent tree, or None (#916)
    rest = [p for p in procs if p[0] not in roots]
    if not rest:
        return None
    top = max(rest, key=lambda p: p[2])
    return os.path.basename(top[3]) or top[3], top[2]


UNITS = {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}  # vm.swapusage units


def _swap_darwin(text: str) -> tuple[int, ...] | tuple[None, None]:  # (total, used) bytes from the `vm.swapusage` line, or (None, None)
    got = {k: re.search(k + r"\s*=\s*([0-9.]+)([KMGT])", text) for k in ("total", "used")}
    total, used = got["total"], got["used"]
    if total is None or used is None:
        return None, None
    return tuple(int(float(g.group(1)) * UNITS[g.group(2)]) for g in (total, used))


def _compressed_darwin(vm: str) -> int | None:  # bytes the compressor occupies, from `vm_stat`, or None
    page = re.search(r"page size of (\d+) bytes", vm)
    occ = re.search(r"Pages occupied by compressor:\s*(\d+)", vm)
    return int(page.group(1)) * int(occ.group(1)) if page and occ else None


def _darwin(text: str, vm: str = "") -> dict[str, Any] | None:
    words = text.split()
    try:
        total, level, pr = (int(x) for x in words[:3])
    except ValueError:
        return None
    swap_total, swap_used = _swap_darwin(" ".join(words[3:]))
    return {"total": total, "free": total * level // 100, "pressure": {2: "warn", 4: "critical"}.get(pr, "normal"),
            "swap_total": swap_total, "swap_used": swap_used, "compressed": _compressed_darwin(vm)}


def _linux(meminfo: str, psi: str) -> dict[str, Any] | None:
    kb = {}
    for line in meminfo.splitlines():
        k, _, v = line.partition(":")
        w = v.split()
        if w and w[0].isdigit():
            kb[k] = int(w[0]) * 1024
    if "MemTotal" not in kb or "MemAvailable" not in kb:
        return None
    avg = {}
    for line in psi.splitlines():
        w = line.split()
        for tok in w[1:]:
            if tok.startswith("avg10=") and w:
                try:
                    avg[w[0]] = float(tok[6:])
                except ValueError:
                    pass
    pressure = "critical" if avg.get("full", 0) >= 10 else "warn" if avg.get("some", 0) >= 10 else "normal"
    swap = ("SwapTotal" in kb and "SwapFree" in kb)
    return {"total": kb["MemTotal"], "free": kb["MemAvailable"], "pressure": pressure,
            "swap_total": kb["SwapTotal"] if swap else None, "swap_used": kb["SwapTotal"] - kb["SwapFree"] if swap else None,
            "compressed": None}


def memory() -> dict[str, Any] | None:
    try:
        if sys.platform == "darwin":
            r = subprocess.run(["sysctl", "-n", "hw.memsize", "kern.memorystatus_level", "kern.memorystatus_vm_pressure_level", "vm.swapusage"],
                               capture_output=True, text=True, errors="replace", timeout=10)
            try:
                vm = subprocess.run(["vm_stat"], capture_output=True, text=True, errors="replace", timeout=10).stdout
            except (OSError, subprocess.SubprocessError):
                vm = ""
            return _darwin(r.stdout, vm)
        if sys.platform.startswith("linux"):
            try:
                psi = Path("/proc/pressure/memory").read_text()
            except OSError:
                psi = ""
            return _linux(Path("/proc/meminfo").read_text(), psi)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return None


def measure(procs: list[tuple[int, int, int, str]] | None = None, mem: dict[str, Any] | None = None) -> dict[str, Any]:
    procs = _ps() if procs is None else procs
    roots = _roots(procs)
    trees = _sums(procs, roots)
    mem = memory() if mem is None else mem
    mem = mem or {"total": None, "free": None, "pressure": None}
    swap = {k: mem.get(k) for k in ("swap_total", "swap_used", "compressed")}
    each = sum(trees) // len(trees) if trees else DEFAULT_EACH
    return {"agents": len(trees), "each": each, "total": mem["total"], "free": mem["free"], "pressure": mem["pressure"], **swap,
            "other": _other(procs, roots)}


def limit() -> tuple[int, str]:
    env = os.environ.get("SUPERLITE_MACHINE_LIMIT")
    if env is not None and env.strip().isdigit():
        return int(env), "SUPERLITE_MACHINE_LIMIT"
    f = home() / "machine.json"
    try:
        return max(0, int(json.loads(f.read_text())["limit"])), str(f)
    except (OSError, ValueError, KeyError, TypeError):
        return 0, "default"


def floor() -> tuple[float, str]:
    env = os.environ.get("SUPERLITE_MACHINE_FLOOR")
    try:
        if env is not None and 0 <= float(env) <= 100:
            return float(env), "SUPERLITE_MACHINE_FLOOR"
    except ValueError:
        pass
    f = home() / "machine.json"
    try:
        v = float(json.loads(f.read_text())["floor"])
        if 0 <= v <= 100:
            return v, str(f)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return 15.0, "default"


def enabled() -> bool:
    return floor()[0] > 0 or limit()[0] > 0


def _fleet(m: dict[str, Any]) -> str:
    n = m["agents"]
    gb = f"{m['each'] / 2**30:.1f}"
    return f"no agents, {gb} GB assumed" if n == 0 else f"{n} agent{'' if n == 1 else 's'}, about {gb} GB each"


def _extra(m: dict[str, Any]) -> list[str]:  # the swap and compressor parts that are known (#902)
    out = []
    st, su = m.get("swap_total"), m.get("swap_used")
    if st is not None and su is not None:
        out.append(f"swap {su / 2**30:.1f} of {st / 2**30:.1f} GB used ({(st - su) / 2**30:.1f} GB free)" if st else "no swap in use")
    if m.get("compressed") is not None:
        out.append(f"compressor {m['compressed'] / 2**30:.1f} GB")
    return out


def figures(m: dict[str, Any]) -> str:  # the figures a refusal rests on, no percentage (#902)
    return ", ".join([f"pressure {m.get('pressure') or 'unknown'}"] + _extra(m))


def describe(m: dict[str, Any], floor_pct: float) -> str:
    fleet = _fleet(m)
    if m["total"] is None or m["free"] is None:
        return f"memory unknown ({fleet})"
    pr = f"pressure {m['pressure']}, " if m["pressure"] not in (None, "normal") else ""
    return "".join([f"memory {pr}{m['free'] * 100 // m['total']}% free, floor {floor_pct:g}%"] + [", " + x for x in _extra(m)] + [f" ({fleet})"])


def cause(m: dict[str, Any], floor_pct: float, lim: int) -> str | None:  # why a new agent is refused: count, critical, floor, or None (#902)
    if lim and m["agents"] >= lim:
        return "count"
    if floor_pct <= 0 or m["total"] is None or m["free"] is None:
        return None
    if m["pressure"] == "critical":  # `warn` alone refuses nothing: the floor below decides (#916)
        return "critical"
    return None if (m["free"] - m["each"]) * 100 >= floor_pct * m["total"] else "floor"


def room(m: dict[str, Any], floor_pct: float, lim: int) -> bool:
    return cause(m, floor_pct, lim) is None


def _line(m: dict[str, Any], flo: float, lim: int, src: str) -> str:
    s = describe(m, flo)
    return s + (f"; {m['agents']} agents of limit {lim} from {src}" if lim else "")


def _bound_text(bounds: Mapping[str, int | None] | None) -> str:  # the given bounds as flags (#902)
    b = bounds or {}
    parts = []
    if b.get("max_workers") is not None:
        parts.append(f"--max-workers {b['max_workers']}")
    if b.get("min_swap_free_mb") is not None:
        parts.append(f"--min-swap-free-mb {b['min_swap_free_mb']}")
    return " and ".join(parts)


def bounded_cause(m: dict[str, Any], bounds: Mapping[str, int | None], run_workers: int | None) -> str | None:  # why `--over-limit` with bounds still refuses, or None (#902)
    if m.get("pressure") == "critical":
        return "critical"
    mb, st, su = bounds.get("min_swap_free_mb"), m.get("swap_total"), m.get("swap_used")
    if mb is not None and st and su is not None and st - su < mb * 2**20:
        return "swap"
    mw = bounds.get("max_workers")
    if mw is not None and run_workers is not None and run_workers >= mw:
        return "workers"
    return None


WAIT_TTL = 3600  # a review waiter older than this is stale


def _wait_dir() -> Path:
    return home() / "machine-wait"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError):
        return True
    return True


def review_waiting(own_pid: int | None = None, now: float | None = None) -> str | None:  # what a live review spawn waits for, or None; dead waiters' files go (#902)
    now = time.time() if now is None else now
    for f in sorted(_wait_dir().glob("*.json")):
        try:
            d = json.loads(f.read_text())
            pid, rank, what, t = int(d["pid"]), d["rank"], str(d["what"]), float(d["t"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not _alive(pid):
            f.unlink(missing_ok=True)
            continue
        if pid != own_pid and rank == 0 and now - t <= WAIT_TTL:
            return what
    return None


def _register(what: str) -> Path:
    f = _wait_dir() / f"{os.getpid()}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"pid": os.getpid(), "rank": 0, "what": what, "t": time.time()}))
    return f


def refusal(m: dict[str, Any], floor_pct: float, lim: int, src: str, why: str, bounds: Mapping[str, int | None] | None = None, run_workers: int | None = None, waiter: str | None = None) -> str:  # the figures that drive the refusal; the percentage only when the floor refused (#902)
    head = f"memory {m['free'] * 100 // m['total']}% free, floor {floor_pct:g}%, " if why == "floor" else "memory "
    mb, mw = (bounds or {}).get("min_swap_free_mb"), (bounds or {}).get("max_workers")
    extra = {"count": f"; {m['agents']} agents of limit {lim} from {src}", "swap": f"; swap free under --min-swap-free-mb {mb}",
             "workers": f"; {run_workers} live workers in this run, --max-workers {mw}",
             "review": f"; a review spawn waits first: {waiter}"}.get(why, "")
    other = m.get("other")
    held = f"; largest non-agent process {other[0]} {other[1] / 2**30:.1f} GB" if other else ""
    return f"{head}{figures(m)} ({_fleet(m)}){extra}{held}"


PHRASES = {"count": "agent count at the limit", "critical": "pressure critical", "floor": "free memory under the floor",
           "review": "a review spawn waits first"}


def gave_up(causes: list[str], el: int, m: dict[str, Any], bounds: Mapping[str, int | None] | None = None, run_workers: int | None = None, waiter: str | None = None) -> str:  # what the gate saw and what would change it (#902)
    k = len(causes)
    seen = list(dict.fromkeys(causes))  # first-seen order
    ph = {**PHRASES, "swap": f"swap free under {(bounds or {}).get('min_swap_free_mb')} MB",
          "workers": f"this run at --max-workers {(bounds or {}).get('max_workers')}"}
    if len(seen) == 1:
        what = ph[seen[0]] + (" at every check" if k > 1 else "")
    else:
        what = ", ".join(f"{ph[c]} at {causes.count(c)}" for c in seen)
    ways = []
    if seen == ["workers"]:
        ways.append(f"workers of this run end ({run_workers} live, --max-workers {(bounds or {}).get('max_workers')})")
    elif seen == ["review"]:
        ways.append(f"the waiting review spawn ({waiter}) starts or gives up")
    elif m["agents"] > 0:
        ways.append(f"agents end ({m['agents']} running)")
    if m.get("other") and seen not in (["workers"], ["review"]):
        ways.append(f"{m['other'][0]} ({m['other'][1] / 2**30:.1f} GB) ends")
    room_part = "room comes when " + (" or when ".join(ways) if ways else "memory frees up")
    return f"gave up after {k} check{'' if k == 1 else 's'} in {el} s: {what}; {room_part}"


def gate(what: str, wait_s: float, over: bool = False, poll_s: float = 10.0, rank: int = 1, bounds: Mapping[str, int | None] | None = None, run_workers: int | Callable[[], int | None] | None = None) -> str | None:
    has_b = bool(bounds) and any(v is not None for v in bounds.values())
    if not enabled() and not has_b:
        return None
    try:
        return _gate(what, wait_s, over, poll_s, rank, bounds if has_b else None, run_workers, lambda: _register(what) if rank == 0 else None)
    finally:
        if rank == 0:
            (_wait_dir() / f"{os.getpid()}.json").unlink(missing_ok=True)


def _count(run_workers: int | Callable[[], int | None] | None) -> int | None:  # the run's live workers now; a callable is read again, one that raises counts as None
    if not callable(run_workers):
        return run_workers
    try:
        read: Any = run_workers
        count: int | None = read()
        return count
    except Exception:
        return None


def _gate(what: str, wait_s: float, over: bool, poll_s: float, rank: int, bounds: Mapping[str, int | None] | None, run_workers: int | Callable[[], int | None] | None, register: Callable[[], object]) -> str | None:
    flo, _ = floor()
    lim, src = limit()
    t0 = time.monotonic()
    waited = False
    causes = []
    while True:
        m = measure()
        rw = _count(run_workers)
        el = int(time.monotonic() - t0)
        plain = cause(m, flo, lim)
        waiter = None
        if over and bounds is None:  # plain override: as before, no queue
            if plain:
                print(f"machine limit overridden (--over-limit): {_line(m, flo, lim, src)}", file=sys.stderr)
            return None
        why = bounded_cause(m, bounds, rw) if over and bounds is not None else plain
        if why is None and rank == 1:
            waiter = review_waiting(os.getpid())
            why = "review" if waiter else None
        if why is None:
            if over and plain:
                print(f"machine limit overridden (--over-limit within {_bound_text(bounds)}): {_line(m, flo, lim, src)}", file=sys.stderr)
            elif waited:
                print(f"machine has room after {el} s: {_line(m, flo, lim, src)}; starting {what}", file=sys.stderr)
            return None
        causes.append(why)
        text = refusal(m, flo, lim, src, why, bounds, rw, waiter)
        if time.monotonic() - t0 >= wait_s:
            return f"machine busy after {el} s: {text}; {gave_up(causes, el, m, bounds, rw, waiter)}"
        if not waited:
            print(f"machine busy: {text}; waiting up to {int(wait_s)} s for {what}", file=sys.stderr)
            waited = True
            register()
        time.sleep(poll_s)


def snapshot_text() -> str:
    flo, _ = floor()
    lim, src = limit()
    m = measure()
    return f"machine: {_line(m, flo, lim, src)}" + ("" if lim else "; no count cap")
