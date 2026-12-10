"""The run ledger's task records the workflow tools share: ledger names, Also-touches grants, running briefs (moved from commit_task, W3-A).

commit_task re-exports every name, so flat callers keep `commit_task.<name>`.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core.plan import Task  # noqa: E402
from superlite.core.stores.ledger import append_ledger, committed_tasks  # noqa: E402,F401 | the ledger store: one namespace for run_tests' `ct.<name>`
from superlite.plan import next_tasks as nt  # noqa: E402
from pool import currents  # noqa: E402


DEFAULT_LEDGER = ".superlite/progress.md"


DEFAULT_LOG = ".superlite/incidents.jsonl"


def git(*args: str, check: bool = True, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    r = subprocess.run(["git", *args], capture_output=True, text=True,
                       encoding="utf-8", env=env)
    if check and r.returncode != 0:
        nt.die(f"git {' '.join(args[:2])} failed: {(r.stderr or r.stdout).strip()}", 1)
    return r


def setup_exclude() -> bool:
    """Add `.superlite/` to the repo's .git/info/exclude (idempotent); True if it did."""
    r = git("rev-parse", "--git-path", "info/exclude", check=False)
    if r.returncode != 0 or not r.stdout.strip():
        return False
    p = Path(r.stdout.strip())
    try:
        old = p.read_text(encoding="utf-8") if p.exists() else ""
        if any(ln.strip() in (".superlite", ".superlite/") for ln in old.splitlines()):
            return False
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write(("" if not old or old.endswith("\n") else "\n") + ".superlite/\n")
    except OSError:
        return False
    return True


ALSO_LINE = re.compile(r"^\s*[-*+]?\s*(?:\*\*)?Ruling:(?:\*\*)?\s*([A-Z]{1,3}\d+[A-Za-z]?) also commits (?:`([^`]+)`|(\S+)) - ")


def ledger_name(path: str) -> str:
    """`path` as an `also commits` ledger line names it: backticked when it holds whitespace (#1214), else bare."""
    return f"`{path}`" if any(ch.isspace() for ch in path) else path


def also_owned(ledger: str | Path) -> dict[str, str]:
    """{file or dir/ entry: task} from `Ruling: Tn also commits F - why` ledger lines; a missing ledger gives {}."""
    p = Path(ledger)
    if not p.exists():
        return {}
    out: dict[str, str] = {}
    for ln in p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n"):
        m = ALSO_LINE.match(ln)
        if m:
            out[m.group(2) or m.group(3)] = m.group(1)
    return out


def add_also_owns(info: dict[str, dict[str, Any]], ledger: str | Path) -> None:
    """Append to each task's owns, once each: its recorded --also entries, its plan `**Also-touches:**` files, then the in-repo targets of its owned symlinks; ids not in the plan are ignored."""
    for entry, tid in also_owned(ledger).items():
        if tid in info and entry not in info[tid]["owns"]:
            info[tid]["owns"] = info[tid]["owns"] + [entry]
    for tid, t in info.items():
        for entry in nt.parse_owns(nt._field(t.get("body", ""), "Also-touches")):
            if entry not in t["owns"]:
                t["owns"] = t["owns"] + [entry]
    cwd = os.path.realpath(".")
    for t in info.values():
        for entry in list(t["owns"]):
            bare = entry.rstrip("/")
            if not bare or not os.path.islink(bare):  # lstat
                continue
            rel = os.path.relpath(os.path.realpath(bare), cwd)
            if rel == "." or rel == ".." or rel.startswith(".." + os.sep) or os.path.isabs(rel):  # target outside the cwd
                continue
            target = Path(rel).as_posix() + ("/" if entry.endswith("/") else "")
            if target not in t["owns"]:
                t["owns"] = t["owns"] + [target]


def _rel(f: str) -> str:
    """Repo-relative posix form of an --also path (`./x`, absolute under the cwd)."""
    f = f.replace("\\", "/")
    try:
        if os.path.isabs(f):
            f = os.path.relpath(f, os.getcwd()).replace("\\", "/")
    except ValueError:
        pass
    return os.path.normpath(f).replace("\\", "/")


def others_running(pool_path: str | Path, tids: Collection[str]) -> list[str]:
    """Tasks that busy pool agents are working on, other than `tids`; [] when the pool is missing or unreadable."""
    try:
        pool = json.loads(Path(pool_path).read_text(encoding="utf-8"))
        agents = pool.get("agents", [])
        return sorted({t for ag in agents if ag.get("busy") for t in currents(ag)
                       if t not in tids})
    except (OSError, ValueError, AttributeError, TypeError):
        return []


BRIEF_ROLES = ("fixer", "package-reviewer", "writer")  # the editing roles whose briefs hold files (not implementer, lead, research, final-reviewer)


def busy_briefs(sd: str | Path, me: str | None, roles: Collection[str] | None = None) -> dict[str, tuple[str, str]]:  # file reads; {worker id: (task label, brief text)} of busy fixer/package-reviewer/writer workers (only `roles` of them when given)
    from superlite.core.stores import fleet as fleet_state  # lazy
    out: dict[str, tuple[str, str]] = {}
    try:  # an unreadable fleet.json holds nothing
        workers = fleet_state.load(sd).get("workers") or {}
        for wid, w in workers.items():
            role, label = w.get("role"), w.get("task")
            if w.get("state") != "busy" or wid == me or not role or role in ("implementer", "lead") or not label:
                continue
            if role not in BRIEF_ROLES or (roles is not None and role not in roles):  # read-only roles (research, final-reviewer) hold nothing: their briefs name files they never edit
                continue
            stored = w.get("brief")
            paths = ([Path(stored)] if isinstance(stored, str) and stored else []) + [Path(sd) / "briefs" / f"{label}.md", Path(sd) / "briefs" / f"{str(label).replace(',', '-')}.md"]
            brief = next((p for p in paths if p.is_file()), None)
            if brief is not None:
                out[wid] = (label, brief.read_text(encoding="utf-8", errors="replace"))
    except (OSError, AttributeError, TypeError):
        return {}
    return out


EDITOR_ROLES = ("", "implementer", "fixer", "package-reviewer", "writer")  # busy workers that edit files


def names_task(label: str, tid: str) -> bool:  # True when a worker's task label names tid as a whole word
    return bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(tid) + r"(?![A-Za-z0-9])", label))


def task_running(sd: Path, pool_path: str, tid: str) -> bool:
    """True when a busy pool agent's `current` lists `tid`, or a busy editing fleet worker's task label names it; unreadable files count as not running."""
    if tid in others_running(pool_path, []):
        return True
    from superlite.core.stores import fleet as fleet_state  # lazy
    try:  # an unreadable fleet.json runs nothing
        return any(w.get("state") == "busy" and (w.get("role") or "") in EDITOR_ROLES and names_task(str(w.get("task") or ""), tid)
                   for w in (fleet_state.load(sd).get("workers") or {}).values())
    except (OSError, ValueError, AttributeError, TypeError):
        return False


def report_files(sd: str | Path, tid: str) -> list[str]:  # the `files` of tid's newest fleet report (label names tid), [] when none
    best = None  # (mtime, files)
    for p in (Path(sd) / "fleet" / "reports").glob("*.json"):
        try:
            rep = json.loads(p.read_text(encoding="utf-8"))
            when = p.stat().st_mtime
        except (OSError, ValueError):
            continue
        if not isinstance(rep, dict) or tid not in [x.strip() for x in str(rep.get("label") or "").split(",")]:
            continue
        if best is None or when > best[0]:
            best = (when, rep.get("files"))
    files = best[1] if best else None
    return [_rel(x) for x in files if isinstance(x, str)] if isinstance(files, list) else []


def brief_names(text: str, f: str) -> bool:
    return re.search(r"(?<![\w./-])" + re.escape(f) + r"(?![\w/-])", text) is not None


def also_touches(task: Task) -> list[str]:
    """The task's `**Also-touches:**` files as `commit_task.add_also_owns` reads them, minus repeats and files it owns."""
    out: list[str] = []
    for f in nt.parse_owns(nt._field(task.text, "Also-touches")):
        if f not in out and f not in task.owns:
            out.append(f)
    return out


