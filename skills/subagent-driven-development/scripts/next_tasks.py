#!/usr/bin/env python3
"""Print the ready tasks, longest predicted Est. time first, within the cap.

    next_tasks.py --plan P --committed T1,T3 --running T2 [--cap 10]

Also hosts the small plan-parsing helpers the other run scripts import
(plan sections, Owns expansion, task graph via plan_tools). Stdlib only.
Headings and fields inside fenced code blocks are ignored by the plan parser.
"""

# Complexity notation:
# n = tasks in the plan, e = dependency edges, L = plan text size (chars)
# R = ready tasks (<= n), cap = max parallel tasks, c = committed/running ids passed in
# f = Owns paths per task, P = paths after brace expansion, len = length of the string at hand
# "process spawn" = fork/exec of sl/bash; dominates wall time over the O(...) CPU term
from __future__ import annotations  # O(1)
import argparse  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import subprocess  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)
from types import ModuleType  # O(1)
from typing import TYPE_CHECKING, Any, NoReturn  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Collection, Container, Iterable, Mapping, Sequence  # O(1)

SCRIPTS = Path(__file__).resolve().parent  # O(1)
DEFAULT_PLAN = ".superlite/plan.md"  # O(1)
DEFAULT_TIME = 1.0  # O(1)

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")  # O(1)
_TASK_HEADING = re.compile(r"^###\s+([A-Z]{1,3}\d+[A-Za-z]?)\b(.*)$")  # O(1)


def default_plan() -> str:  # the running run's plan file, else <state folder>/plan.md (#1131) | O(d)
    st = sibling("state")  # O(1)
    found = sibling("plan_tools").run_plan(st.resolve(strict=False))  # O(d)
    return str(found) if found else str(st.default_dir() / "plan.md")  # O(d)


def die(msg: object, code: int = 2) -> NoReturn:  # O(len msg)
    print(f"error: {msg}", file=sys.stderr)  # O(1)
    sys.exit(code)  # O(1)


def sl_command(tool: str, *args: object) -> list[str]:  # O(args)
    """Command line that runs another superlite tool through the `sl` launcher (D18).

    SUPERLITE_SL replaces the launcher (tests); SUPERLITE_BASH picks the bash."""
    launcher = os.environ.get("SUPERLITE_SL") or str(SCRIPTS / "sl")  # O(1)
    return [os.environ.get("SUPERLITE_BASH") or "bash", launcher, tool,  # O(args)
            *map(str, args)]  # O(args)


def run_tool(tool: str, *args: object) -> subprocess.CompletedProcess[str]:  # O(output) + process spawn
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}  # cp1252 pipes on Windows | O(env)
    return subprocess.run(sl_command(tool, *args), capture_output=True, text=True,  # O(output) + process spawn
                          encoding="utf-8", errors="replace", env=env)  # O(1)


def in_process() -> bool:  # O(1)
    """Sibling tools run inside this process (no spawn) unless SUPERLITE_SL swaps the
    launcher, which tests use to put fakes in their place."""
    return not os.environ.get("SUPERLITE_SL")  # O(1)


def sibling(name: str) -> ModuleType:  # O(1) after the first import
    """Import a sibling tool module (plan_tools, incident) from this directory."""
    if str(SCRIPTS) not in sys.path:  # O(len sys.path)
        sys.path.insert(0, str(SCRIPTS))  # O(len sys.path)
    return __import__(name)  # O(1) cached after first import


_GRAPHS: dict[str, dict[str, Any]] = {}  # resolved plan path -> {"graph", "seams"}; one parse per process | O(1)


def taskgraph_full(plan: str | Path) -> dict[str, Any]:  # O(L + n + e) once per plan per process; O(1) after
    """{"graph": task -> dependencies, "seams": ["Ta↔Tb", ...]} for the plan.

    In process: plan_tools.parse_taskgraph, parsed once and memoized. With SUPERLITE_SL:
    `sl plan_tools taskgraph --format full`."""
    key = str(Path(plan).resolve())  # O(len)
    if key in _GRAPHS:  # O(1) hashmap
        return _GRAPHS[key]  # O(1)
    if in_process():  # O(1)
        pt = sibling("plan_tools")  # O(1)
        try:  # O(1)
            graph = pt.parse_taskgraph(pt.Plan.load(str(plan)))  # O(L + n + e)
        except pt.PlanError as e:  # O(1)
            die(f"taskgraph failed: error: {e}", e.code)  # O(1)
        plan_obj = pt.Plan.load(str(plan))  # O(L) second parse, for the task statuses
        data = {"graph": graph, "seams": pt.seams_of(graph, plan_obj),  # O(e)
                "status": {t: plan_obj.by_id[t].status for t in graph if t in plan_obj.by_id}}  # O(n*k*s)
    else:  # O(1)
        r = run_tool("plan_tools", "taskgraph", "--plan", plan, "--format", "full")  # O(output) + process spawn
        if r.returncode != 0:  # O(1)
            die(f"taskgraph failed: {(r.stderr or r.stdout).strip()}", r.returncode)  # O(1)
        try:  # O(1)
            data = json.loads(r.stdout)  # O(output) parse
        except json.JSONDecodeError as e:  # O(1)
            die(f"taskgraph printed invalid JSON: {e}")  # O(1)
    data = {"graph": {k: list(v) for k, v in (data.get("graph") or {}).items()},  # O(n + e)
            "seams": list(data.get("seams") or []),  # O(e)
            "status": dict(data.get("status") or {})}  # O(n)
    _GRAPHS[key] = data  # O(1)
    return data  # O(1)


def taskgraph(plan: str | Path) -> dict[str, list[str]]:  # O(n + e) (memoized parse, see taskgraph_full)
    """Task -> dependencies."""
    return {k: list(v) for k, v in taskgraph_full(plan)["graph"].items()}  # O(n + e)


def add_incidents(log: str | Path, items: Sequence[tuple[Any, ...]]) -> None:  # O(total context) + one append; or one spawn per item with SUPERLITE_SL
    """Log incidents; items are (file, line, context, kind, agent, resolution). In process
    they go through incident.append in one locked write; failures only warn."""
    if not items:  # O(1)
        return  # O(1)
    if in_process():  # O(1)
        inc = sibling("incident")  # O(1)
        entries = []  # O(1)
        for f, ln, ctx, k, ag, res in items:  # O(k) iterations; a bad item is skipped, not the batch
            try:  # O(1)
                entries.append(inc.make_entry(str(f), int(ln), ctx, agent=ag, kind=k,  # O(context)
                                              resolution=res or None))
            except (ValueError, TypeError) as e:  # O(1)
                print(f"warning: incident not logged ({f}:{ln}): {e}", file=sys.stderr)  # O(1)
        try:  # O(1)
            inc.append(log, entries)  # O(total context) one locked write
        except OSError as e:  # O(1)
            print(f"warning: incidents not logged: {e}", file=sys.stderr)  # O(1)
        return  # O(1)
    for file, line, context, kind, agent, resolution in items:  # O(k) iterations
        cmd = ["add", "--file", file, "--line", line, "--context", context,  # O(1)
               "--agent", agent, "--kind", kind, "--log", log]  # O(1)
        if resolution:  # O(1)
            cmd += ["--resolution", resolution]  # O(1)
        r = run_tool("incident", *cmd)  # O(output) + process spawn
        if r.returncode != 0:  # O(1)
            print(f"warning: incident not logged: {(r.stderr or r.stdout).strip()}",  # O(1)
                  file=sys.stderr)  # O(1)


def read_text(path: str | Path) -> str:  # O(L)
    p = Path(path)  # O(1)
    if not p.exists():  # O(1)
        die(f"file not found: {path}")  # O(1)
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")  # O(L)


def parse_plan(plan: str | Path) -> dict[str, dict[str, Any]]:  # O(L)
    """{task id: info}, in plan order.

    info: title, est_time (min), est_context (k tokens), owns (list), repo, body.
    repo: {"root", "test", "ship"} for a task in another repository (owns is then []), else None.
    """
    lines = read_text(plan).split("\n")  # O(L)
    fenced, _ = sibling("plan_tools").scan_fences(lines)  # O(L)
    refs = sibling("plan_tools").ref_headings(lines, fenced)  # reference lines stay in their task | O(L*r)
    tasks: dict[str, dict[str, Any]] = {}  # O(1)
    cur: dict[str, Any] | None = None  # O(1)
    for idx, (line, fen) in enumerate(zip(lines, fenced)):  # O(L lines) iterations
        m = None if fen else _TASK_HEADING.match(line)  # O(len line)
        if m:  # O(1)
            cur = {"id": m.group(1), "head": m.group(2), "body": []}  # O(1)
            tasks[cur["id"]] = cur  # O(1)
            continue  # O(1)
        hm = None if fen or idx in refs else _HEADING.match(line)  # O(len line)
        if hm and len(hm.group(1)) <= 3:  # O(1)
            cur = None  # O(1)
            continue  # O(1)
        if cur is not None:  # O(1)
            cur["body"].append(line)  # O(1)
    out = {}  # O(1)
    for tid, t in tasks.items():  # O(n) iterations
        body = "\n".join(t["body"])  # O(len body)
        flags, _ = sibling("plan_tools").scan_fences(t["body"])  # O(len body)
        plain = "\n".join(b for b, f in zip(t["body"], flags) if not f)  # unfenced lines only | O(len body)
        if not (re.match(r"T\d", tid) or "**Owns:**" in plain):  # `### S3 storage` is prose, not a task | O(len body)
            continue  # O(1)
        head = t["head"]  # O(1)
        parts = [p.strip() for p in head.split("·")]  # O(len head)
        if parts and parts[0] == "":  # O(1)
            parts = parts[1:]  # O(1)
        title = re.sub(r"\s+", " ", parts[0]) if parts else ""  # O(len title)
        title = re.sub(r"^(?::\s*|[-–—]\s+)", "", title)  # `### T1: Title` and `### T1 — Title` give `Title` | O(len title)
        root = _field(body, "Repo").strip().strip("`").strip()  # O(len body)
        repo = {"root": root, "test": _field(body, "Repo test").strip().strip("`").strip(),  # O(len body)
                "ship": _field(body, "Repo ship").strip().strip("`").strip()} if root else None  # O(len body)
        out[tid] = {  # O(1)
            "id": tid,  # O(1)
            "title": title or tid,  # O(1)
            "est_time": _num(r"Est\.?\s*time:?\*{0,2}\s*([\d.]+)\s*min", head, plain),  # O(len body) regex
            "est_context": _num(r"Est\.?\s*context:?\*{0,2}\s*([\d.]+)\s*k", head, plain),  # O(len body) regex
            "owns": [] if repo else parse_owns(_field(body, "Owns")),  # O(len body + owns text)
            "repo": repo,  # O(1)
            "body": body,  # O(1)
        }  # O(1)
    return out  # O(1)


def _num(pattern: str, head: str, body: str) -> float | None:  # O(len text)
    for text in (head, body):  # O(1) iterations (2 texts)
        m = re.search(pattern, text, re.I)  # O(len text)
        if m:  # O(1)
            return float(m.group(1))  # O(1)
    return None  # O(1)


def _field(body: str, name: str) -> str:  # O(len body)
    lines = body.split("\n")  # O(len body)
    fenced, _ = sibling("plan_tools").scan_fences(lines)  # O(len body)
    plain = "\n".join(ln for ln, f in zip(lines, fenced) if not f)  # O(len body)
    m = re.search(rf"^\*\*{name}:\*\*[ \t]*(.*)$", plain, re.M)  # O(len body)
    value: str = m.group(1) if m else ""  # O(1)
    return value  # O(1)


def split_top(text: str, sep: str = ",") -> list[str]:  # O(len text)
    """Split on `sep` outside braces, parentheses and backtick spans."""
    parts: list[str] = []  # O(1)
    cur: list[str] = []  # O(1)
    depth, tick = 0, False  # O(1)
    for ch in text:  # O(len text) iterations
        if ch == "`":  # O(1)
            tick = not tick  # O(1)
        elif not tick and ch in "{(":  # O(1)
            depth += 1  # O(1)
        elif not tick and ch in "})":  # O(1)
            depth -= 1  # O(1)
        if ch == sep and depth == 0 and not tick:  # O(1)
            parts.append("".join(cur))  # O(len cur)
            cur = []  # O(1)
        else:  # O(1)
            cur.append(ch)  # O(1)
    parts.append("".join(cur))  # O(len cur)
    return parts  # O(1)


def brace_expand(s: str) -> list[str]:  # O(P * len), P = number of expansions
    m = re.search(r"\{([^{}]*)\}", s)  # O(len)
    if not m:  # O(1)
        return [s]  # O(1)
    out = []  # O(1)
    for alt in m.group(1).split(","):  # O(alts) iterations
        out.extend(brace_expand(s[:m.start()] + alt.strip() + s[m.end():]))  # O(len) + recursion
    return out  # O(1)


def parse_owns(text: str) -> list[str]:  # O(len + P * len)
    """Owned paths from an `**Owns:**` line. A trailing `/` means a directory."""
    text = re.sub(r"\([^()]*\)", "", text)  # parenthetical notes and children | O(len)
    paths = []  # O(1)
    for part in split_top(text):  # O(parts) iterations
        part = part.replace("`", "").strip().rstrip(".;").strip()  # O(len part)
        if not part:  # O(1)
            continue  # O(1)
        for p in brace_expand(part):  # O(P) iterations
            p = p.strip().replace("\\", "/")  # O(len path)
            if p:  # O(1)
                paths.append(p)  # O(1)
    return paths  # O(1)


def _glob_rx(g: str) -> str:  # O(len)
    out, i = "", 0  # O(1)
    while i < len(g):  # O(len)
        if g.startswith("**/", i):  # O(1)
            out, i = out + "(?:.*/)?", i + 3  # O(1)
        elif g[i] == "*":  # O(1)
            out, i = out + "[^/]*", i + 1  # O(1)
        else:  # O(1)
            out, i = out + re.escape(g[i]), i + 1  # O(1)
    return out  # O(1)


def owns_match(path: str, owns: Iterable[str]) -> bool:  # O(f * len)
    path = path.replace("\\", "/")  # O(1)
    for o in owns:  # O(f) iterations
        if "*" in o:  # glob (Wave 0 owns): `**/` also matches the root | O(len)
            if re.fullmatch(_glob_rx(o), path):  # O(len)
                return True  # O(1)
        elif o.endswith("/"):  # O(1)
            if path.startswith(o):  # O(1)
                return True  # O(1)
        elif path == o or path.startswith(o + "/"):  # O(1)
            return True  # O(1)
    return False  # O(1)


def wave0_waiting(sl_dir: str | Path, committed: Iterable[str] | None = None) -> set[str]:  # O(ledger + brief + c) | stub owners held until T0 commits
    """Task ids in briefs/wave0.json `wait` while its `id` (default T0) has no commit line, no skip ruling
    and is not in `committed` (the caller's own committed list)."""
    sl_dir = Path(sl_dir)  # O(1)
    try:  # O(1)
        data = json.loads((sl_dir / "briefs" / "wave0.json").read_text(encoding="utf-8"))  # O(brief)
    except (OSError, ValueError):  # O(1)
        return set()  # O(1)
    wait = data.get("wait") if isinstance(data, dict) else None  # O(1)
    if not isinstance(wait, list):  # O(1)
        return set()  # O(1)
    tid = data.get("id") if isinstance(data.get("id"), str) else "T0"  # O(1)
    if tid in set(committed or ()):  # O(c)
        return set()  # O(1)
    try:  # O(1)
        lines = (sl_dir / "progress.md").read_text(encoding="utf-8", errors="replace").splitlines()  # O(ledger)
    except OSError:  # O(1)
        lines = []  # O(1)
    commit = re.compile(rf"^\s*[-*+]?\s*commit\s+{re.escape(tid)}\s+[0-9a-f]{{7,40}}")  # O(1)
    skip = re.compile(rf"^\s*[-*+]?\s*(?:\*\*)?Ruling:(?:\*\*)?\s*skip\s+{re.escape(tid)}(?![A-Za-z0-9])")  # O(1)
    if any(commit.match(ln) or skip.match(ln) for ln in lines):  # O(ledger)
        return set()  # O(1)
    return {w for w in wait if isinstance(w, str)}  # O(wait)


_TASK_ID = re.compile(r"[A-Z]{1,3}\d+[A-Za-z]?")  # O(1)
_DEPENDS = re.compile(r"^depends on unstable\s+((?:[A-Z]{1,3}\d+[A-Za-z]?)(?:\s*,\s*[A-Z]{1,3}\d+[A-Za-z]?)*)$")  # only an id list follows; any other text keeps the entry held | O(1)


def _stable_data(plan: str | Path) -> tuple[Path, dict[str, Any]] | None:  # O(S) read | (stable.json dir, parsed dict) or None when absent or unreadable
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
    import state  # O(1)
    f = state.plan_dir(plan) / "stable.json"  # where lint --stable wrote it | O(d)
    if not f.is_file():  # O(1)
        return None  # O(1)
    try:  # O(1)
        data = json.loads(f.read_text(encoding="utf-8"))  # O(S)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)
    return (f.parent, data) if isinstance(data, dict) else None  # O(1)


def lapsed_fix(fix: object, committed: Iterable[str] | None) -> set[str]:  # O(F * reasons + c) | fix ids whose only reasons are `depends on unstable X` with every X committed
    done = set(committed or ())  # O(c)
    out: set[str] = set()  # O(1)
    for e in fix if isinstance(fix, list) else ():  # O(F)
        if not isinstance(e, dict) or not isinstance(e.get("task"), str):  # O(1)
            continue  # O(1)
        reasons = e.get("reasons")  # O(1)
        if not isinstance(reasons, list) or not reasons:  # O(1)
            continue  # O(1)
        need = []  # O(1)
        for r in reasons:  # O(reasons)
            m = _DEPENDS.match(r.strip()) if isinstance(r, str) else None  # O(len)
            ids = _TASK_ID.findall(m.group(1)) if m else []  # O(len)
            if not ids:  # any other reason keeps the entry held | O(1)
                need = None  # O(1)
                break  # O(1)
            need += ids  # O(ids)
        if need is not None and all(i in done for i in need):  # O(ids)
            out.add(e["task"])  # O(1)
    return out  # O(F)


def stable_filter(plan: str | Path, committed: Iterable[str] | None = None) -> set[str] | None:  # O(S + c) read, or None when the plan has no stable.json
    """Stable task ids from .superlite/stable.json for this plan plus `fix` tasks that lapsed (only reason:
    `depends on unstable X`, every X committed), or None if the file is absent or unreadable (then every
    non-draft task is offered, as before)."""
    got = _stable_data(plan)  # O(S)
    if got is None:  # O(1)
        return None  # O(1)
    sl_dir, data = got  # O(1)
    try:  # O(1)
        stable: set[str] = set(data.get("stable") or [])  # O(S)
        return (stable | lapsed_fix(data.get("fix"), committed)) - wave0_waiting(sl_dir, committed)  # O(S + c)
    except TypeError:  # O(1)
        return None  # O(1)


def stable_blocked(plan: str | Path, graph: Mapping[str, list[str]], committed: Iterable[str] | None, running: Iterable[str] | None, status: Mapping[str, str] | None = None, held: Container[str] | None = None) -> dict[str, str]:  # O(n + e + S) | {task id: reason} stable.json still holds back
    """Graph-ready tasks that stable_filter leaves out (and wave0 does not hold), with the reason."""
    got = _stable_data(plan)  # O(S)
    if got is None:  # O(1)
        return {}  # O(1)
    sl_dir, data = got  # O(1)
    done, busy = set(committed or ()), set(running or ())  # O(c)
    allowed = stable_filter(plan, done)  # O(S + c)
    if allowed is None:  # O(1)
        return {}  # O(1)
    waiting = wave0_waiting(sl_dir, done)  # O(ledger)
    reasons = {}  # O(1)
    fix = data.get("fix")  # O(1)
    for e in fix if isinstance(fix, list) else ():  # O(F)
        if isinstance(e, dict) and isinstance(e.get("task"), str) and isinstance(e.get("reasons"), list):  # O(1)
            reasons[e["task"]] = " ".join("; ".join(str(r) for r in e["reasons"]).split())  # O(len)
    blocked = draft_blocked(graph, status)  # O(n + e)
    out = {}  # O(1)
    for t, deps in graph.items():  # O(n + e)
        if (t in done or t in busy or t in blocked or t in allowed or t in waiting or (held and t in held)  # O(1)
                or not all(d in done for d in deps)):  # O(deps)
            continue  # O(1)
        out[t] = reasons.get(t) or "not in stable.json"  # O(1)
    return out  # O(n)


_HOLD = re.compile(r"^\s*[-*+]?\s*Hold\s+([A-Z]{1,3}\d+[A-Za-z]?)\b\s*:\s*(.*?)\s*$")  # O(1)
_RELEASE = re.compile(r"^\s*[-*+]?\s*Release\s+([A-Z]{1,3}\d+[A-Za-z]?)(?![A-Za-z0-9])")  # O(1)


def held_tasks(ledger: str | Path) -> dict[str, str]:  # O(ledger)
    """{task id: reason} for tasks the ledger holds (`- Hold T5: why`) and has not released (`- Release T5`)."""
    try:  # O(1)
        lines = Path(ledger).read_text(encoding="utf-8", errors="replace").splitlines()  # O(ledger)
    except OSError:  # O(1)
        return {}  # O(1)
    held: dict[str, str] = {}  # O(1)
    for ln in lines:  # O(ledger lines) iterations
        m = _HOLD.match(ln)  # O(len line)
        if m:  # O(1)
            held[m.group(1)] = m.group(2)  # O(1)
            continue  # O(1)
        m = _RELEASE.match(ln)  # O(len line)
        if m:  # O(1)
            held.pop(m.group(1), None)  # O(1)
    return held  # O(1)


def task_paths(info: dict[str, dict[str, Any]], tid: str) -> list[str]:  # O(len body + f) | Owns then Also-touches paths of task `tid`, order kept, no repeats
    t = info.get(tid) or {}  # O(1)
    also = parse_owns(_field(t.get("body") or "", "Also-touches"))  # O(len body)
    return list(dict.fromkeys([*(t.get("owns") or []), *also]))  # O(f)


def shared_paths(paths: Iterable[str], mine: Sequence[str]) -> list[str]:  # O(f * m * len) | entries of `paths` that overlap an entry of `mine` (directory, glob or file), either way round, as commit_task's owns_match does
    return [p for p in paths if owns_match(p, mine) or any(owns_match(m, [p]) for m in mine)]  # O(f * m * len)


def share_group(info: dict[str, dict[str, Any]], tid: str) -> list[str]:  # O(n^2 * f^2) | ids of the tasks sharing a path with `tid`, transitively, in plan order, `tid` included
    group = {tid}  # O(1)
    grew = tid in info  # O(1)
    while grew:  # O(n) rounds
        grew = False  # O(1)
        for t in info:  # O(n) iterations
            if t not in group and any(shared_paths(task_paths(info, t), task_paths(info, g)) for g in group):  # O(n * f^2)
                group.add(t)  # O(1)
                grew = True  # O(1)
    return [t for t in info if t in group] or [tid]  # O(n)


def _git_ok(cwd: Path, *args: str) -> subprocess.CompletedProcess[str] | None:  # O(1) + process spawn | the git run, None when git cannot run
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # O(env)
    try:  # O(1)
        return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=30)  # process spawn
    except (OSError, subprocess.SubprocessError):  # O(1)
        return None  # O(1)


def _blob_or_none(root: Path, sha: str, f: str) -> str | None:  # O(1) + process spawn | the object id of `f` in commit `sha`, None when the commit has no such path
    r = _git_ok(root, "rev-parse", "--verify", "--quiet", f"{sha}:./{f}")  # process spawn
    return r.stdout.strip() if r is not None and r.returncode == 0 and r.stdout.strip() else None  # O(1)


def _file_differs(root: Path, sha: str, f: str) -> bool:  # O(1) + two git spawns | whether the work tree file `f` differs from commit `sha`, ignoring the index; missing on one side differs, missing on both is equal, a git error is equal
    blob = _blob_or_none(root, sha, f)  # process spawn
    if not (root / f).is_file():  # O(1)
        return blob is not None  # O(1)
    h = _git_ok(root, "hash-object", "--", f)  # process spawn
    if h is None or h.returncode != 0:  # O(1)
        return False  # O(1)
    return h.stdout.strip() != blob  # O(1)


def _fix_pending(root: Path, ledger: Path, tid: str, files: Sequence[str], report_mtime: float) -> bool:  # O(ledger) + git spawns | whether a reported fix of `files` is not yet in Tn's newest ledger checkpoint; a checkpoint made at or after the report file's mtime (whole seconds) counts as committed, as do a git error, no commit line and no ledger
    try:  # O(1)
        lines = ledger.read_text(encoding="utf-8", errors="replace").splitlines()  # O(ledger)
    except OSError:  # O(1)
        return False  # O(1)
    rx = re.compile(rf"^\s*[-*+]?\s*commit\s+{re.escape(tid)}\s+([0-9a-f]{{7,40}})")  # O(1)
    shas = [m.group(1) for m in map(rx.match, lines) if m]  # O(ledger)
    if not shas:  # O(1)
        return False  # O(1)
    r = _git_ok(root, "log", "-1", "--format=%ct", shas[-1])  # process spawn
    try:  # O(1)
        if r is None or r.returncode != 0 or int(r.stdout.strip()) >= int(report_mtime):  # O(1)
            return False  # O(1)
    except ValueError:  # O(1)
        return False  # O(1)
    return any(_file_differs(root, shas[-1], f) for f in files)  # O(files) + git spawns


def review_held(plan: str | Path, sl_dir: str | Path, committed: Iterable[str], running: Iterable[str] = (), *, ledger: str | Path | None = None) -> dict[str, str]:  # O(L + w * n * f^2) + two git spawns per reported reviewer | {task id: reason} for uncommitted, not running tasks sharing a path with a task under package review (#1608)
    """Fleet on: a package-reviewer worker of this run holds the tasks sharing a path with each task it reviews while it is
    busy, blocked or stopping, and after it reported changed files of that task until the work tree equals the task's newest
    ledger checkpoint (`ledger`, default <sl_dir>/progress.md) or the checkpoint is not older than the report file. A file
    that several reviewed tasks own is pending only while it is pending for each of them."""
    sl = Path(sl_dir).resolve()  # a relative --pool leaves the root `.`: resolve before stripping the root from reported paths | O(1)
    try:  # O(1)
        data = sibling("fleet_state").load(sl)  # O(w)
    except (ImportError, OSError, ValueError):  # O(1)
        return {}  # O(1)
    if not isinstance(data, dict) or not data.get("on"):  # O(1)
        return {}  # O(1)
    workers = data.get("workers") or {}  # O(1)
    info = parse_plan(plan)  # O(L)
    done, busy = set(committed), set(running)  # O(c)
    root = sl.parent  # O(1)
    led = Path(ledger) if ledger is not None else sl / "progress.md"  # O(1)
    out: dict[str, str] = {}  # O(1)
    for wid, w in workers.items():  # O(w)
        if not isinstance(w, dict) or w.get("role") != "package-reviewer":  # O(1)
            continue  # O(1)
        if w.get("state_dir"):  # O(1)
            run = Path(w["state_dir"]).resolve()  # O(1)
            if w.get("machine") and run.parent.name == "remote":  # a remote record keeps <run>/remote/<wid>, as fleet_io.report_dir reads it | O(1)
                run = run.parent.parent  # O(1)
            if run != sl:  # another run's worker | O(1)
                continue  # O(1)
        active = w.get("state") in ("busy", "blocked", "stopping")  # O(1)
        for tid in w.get("review") or []:  # O(review)
            if tid not in info:  # O(1)
                continue  # O(1)
            owned = {o: task_paths(info, o) for o in w.get("review") or [] if o in info}  # O(review * len body)
            mine = owned[tid]  # O(1)
            if not active:  # O(1)
                label = str(w.get("task") or w.get("last_task") or "").split(",")[0].strip()  # O(len)
                report = sl / "fleet" / "reports" / f"{label}.json"  # O(1)
                try:  # O(1)
                    files = json.loads(report.read_text(encoding="utf-8")).get("files")  # O(report)
                    mtime = report.stat().st_mtime  # O(1)
                except (OSError, ValueError, AttributeError):  # O(1)
                    continue  # O(1)
                rel = [f[len(str(root)) + 1:] if isinstance(f, str) and f.startswith(str(root) + os.sep) else f for f in files or ()]  # O(files)
                own = [f for f in rel if isinstance(f, str) and owns_match(f, mine)]  # O(files * f)
                own = [f for f in own if all(_fix_pending(root, led, o, [f], mtime) for o, ps in owned.items() if owns_match(f, ps))]  # pending for every reviewed owner of the file | O(files * review * (ledger + f)) + git spawns
                if not own:  # O(1)
                    continue  # O(1)
            for t in info:  # O(n) iterations
                if t == tid or t in done or t in busy or t in out:  # O(1)
                    continue  # O(1)
                shared = shared_paths(task_paths(info, t), mine)  # O(f^2)
                if shared:  # O(1)
                    out[t] = (f"shares {', '.join(shared)} with {tid} under package review ({wid}); offered once {wid} reports and its fixes are committed" if active  # O(f)
                              else f"shares {', '.join(shared)} with {tid} under package review ({wid} reported; run commit_task {tid} for its fixes)")  # O(f)
    return out  # O(n)


def csv(value: str | None) -> list[str]:  # O(len)
    return [x.strip() for x in (value or "").split(",") if x.strip()]  # O(len)


def task_ids(value: str | None) -> list[str]:  # O(len) | ids split on commas and whitespace, no empties or repeats, in order
    return list(dict.fromkeys((value or "").replace(",", " ").split()))  # O(len)


def unknown_ids(ids: Iterable[str], graph: Container[str]) -> list[str]:  # O(ids)
    return [i for i in ids if i not in graph and i != "T0"]  # O(ids)


def warn_unknown(flag: str, ids: Iterable[str], graph: Container[str]) -> None:  # O(ids)
    for i in unknown_ids(ids, graph):  # O(ids)
        print(f"warning: --{flag}: {i} is not a task of the plan", file=sys.stderr)  # O(1)


def print_unstable(blocked: Mapping[str, str]) -> None:  # O(blocked)
    for t, why in blocked.items():  # O(blocked)
        print(f"unstable={t} {why}; rerun sl plan_tools lint --stable", file=sys.stderr)  # O(1)


def draft_blocked(graph: Mapping[str, list[str]], status: Mapping[str, str] | None) -> set[str]:  # O(n + e)
    """Draft tasks plus every task that depends on one, directly or transitively."""
    blocked = {t for t in graph if (status or {}).get(t) == "draft"}  # O(n)
    changed = True  # O(1)
    while changed:  # O(n) rounds worst case
        changed = False  # O(1)
        for t, deps in graph.items():  # O(n + e) per round
            if t not in blocked and any(d in blocked for d in deps):  # O(deps)
                blocked.add(t)  # O(1)
                changed = True  # O(1)
    return blocked  # O(1)


def ready_tasks(graph: Mapping[str, list[str]], times: Mapping[str, float], committed: Iterable[str], running: Collection[str], cap: int, status: Mapping[str, str] | None = None, stable: Container[str] | None = None, held: Container[str] | None = None) -> list[str]:  # O(n*(n + e) + R log R) worst case (draft closure); O(n + e + R log R) without drafts
    free = cap - len(running)  # O(1)
    if free <= 0:  # O(1)
        return []  # O(1)
    done, busy = set(committed), set(running)  # O(c)
    blocked = draft_blocked(graph, status)  # O(n + e) per round
    ready = [t for t, deps in graph.items()  # O(n + e)
             if t not in done and t not in busy and t not in blocked and all(d in done for d in deps)  # O(1)
             and (stable is None or t in stable)  # O(1) stable.json ANDed with the draft filter
             and not (held and t in held)]  # O(1) a held task waits for a human step
    order = {t: i for i, t in enumerate(graph)}  # O(n)
    ready.sort(key=lambda t: (-times.get(t, DEFAULT_TIME), order[t]))  # O(R log R)
    return ready[:free]  # O(cap)


def main(argv: Sequence[str] | None = None) -> int:  # O(L + n + e + R log R) + process spawn
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])  # O(1)
    ap.add_argument("--plan")  # O(1)
    ap.add_argument("--committed", default="")  # O(1)
    ap.add_argument("--running", default="")  # O(1)
    ap.add_argument("--cap", type=int, default=10)  # O(1)
    a = ap.parse_args(argv)  # O(1)
    try:  # O(1)
        a.plan = str(sibling("plan_tools").resolve_plan(a.plan)) if a.plan else default_plan()  # O(d)
    except sibling("plan_tools").PlanError as exc:  # O(1)
        die(exc)  # O(1)
    graph = taskgraph(a.plan)  # O(n + e) + process spawn
    status = taskgraph_full(a.plan).get("status", {})  # O(1) memoized
    info = parse_plan(a.plan)  # O(L)
    times = {t: (info[t]["est_time"] if t in info and info[t]["est_time"] is not None  # O(n)
                 else DEFAULT_TIME) for t in graph}  # O(1)
    state = sibling("state")  # O(1)
    held = held_tasks(state.plan_dir(a.plan) / "progress.md")  # O(ledger)
    done, busy = task_ids(a.committed), task_ids(a.running)  # O(len)
    held = {**review_held(a.plan, state.plan_dir(a.plan), done, busy, ledger=state.plan_dir(a.plan) / "progress.md"), **held}  # a ledger hold wins | O(L + w * n * f^2)
    warn_unknown("committed", done, graph)  # O(c)
    warn_unknown("running", busy, graph)  # O(c)
    for t in ready_tasks(graph, times, done, busy, a.cap, status,  # O(cap) iterations after O(n + e + R log R) ready_tasks
                         stable_filter(a.plan, done), held):  # O(S + c)
        print(t)  # O(1)
    for t, r in held.items():  # O(h)
        if t not in done:  # O(1)
            print(f"held={t} {r}", file=sys.stderr)  # O(1)
    print_unstable(stable_blocked(a.plan, graph, done, busy, status, held))  # O(n + e + S)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
