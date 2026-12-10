#!/usr/bin/env python3
"""Print the ready tasks, longest predicted Est. time first, within the cap.

    next_tasks.py --plan P --committed T1,T3 --running T2 [--cap 10]

Also hosts the small plan-parsing helpers the other run scripts import
(plan sections, Owns expansion, task graph via plan_tools). Stdlib only.
Headings and fields inside fenced code blocks are ignored by the plan parser.
"""

from __future__ import annotations
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Collection, Container, Iterable, Mapping, Sequence

SCRIPTS = Path(__file__).resolve().parent
DEFAULT_PLAN = ".superlite/plan.md"
DEFAULT_TIME = 1.0

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_TASK_HEADING = re.compile(r"^###\s+([A-Z]{1,3}\d+[A-Za-z]?)\b(.*)$")


def default_plan() -> str:  # the running run's plan file, else <state folder>/plan.md (#1131)
    st = sibling("state")
    found = sibling("plan_tools").run_plan(st.resolve(strict=False))
    return str(found) if found else str(st.default_dir() / "plan.md")


def die(msg: object, code: int = 2) -> NoReturn:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def sl_command(tool: str, *args: object) -> list[str]:
    """Command line that runs another superlite tool through the `sl` launcher (D18).

    SUPERLITE_SL replaces the launcher (tests); SUPERLITE_BASH picks the bash."""
    launcher = os.environ.get("SUPERLITE_SL") or str(SCRIPTS / "sl")
    return [os.environ.get("SUPERLITE_BASH") or "bash", launcher, tool,
            *map(str, args)]


def run_tool(tool: str, *args: object) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}  # cp1252 pipes on Windows
    return subprocess.run(sl_command(tool, *args), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)


def in_process() -> bool:
    """Sibling tools run inside this process (no spawn) unless SUPERLITE_SL swaps the
    launcher, which tests use to put fakes in their place."""
    return not os.environ.get("SUPERLITE_SL")


def sibling(name: str) -> ModuleType:  # after the first import
    """Import a sibling tool module (plan_tools, incident) from this directory."""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    return __import__(name)  # cached after first import


_GRAPHS: dict[str, dict[str, Any]] = {}  # resolved plan path -> {"graph", "seams"}; one parse per process


def taskgraph_full(plan: str | Path) -> dict[str, Any]:
    """{"graph": task -> dependencies, "seams": ["Ta↔Tb", ...]} for the plan.

    In process: plan_tools.parse_taskgraph, parsed once and memoized. With SUPERLITE_SL:
    `sl plan_tools taskgraph --format full`."""
    key = str(Path(plan).resolve())
    if key in _GRAPHS:  # hashmap
        return _GRAPHS[key]
    if in_process():
        pt = sibling("plan_tools")
        try:
            graph = pt.parse_taskgraph(pt.Plan.load(str(plan)))
        except pt.PlanError as e:
            die(f"taskgraph failed: error: {e}", e.code)
        plan_obj = pt.Plan.load(str(plan))  # second parse, for the task statuses
        data = {"graph": graph, "seams": pt.seams_of(graph, plan_obj),
                "status": {t: plan_obj.by_id[t].status for t in graph if t in plan_obj.by_id}}
    else:
        r = run_tool("plan_tools", "taskgraph", "--plan", plan, "--format", "full")
        if r.returncode != 0:
            die(f"taskgraph failed: {(r.stderr or r.stdout).strip()}", r.returncode)
        try:
            data = json.loads(r.stdout)
        except json.JSONDecodeError as e:
            die(f"taskgraph printed invalid JSON: {e}")
    data = {"graph": {k: list(v) for k, v in (data.get("graph") or {}).items()},
            "seams": list(data.get("seams") or []),
            "status": dict(data.get("status") or {})}
    _GRAPHS[key] = data
    return data


def taskgraph(plan: str | Path) -> dict[str, list[str]]:
    """Task -> dependencies."""
    return {k: list(v) for k, v in taskgraph_full(plan)["graph"].items()}


def add_incidents(log: str | Path, items: Sequence[tuple[Any, ...]]) -> None:  # one append; or one spawn per item with SUPERLITE_SL
    """Log incidents; items are (file, line, context, kind, agent, resolution). In process
    they go through incident.append in one locked write; failures only warn."""
    if not items:
        return
    if in_process():
        inc = sibling("incident")
        entries = []
        for f, ln, ctx, k, ag, res in items:  # iterations; a bad item is skipped, not the batch
            try:
                entries.append(inc.make_entry(str(f), int(ln), ctx, agent=ag, kind=k,
                                              resolution=res or None))
            except (ValueError, TypeError) as e:
                print(f"warning: incident not logged ({f}:{ln}): {e}", file=sys.stderr)
        try:
            inc.append(log, entries)
        except OSError as e:
            print(f"warning: incidents not logged: {e}", file=sys.stderr)
        return
    for file, line, context, kind, agent, resolution in items:
        cmd = ["add", "--file", file, "--line", line, "--context", context,
               "--agent", agent, "--kind", kind, "--log", log]
        if resolution:
            cmd += ["--resolution", resolution]
        r = run_tool("incident", *cmd)
        if r.returncode != 0:
            print(f"warning: incident not logged: {(r.stderr or r.stdout).strip()}",
                  file=sys.stderr)


def read_text(path: str | Path) -> str:
    p = Path(path)
    if not p.exists():
        die(f"file not found: {path}")
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def parse_plan(plan: str | Path) -> dict[str, dict[str, Any]]:
    """{task id: info}, in plan order.

    info: title, est_time (min), est_context (k tokens), owns (list), repo, body.
    repo: {"root", "test", "ship"} for a task in another repository (owns is then []), else None.
    """
    lines = read_text(plan).split("\n")
    fenced, _ = sibling("plan_tools").scan_fences(lines)
    refs = sibling("plan_tools").ref_headings(lines, fenced)  # reference lines stay in their task
    tasks: dict[str, dict[str, Any]] = {}
    cur: dict[str, Any] | None = None
    for idx, (line, fen) in enumerate(zip(lines, fenced)):
        m = None if fen else _TASK_HEADING.match(line)
        if m:
            cur = {"id": m.group(1), "head": m.group(2), "body": []}
            tasks[cur["id"]] = cur
            continue
        hm = None if fen or idx in refs else _HEADING.match(line)
        if hm and len(hm.group(1)) <= 3:
            cur = None
            continue
        if cur is not None:
            cur["body"].append(line)
    out = {}
    for tid, t in tasks.items():
        body = "\n".join(t["body"])
        flags, _ = sibling("plan_tools").scan_fences(t["body"])
        plain = "\n".join(b for b, f in zip(t["body"], flags) if not f)  # unfenced lines only
        if not (re.match(r"T\d", tid) or "**Owns:**" in plain):  # `### S3 storage` is prose, not a task
            continue
        head = t["head"]
        parts = [p.strip() for p in head.split("·")]
        if parts and parts[0] == "":
            parts = parts[1:]
        title = re.sub(r"\s+", " ", parts[0]) if parts else ""
        title = re.sub(r"^(?::\s*|[-–—]\s+)", "", title)  # `### T1: Title` and `### T1 — Title` give `Title`
        root = _field(body, "Repo").strip().strip("`").strip()
        repo = {"root": root, "test": _field(body, "Repo test").strip().strip("`").strip(),
                "ship": _field(body, "Repo ship").strip().strip("`").strip()} if root else None
        out[tid] = {
            "id": tid,
            "title": title or tid,
            "est_time": _num(r"Est\.?\s*time:?\*{0,2}\s*([\d.]+)\s*min", head, plain),
            "est_context": _num(r"Est\.?\s*context:?\*{0,2}\s*([\d.]+)\s*k", head, plain),
            "owns": [] if repo else parse_owns(_field(body, "Owns")),
            "repo": repo,
            "body": body,
        }
    return out


def _num(pattern: str, head: str, body: str) -> float | None:
    for text in (head, body):
        m = re.search(pattern, text, re.I)
        if m:
            return float(m.group(1))
    return None


def _field(body: str, name: str) -> str:
    lines = body.split("\n")
    fenced, _ = sibling("plan_tools").scan_fences(lines)
    plain = "\n".join(ln for ln, f in zip(lines, fenced) if not f)
    m = re.search(rf"^\*\*{name}:\*\*[ \t]*(.*)$", plain, re.M)
    value: str = m.group(1) if m else ""
    return value


def split_top(text: str, sep: str = ",") -> list[str]:
    """Split on `sep` outside braces, parentheses and backtick spans."""
    parts: list[str] = []
    cur: list[str] = []
    depth, tick = 0, False
    for ch in text:
        if ch == "`":
            tick = not tick
        elif not tick and ch in "{(":
            depth += 1
        elif not tick and ch in "})":
            depth -= 1
        if ch == sep and depth == 0 and not tick:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def brace_expand(s: str) -> list[str]:  # P = number of expansions
    m = re.search(r"\{([^{}]*)\}", s)
    if not m:
        return [s]
    out = []
    for alt in m.group(1).split(","):
        out.extend(brace_expand(s[:m.start()] + alt.strip() + s[m.end():]))
    return out


def parse_owns(text: str) -> list[str]:
    """Owned paths from an `**Owns:**` line. A trailing `/` means a directory."""
    text = re.sub(r"\([^()]*\)", "", text)  # parenthetical notes and children
    paths = []
    for part in split_top(text):
        part = part.replace("`", "").strip().rstrip(".;").strip()
        if not part:
            continue
        for p in brace_expand(part):
            p = p.strip().replace("\\", "/")
            if p:
                paths.append(p)
    return paths


def _glob_rx(g: str) -> str:
    out, i = "", 0
    while i < len(g):
        if g.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif g[i] == "*":
            out, i = out + "[^/]*", i + 1
        else:
            out, i = out + re.escape(g[i]), i + 1
    return out


def owns_match(path: str, owns: Iterable[str]) -> bool:
    path = path.replace("\\", "/")
    for o in owns:
        if "*" in o:  # glob (Wave 0 owns): `**/` also matches the root
            if re.fullmatch(_glob_rx(o), path):
                return True
        elif o.endswith("/"):
            if path.startswith(o):
                return True
        elif path == o or path.startswith(o + "/"):
            return True
    return False


def wave0_waiting(sl_dir: str | Path, committed: Iterable[str] | None = None) -> set[str]:  # stub owners held until T0 commits
    """Task ids in briefs/wave0.json `wait` while its `id` (default T0) has no commit line, no skip ruling
    and is not in `committed` (the caller's own committed list)."""
    sl_dir = Path(sl_dir)
    try:
        data = json.loads((sl_dir / "briefs" / "wave0.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    wait = data.get("wait") if isinstance(data, dict) else None
    if not isinstance(wait, list):
        return set()
    tid = data.get("id") if isinstance(data.get("id"), str) else "T0"
    if tid in set(committed or ()):
        return set()
    try:
        lines = (sl_dir / "progress.md").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    commit = re.compile(rf"^\s*[-*+]?\s*commit\s+{re.escape(tid)}\s+[0-9a-f]{{7,40}}")
    skip = re.compile(rf"^\s*[-*+]?\s*(?:\*\*)?Ruling:(?:\*\*)?\s*skip\s+{re.escape(tid)}(?![A-Za-z0-9])")
    if any(commit.match(ln) or skip.match(ln) for ln in lines):
        return set()
    return {w for w in wait if isinstance(w, str)}


_TASK_ID = re.compile(r"[A-Z]{1,3}\d+[A-Za-z]?")
_DEPENDS = re.compile(r"^depends on unstable\s+((?:[A-Z]{1,3}\d+[A-Za-z]?)(?:\s*,\s*[A-Z]{1,3}\d+[A-Za-z]?)*)$")  # only an id list follows; any other text keeps the entry held


def _stable_data(plan: str | Path) -> tuple[Path, dict[str, Any]] | None:  # (stable.json dir, parsed dict) or None when absent or unreadable
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import state
    f = state.plan_dir(plan) / "stable.json"  # where lint --stable wrote it
    if not f.is_file():
        return None
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return (f.parent, data) if isinstance(data, dict) else None


def lapsed_fix(fix: object, committed: Iterable[str] | None) -> set[str]:  # fix ids whose only reasons are `depends on unstable X` with every X committed
    done = set(committed or ())
    out: set[str] = set()
    for e in fix if isinstance(fix, list) else ():
        if not isinstance(e, dict) or not isinstance(e.get("task"), str):
            continue
        reasons = e.get("reasons")
        if not isinstance(reasons, list) or not reasons:
            continue
        need = []
        for r in reasons:
            m = _DEPENDS.match(r.strip()) if isinstance(r, str) else None
            ids = _TASK_ID.findall(m.group(1)) if m else []
            if not ids:  # any other reason keeps the entry held
                need = None
                break
            need += ids
        if need is not None and all(i in done for i in need):
            out.add(e["task"])
    return out


def stable_filter(plan: str | Path, committed: Iterable[str] | None = None) -> set[str] | None:  # read, or None when the plan has no stable.json
    """Stable task ids from .superlite/stable.json for this plan plus `fix` tasks that lapsed (only reason:
    `depends on unstable X`, every X committed), or None if the file is absent or unreadable (then every
    non-draft task is offered, as before)."""
    got = _stable_data(plan)
    if got is None:
        return None
    sl_dir, data = got
    try:
        stable: set[str] = set(data.get("stable") or [])
        return (stable | lapsed_fix(data.get("fix"), committed)) - wave0_waiting(sl_dir, committed)
    except TypeError:
        return None


def stable_blocked(plan: str | Path, graph: Mapping[str, list[str]], committed: Iterable[str] | None, running: Iterable[str] | None, status: Mapping[str, str] | None = None, held: Container[str] | None = None) -> dict[str, str]:  # {task id: reason} stable.json still holds back
    """Graph-ready tasks that stable_filter leaves out (and wave0 does not hold), with the reason."""
    got = _stable_data(plan)
    if got is None:
        return {}
    sl_dir, data = got
    done, busy = set(committed or ()), set(running or ())
    allowed = stable_filter(plan, done)
    if allowed is None:
        return {}
    waiting = wave0_waiting(sl_dir, done)
    reasons = {}
    fix = data.get("fix")
    for e in fix if isinstance(fix, list) else ():
        if isinstance(e, dict) and isinstance(e.get("task"), str) and isinstance(e.get("reasons"), list):
            reasons[e["task"]] = " ".join("; ".join(str(r) for r in e["reasons"]).split())
    blocked = draft_blocked(graph, status)
    out = {}
    for t, deps in graph.items():
        if (t in done or t in busy or t in blocked or t in allowed or t in waiting or (held and t in held)
                or not all(d in done for d in deps)):
            continue
        out[t] = reasons.get(t) or "not in stable.json"
    return out


_HOLD = re.compile(r"^\s*[-*+]?\s*Hold\s+([A-Z]{1,3}\d+[A-Za-z]?)\b\s*:\s*(.*?)\s*$")
_RELEASE = re.compile(r"^\s*[-*+]?\s*Release\s+([A-Z]{1,3}\d+[A-Za-z]?)(?![A-Za-z0-9])")


def held_tasks(ledger: str | Path) -> dict[str, str]:
    """{task id: reason} for tasks the ledger holds (`- Hold T5: why`) and has not released (`- Release T5`)."""
    try:
        lines = Path(ledger).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    held: dict[str, str] = {}
    for ln in lines:
        m = _HOLD.match(ln)
        if m:
            held[m.group(1)] = m.group(2)
            continue
        m = _RELEASE.match(ln)
        if m:
            held.pop(m.group(1), None)
    return held


def task_paths(info: dict[str, dict[str, Any]], tid: str) -> list[str]:  # Owns then Also-touches paths of task `tid`, order kept, no repeats
    t = info.get(tid) or {}
    also = parse_owns(_field(t.get("body") or "", "Also-touches"))
    return list(dict.fromkeys([*(t.get("owns") or []), *also]))


def shared_paths(paths: Iterable[str], mine: Sequence[str]) -> list[str]:  # entries of `paths` that overlap an entry of `mine` (directory, glob or file), either way round, as commit_task's owns_match does
    return [p for p in paths if owns_match(p, mine) or any(owns_match(m, [p]) for m in mine)]


def share_group(info: dict[str, dict[str, Any]], tid: str) -> list[str]:  # ids of the tasks sharing a path with `tid`, transitively, in plan order, `tid` included
    group = {tid}
    grew = tid in info
    while grew:
        grew = False
        for t in info:
            if t not in group and any(shared_paths(task_paths(info, t), task_paths(info, g)) for g in group):
                group.add(t)
                grew = True
    return [t for t in info if t in group] or [tid]


def _git_ok(cwd: Path, *args: str) -> subprocess.CompletedProcess[str] | None:  # the git run, None when git cannot run
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=30)  # process spawn
    except (OSError, subprocess.SubprocessError):
        return None


def _blob_or_none(root: Path, sha: str, f: str) -> str | None:  # the object id of `f` in commit `sha`, None when the commit has no such path
    r = _git_ok(root, "rev-parse", "--verify", "--quiet", f"{sha}:./{f}")  # process spawn
    return r.stdout.strip() if r is not None and r.returncode == 0 and r.stdout.strip() else None


def _file_differs(root: Path, sha: str, f: str) -> bool:  # whether the work tree file `f` differs from commit `sha`, ignoring the index; missing on one side differs, missing on both is equal, a git error is equal
    blob = _blob_or_none(root, sha, f)  # process spawn
    if not (root / f).is_file():
        return blob is not None
    h = _git_ok(root, "hash-object", "--", f)  # process spawn
    if h is None or h.returncode != 0:
        return False
    return h.stdout.strip() != blob


def _fix_pending(root: Path, ledger: Path, tid: str, files: Sequence[str], report_mtime: float) -> bool:  # whether a reported fix of `files` is not yet in Tn's newest ledger checkpoint; a checkpoint made at or after the report file's mtime (whole seconds) counts as committed, as do a git error, no commit line and no ledger
    try:
        lines = ledger.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    rx = re.compile(rf"^\s*[-*+]?\s*commit\s+{re.escape(tid)}\s+([0-9a-f]{{7,40}})")
    shas = [m.group(1) for m in map(rx.match, lines) if m]
    if not shas:
        return False
    r = _git_ok(root, "log", "-1", "--format=%ct", shas[-1])  # process spawn
    try:
        if r is None or r.returncode != 0 or int(r.stdout.strip()) >= int(report_mtime):
            return False
    except ValueError:
        return False
    return any(_file_differs(root, shas[-1], f) for f in files)


def review_held(plan: str | Path, sl_dir: str | Path, committed: Iterable[str], running: Iterable[str] = (), *, ledger: str | Path | None = None) -> dict[str, str]:  # {task id: reason} for uncommitted, not running tasks sharing a path with a task under package review (#1608)
    """Fleet on: a package-reviewer worker of this run holds the tasks sharing a path with each task it reviews while it is
    busy, blocked or stopping, and after it reported changed files of that task until the work tree equals the task's newest
    ledger checkpoint (`ledger`, default <sl_dir>/progress.md) or the checkpoint is not older than the report file. A file
    that several reviewed tasks own is pending only while it is pending for each of them."""
    sl = Path(sl_dir).resolve()  # a relative --pool leaves the root `.`: resolve before stripping the root from reported paths
    try:
        data = sibling("fleet_state").load(sl)
    except (ImportError, OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not data.get("on"):
        return {}
    workers = data.get("workers") or {}
    info = parse_plan(plan)
    done, busy = set(committed), set(running)
    root = sl.parent
    led = Path(ledger) if ledger is not None else sl / "progress.md"
    out: dict[str, str] = {}
    for wid, w in workers.items():
        if not isinstance(w, dict) or w.get("role") != "package-reviewer":
            continue
        if w.get("state_dir"):
            run = Path(w["state_dir"]).resolve()
            if w.get("machine") and run.parent.name == "remote":  # a remote record keeps <run>/remote/<wid>, as fleet_io.report_dir reads it
                run = run.parent.parent
            if run != sl:  # another run's worker
                continue
        active = w.get("state") in ("busy", "blocked", "stopping")
        for tid in w.get("review") or []:
            if tid not in info:
                continue
            owned = {o: task_paths(info, o) for o in w.get("review") or [] if o in info}
            mine = owned[tid]
            if not active:
                label = str(w.get("task") or w.get("last_task") or "").split(",")[0].strip()
                report = sl / "fleet" / "reports" / f"{label}.json"
                try:
                    files = json.loads(report.read_text(encoding="utf-8")).get("files")
                    mtime = report.stat().st_mtime
                except (OSError, ValueError, AttributeError):
                    continue
                rel = [f[len(str(root)) + 1:] if isinstance(f, str) and f.startswith(str(root) + os.sep) else f for f in files or ()]
                own = [f for f in rel if isinstance(f, str) and owns_match(f, mine)]
                own = [f for f in own if all(_fix_pending(root, led, o, [f], mtime) for o, ps in owned.items() if owns_match(f, ps))]  # pending for every reviewed owner of the file
                if not own:
                    continue
            for t in info:
                if t == tid or t in done or t in busy or t in out:
                    continue
                shared = shared_paths(task_paths(info, t), mine)
                if shared:
                    out[t] = (f"shares {', '.join(shared)} with {tid} under package review ({wid}); offered once {wid} reports and its fixes are committed" if active
                              else f"shares {', '.join(shared)} with {tid} under package review ({wid} reported; run commit_task {tid} for its fixes)")
    return out


def csv(value: str | None) -> list[str]:
    return [x.strip() for x in (value or "").split(",") if x.strip()]


def task_ids(value: str | None) -> list[str]:  # ids split on commas and whitespace, no empties or repeats, in order
    return list(dict.fromkeys((value or "").replace(",", " ").split()))


def unknown_ids(ids: Iterable[str], graph: Container[str]) -> list[str]:
    return [i for i in ids if i not in graph and i != "T0"]


def warn_unknown(flag: str, ids: Iterable[str], graph: Container[str]) -> None:
    for i in unknown_ids(ids, graph):
        print(f"warning: --{flag}: {i} is not a task of the plan", file=sys.stderr)


def print_unstable(blocked: Mapping[str, str]) -> None:
    for t, why in blocked.items():
        print(f"unstable={t} {why}; rerun sl plan_tools lint --stable", file=sys.stderr)


def draft_blocked(graph: Mapping[str, list[str]], status: Mapping[str, str] | None) -> set[str]:
    """Draft tasks plus every task that depends on one, directly or transitively."""
    blocked = {t for t in graph if (status or {}).get(t) == "draft"}
    changed = True
    while changed:
        changed = False
        for t, deps in graph.items():
            if t not in blocked and any(d in blocked for d in deps):
                blocked.add(t)
                changed = True
    return blocked


def ready_tasks(graph: Mapping[str, list[str]], times: Mapping[str, float], committed: Iterable[str], running: Collection[str], cap: int, status: Mapping[str, str] | None = None, stable: Container[str] | None = None, held: Container[str] | None = None) -> list[str]:
    free = cap - len(running)
    if free <= 0:
        return []
    done, busy = set(committed), set(running)
    blocked = draft_blocked(graph, status)
    ready = [t for t, deps in graph.items()
             if t not in done and t not in busy and t not in blocked and all(d in done for d in deps)
             and (stable is None or t in stable)  # stable.json ANDed with the draft filter
             and not (held and t in held)]  # a held task waits for a human step
    order = {t: i for i, t in enumerate(graph)}
    ready.sort(key=lambda t: (-times.get(t, DEFAULT_TIME), order[t]))
    return ready[:free]


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--plan")
    ap.add_argument("--committed", default="")
    ap.add_argument("--running", default="")
    ap.add_argument("--cap", type=int, default=10)
    a = ap.parse_args(argv)
    try:
        a.plan = str(sibling("plan_tools").resolve_plan(a.plan)) if a.plan else default_plan()
    except sibling("plan_tools").PlanError as exc:
        die(exc)
    graph = taskgraph(a.plan)
    status = taskgraph_full(a.plan).get("status", {})
    info = parse_plan(a.plan)
    times = {t: (info[t]["est_time"] if t in info and info[t]["est_time"] is not None
                 else DEFAULT_TIME) for t in graph}
    state = sibling("state")
    held = held_tasks(state.plan_dir(a.plan) / "progress.md")
    done, busy = task_ids(a.committed), task_ids(a.running)
    held = {**review_held(a.plan, state.plan_dir(a.plan), done, busy, ledger=state.plan_dir(a.plan) / "progress.md"), **held}  # a ledger hold wins
    warn_unknown("committed", done, graph)
    warn_unknown("running", busy, graph)
    for t in ready_tasks(graph, times, done, busy, a.cap, status,
                         stable_filter(a.plan, done), held):
        print(t)
    for t, r in held.items():
        if t not in done:
            print(f"held={t} {r}", file=sys.stderr)
    print_unstable(stable_blocked(a.plan, graph, done, busy, status, held))
    return 0


if __name__ == "__main__":
    sys.exit(main())
