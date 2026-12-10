"""The plan_tools helpers the orchestrator layer calls: --plan anchoring, sent.json records, the mechanical-task check, pin lint.

plan_tools re-exports every name, so flat callers keep `plan_tools.<name>`.
"""
from __future__ import annotations

import difflib
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core import jsonfile  # noqa: E402
from superlite.core import state  # noqa: E402
from superlite.core.plan import Issue, parse_signature, parse_taskgraph, pin_files, Plan, PlanError, strip_ticks, Task  # noqa: E402
from superlite.plan.graph import ancestors, hard_edges  # noqa: E402


def anchor_plan(value: str, cwd: str | None = None) -> str:
    """A relative --plan that names nothing at cwd, resolved at the enclosing checkout's top (a bare `.superlite`: the nearest run, #707); else unchanged. Creates nothing (#998)."""
    if not value or os.path.isabs(value):
        return value
    base = Path(cwd) if cwd else state._abs(".")
    if (base / value).exists():
        return value
    top = state.git_root(base)
    if os.path.normpath(value) == ".superlite":
        for d in (base, *base.parents):
            if state.holds_run_state(d / ".superlite"):
                return str(d / ".superlite")
            if d == top or top is None:
                break
        return value
    if top is not None and (top / value).exists():
        return str(top / value)
    return value


def testcmd_doc_ext() -> tuple[str, ...]:  # testcmd imported lazily, as tests_issues does
    from superlite.testing import testcmd  # lazy
    return tuple(testcmd.DOC_EXT)


def testcmd_task_command(tests_field: str) -> str | None:
    from superlite.testing import testcmd  # lazy
    return testcmd.task_command(tests_field)


def not_mechanical_reasons(task: Task, focus: dict[str, set[str]]) -> list[str]:
    feats = task.explicit_features
    why: list[str] = []
    if feats.get("loc", 0) > 150:
        why.append(f"LOC owned {feats['loc']} > 150")
    if feats.get("components", 0) > 2:
        why.append(f"Components {feats['components']} > 2")
    if feats.get("tests") == "slow":
        why.append("Tests: slow")
    parts = {seg.lower() for o in task.owns for seg in re.split(r"[/.]", o)}
    hard = sorted({c for pkg, cases in focus.items() if pkg in parts for c in cases}
                  & {"deep", "numeric", "state", "protocol"})
    if hard:
        why.append(f"Review Focus has {', '.join(hard)}")
    txt = task.text
    named = (re.search(r"\btest_\w+", txt)
             and re.search(r"==|\bassert\b|\bexpect|->|\breturns?\b", txt, re.I))
    docs_cmd = False
    if task.owns and all(o.lower().endswith(testcmd_doc_ext()) for o in task.owns):
        docs_cmd = bool(testcmd_task_command(task.field_text("tests")))
    if not (re.search(r"test code", txt, re.I) or named or docs_cmd):
        why.append("no test code or contract with exact inputs and outputs")
    return why


def drop_sent(sl_dir: Path, task_ids: list[str]) -> bool:  # remove the sent records of these tasks (#1697); creates nothing, never raises; False when the records could not be read or rewritten
    return _rewrite_sent(sl_dir, "drop_sent", lambda cur: {k: v for k, v in cur.items() if k not in task_ids})


def restore_sent(sl_dir: Path, before: dict[str, Any]) -> bool:  # put back the records a drop_sent removed, in their old order; a record written since wins
    return _rewrite_sent(sl_dir, "restore_sent", lambda cur: {**before, **cur})


def _rewrite_sent(sl_dir: Path, who: str, change: Callable[[dict[str, Any]], dict[str, Any]]) -> bool:  # read, change and replace sent.json under its lock; a file that is not a JSON object stays as it is
    try:
        sl_dir = Path(sl_dir)
        if not (sl_dir / "sent.json").exists():
            return True
        with open(sl_dir / "sent.json.lock", "a", encoding="utf-8") as lock:
            try:
                import fcntl  # lazy: plan_tools also loads where fcntl is missing
                fcntl.flock(lock, fcntl.LOCK_EX)  # released on close
            except ImportError:
                pass
            out = sl_dir / "sent.json"
            tmp = sl_dir / f"sent.json.{os.getpid()}.tmp"
            try:
                records = json.loads(out.read_bytes())
            except FileNotFoundError:
                return True
            if not isinstance(records, dict):
                print(f"{who}: {out} is not a JSON object", file=sys.stderr)
                return False
            tmp.write_text(json.dumps(change(records), indent=1) + "\n", encoding="utf-8")
            os.replace(tmp, out)
        return True
    except (OSError, ValueError) as e:
        print(f"{who}: {e}", file=sys.stderr)
        return False


def pin_owners(plan: Plan, pins: list[str]) -> dict[str, list[str]]:  # pin path -> non-draft tasks whose Owns covers it, as dispatch matches
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import next_tasks  # lazy
    tasks = [t for t in plan.tasks if t.status != "draft"]
    return {f: [t.id for t in tasks if next_tasks.owns_match(f, t.owns)] for f in pins}


def wait_ancestors(plan: Plan, graph: dict[str, list[str]]) -> dict[str, set[str]]:  # ancestors over the edges dispatch waits for
    hard = hard_edges(plan)
    w0_off = plan.header_wave0_off()  # no Wave 0 skeleton stubs the interface, so the consumer waits

    def waits(d: str, tid: str) -> bool:  # dispatch may start tid beside d when d only hands it an interface
        if (d, tid) in hard or d not in plan.by_id or tid not in plan.by_id or w0_off or plan.by_id[d].repo:
            return True
        return not {sig_text(i) for i in plan.by_id[tid].consumes} & {sig_text(i) for i in plan.by_id[d].produces}

    return ancestors({tid: [d for d in deps if waits(d, tid)] for tid, deps in graph.items()})


def pin_lint(plan: Plan, root: Path | None) -> list[Issue]:  # #1514: source changes wait for the task that writes the pin
    pins = plan.header_pin()
    if not pins:
        return []
    owned = pin_owners(plan, pins)
    import next_tasks  # pin_owners put SCRIPT_DIR on the path
    import testcmd  # lazy

    def is_pin(entry: str) -> bool:  # either way: the entry lies under a pin, or holds one
        return next_tasks.owns_match(entry, pins) or any(next_tasks.owns_match(f, [entry]) for f in pins)

    sources: dict[str, str] = {}  # task id -> the first source path in its Owns
    for t in plan.tasks:
        if t.status != "draft":
            src = next((o for o in t.owns if not is_pin(o) and not testcmd.is_test_path(o)), None)
            if src:
                sources[t.id] = src
    out = [Issue(f"PIN: {f} is a pin file but no task owns it and it does not exist", sources, "task" if sources else "plan")
           for f, ids in owned.items() if not ids and root is not None and not (root / f).exists()]
    owners = list(dict.fromkeys(i for ids in owned.values() for i in ids))
    if len(owners) > 1:
        out.append(Issue(f"PIN: pin files are owned by {', '.join(owners)}; one pin task owns them all", owners))
    if len(owners) != 1:
        return out
    pin = owners[0]
    if pin in sources:
        out.append(Issue(f"PIN: {pin} is the pin task but also changes {sources[pin]}; move that change into a task that depends on {pin}", [pin]))
    try:
        graph = parse_taskgraph(plan)
    except PlanError:  # lint_plan reports the taskgraph itself
        return out
    reach = ancestors(graph)
    sure = wait_ancestors(plan, graph)
    for tid in sources:
        if tid == pin or pin in sure.get(tid, set()):
            continue
        why = (f"reaches the pin task {pin} only through edges dispatch may skip" if pin in reach.get(tid, set())
               else f"changes {sources[tid]} but does not depend on the pin task {pin}")
        out.append(Issue(f"PIN: {tid} {why}; add {pin} --> {tid} to the taskgraph", [tid]))
    return out


class PinReport(NamedTuple):  # the review packet's Pin section (#1514)
    lines: list[str]  # the section, heading first, a blank line last; [] without a `**Pin:**` line
    open: int  # pin files changed after the pin, missing, without a pin point, or a failed check
    ruled: int  # pin files with an open status cleared by a `Ruling: pin <file> - <why>` line
    files: int = 0  # pin files the plan names


PIN_HEAD = "## 0d. Pin (tests that hold the behaviour; a pin file changed after the pin without a ruling is a finding)"


PIN_COMMIT_RE = re.compile(r"^\s*(?:[-*+]\s*)?commit\s+(\S+)\s+([0-9a-f]{7,40})\b", re.M)  # ledger `- commit Tn <sha>`


PIN_START_RE = re.compile(r"^\s*(?:[-*+]\s*)?start\s+([0-9a-f]{7,40})\b", re.M)  # ledger `- start <sha>`


PIN_RULING_RE = re.compile(r"Ruling:\s*pin\s+`?([^\s`]+)`?\s+-\s+(.+?)\s*$", re.M)  # `Ruling: pin <file> - <why>`


class PinCheckError(Exception):  # a git call the pin check needs failed
    pass


def _pin_git(root: Path, *args: str) -> bytes:  # 1 git spawn; stdout, or PinCheckError
    try:
        r = subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PinCheckError(f"git {args[0]}: {exc.__class__.__name__}") from exc
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise PinCheckError(f"git {' '.join(args[:3])} exited {r.returncode}{': ' + err[-1] if err else ''}")
    return r.stdout


def _pin_blob(root: Path, sha: str, rel: str) -> bytes | None:  # 2 git spawns; the file at sha, None when absent there
    if not _pin_git(root, "ls-tree", sha, "--", rel).strip():
        return None
    return _pin_git(root, "show", f"{sha}:{rel}")


def _pin_counts(old: bytes, new: bytes) -> tuple[int, int]:
    a = old.decode("utf-8", "replace").splitlines(keepends=True)
    b = new.decode("utf-8", "replace").splitlines(keepends=True)
    ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    diff = [op for op in ops if op[0] != "equal"]
    return sum(j2 - j1 for _, _, _, j1, j2 in diff), sum(i2 - i1 for _, i1, i2, _, _ in diff)


def _pin_status(root: Path, rel: str, sha: str, task: bool, pins: list[str], rulings: dict[str, str]) -> tuple[str, int, int]:
    import next_tasks  # pin_owners put SCRIPT_DIR on the path
    import testcmd  # lazy
    path = root / rel
    if not path.is_file():
        return "missing", 1, 0
    note = ""
    blob = _pin_blob(root, sha, rel)
    if blob is None and task:
        return f"no pin point (not in {sha[:10]})", 1, 0
    if blob is None:  # a new pin file: pinned at the first commit after the point that adds it
        added = _pin_git(root, "log", "--reverse", "--diff-filter=A", "--format=%H", f"{sha}..HEAD", "--", rel).decode().split()
        if not added:
            return "no pin point (not committed)", 1, 0
        names = _pin_git(root, "diff", "--name-only", sha, added[0]).decode("utf-8", "replace").splitlines()
        if any(n and not testcmd.is_test_path(n) and not next_tasks.owns_match(n, pins) for n in names):
            return f"no pin point (source changed with or before the pin in {added[0][:10]})", 1, 0
        blob = _pin_blob(root, added[0], rel) or b""
        note = f" (pinned at {added[0][:10]}, the commit that added it)"
    disk = path.read_bytes()  # content, never the index: a shadow checkpoint leaves the file untracked
    if disk == blob:
        return "unchanged" + note, 0, 0
    if rel in rulings:
        return f"changed, ruled: {rulings[rel]}", 0, 1
    add, rem = _pin_counts(blob, disk)
    return f"changed after the pin (+{add} -{rem})" + note, 1, 0


def _pin_none(pins: list[str], why: str, rulings: dict[str, str]) -> PinReport:
    lines = [f"- {f}: no pin point ({why})" + (f", ruled: {rulings[f]}" if f in rulings else "") for f in pins]
    return PinReport([PIN_HEAD, "Pin point: none", *lines, ""], sum(f not in rulings for f in pins), sum(f in rulings for f in pins), len(pins))


def pin_section(plan_path: Path, root: Path, base: str | None, ledger: Path) -> PinReport:
    try:
        text = Path(plan_path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):  # pt_review read it already; no plan text, no pin list
        return PinReport([], 0, 0)
    pins = pin_files(text)
    if not pins:
        return PinReport([], 0, 0)
    root = Path(root)
    try:
        led = ledger.read_text(encoding="utf-8", errors="replace") if ledger.is_file() else ""
        rulings: dict[str, str] = {}
        for m in PIN_RULING_RE.finditer(text + "\n" + led):
            rulings.setdefault(m.group(1), m.group(2))
        owned = pin_owners(Plan(text, Path(plan_path)), pins)
        owners = list(dict.fromkeys(i for ids in owned.values() for i in ids))
        if len(owners) > 1:
            return _pin_none(pins, f"owned by {', '.join(owners)}", rulings)
        if owners:  # the pin point is the pin task's first commit; a later fix commit under it is a change
            commits: dict[str, str] = {}
            for m in PIN_COMMIT_RE.finditer(led):
                commits.setdefault(m.group(1), m.group(2))
            if owners[0] not in commits:
                return _pin_none(pins, f"{owners[0]} has no commit in the ledger", rulings)
            ref, label = commits[owners[0]], owners[0]
        else:
            start = PIN_START_RE.search(led)
            ref, label = base or (start.group(1) if start else ""), "base"
            if not ref:
                return _pin_none(pins, "no --base and no start line in the ledger", rulings)
        sha = _pin_git(root, "rev-parse", "--verify", "-q", ref + "^{commit}").decode().strip()
        lines, n_open, n_ruled = [PIN_HEAD, f"Pin point: {label} {sha[:10]}"], 0, 0
        for f in pins:
            status, o, r = _pin_status(root, f, sha, bool(owners), pins, rulings)
            if o and f in rulings:  # a ruling clears every open status of its file
                status, o, r = f"{status}, ruled: {rulings[f]}", 0, 1
            lines.append(f"- {f}: {status}")
            n_open, n_ruled = n_open + o, n_ruled + r
        return PinReport([*lines, ""], n_open, n_ruled, len(pins))
    except (PinCheckError, OSError) as exc:
        return PinReport([PIN_HEAD, f"- pin check failed: {exc}", ""], 1, 0, len(pins))


def load_coverage() -> ModuleType:  # after the first call; the PyPI `coverage` package may already own sys.modules["coverage"]
    """Load this directory's coverage.py under the private name sl_coverage, so a same-named installed package never shadows it."""
    mod = sys.modules.get("sl_coverage")
    if mod is None:
        spec = importlib.util.spec_from_file_location("sl_coverage", Path(__file__).with_name("coverage.py"))
        assert spec is not None and spec.loader is not None  # a .py path always has a loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules["sl_coverage"] = mod
        spec.loader.exec_module(mod)
    return mod


def sig_line(sig: dict[str, Any]) -> str:
    return f"{sig['name']}({sig['args']})" + (f" -> {sig['ret']}" if sig["ret"] else "")


def sig_text(item: str) -> str:
    sig = parse_signature(item)
    if not sig:
        return re.sub(r"\s+", " ", strip_ticks(item)).strip()
    return sig_line(sig)


def task_interface(task: Task) -> dict[str, Any]:
    return {"consumes": [sig_text(i) for i in task.consumes], "produces": [sig_text(i) for i in task.produces]}


def wave0_off(plan_path: str | Path) -> bool:  # the plan header says `**Wave0:** none`
    try:
        return Plan.load(str(plan_path)).header_wave0_off()
    except (OSError, ValueError):
        return False


def block_hash(task: Task) -> str:  # whitespace-insensitive digest of one task block
    return hashlib.sha1(" ".join(task.text.split()).encode("utf-8")).hexdigest()[:12]


def _sent_records(path: Path) -> dict[str, Any]:  # sent.json as a dict; a missing, corrupt or non-dict file is {}
    return jsonfile.read_object(path)


def record_sent(sl_dir: Path, plan_path: str, task_ids: list[str]) -> None:  # the block and interface of each task as sent (#1315); never raises
    try:
        plan = Plan.load(plan_path)
        new = {t: {"block": block_hash(plan.by_id[t]), "interface": task_interface(plan.by_id[t])} for t in task_ids if t in plan.by_id}
        sl_dir = Path(sl_dir)
        sl_dir.mkdir(parents=True, exist_ok=True)
        with jsonfile.locked(sl_dir / "sent.json.lock"):  # read, merge and replace as one step
            out = sl_dir / "sent.json"
            jsonfile.write_atomic(out, json.dumps({**_sent_records(out), **new}, indent=1) + "\n", mkdir=False)
    except (OSError, ValueError, PlanError) as e:  # a failed record never fails a send
        print(f"record_sent: {e}", file=sys.stderr)


