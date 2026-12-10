#!/usr/bin/env python3
"""Commit one or more tasks: stage only each task's Owns files, block anything else.

    commit_task.py Tn [Tm ...] [--plan P] [--ledger .superlite/progress.md]
                      [--log .superlite/incidents.jsonl] [--allow-other-tasks]
                      [--also FILE ... --ruling TEXT]
                      [--dispatch [--pool .superlite/pool.json] [--running T3] [--cap 10] [--batch N]]

A checkpointed task's test tree (.superlite/trees/Tn) is dropped unless a run uses it (#614).
Several ids commit in order in one process (one plan parse, one exclude check). Output:
the SHA for one task; `Tn <sha>` per task for several (each followed by `Tn: probe files committed: F ... (a background probe_run wrote them; only if ruled no defect: sl probe_run --dismiss ID --plan P; a test for a fixed defect stays)` when its new checkpoint took generated `tests/regression/test_probe_*.py` or `_probe_adapter.py` files); `Tn: no change since its last checkpoint <sha>` for a task
re-run with no change since its own checkpoint (no new commit, no probe or seam check). A task that is not checkpointed prints `Tn FAILED: <reason>`
(one task or several) and the call exits non-zero. Each committed
task's agent in the pool (`current: Tn`) gets `current` cleared, `busy: false`, and Tn in
its `tasks`. `--dispatch` then prints `next:` and the `dispatch` lines (ready tasks and
agents) for the updated ledger, with the run's batch setting (`--batch`, else the plan's experiment claim, as
`dispatch` does); a dispatch failure only warns, the commits stand. (5) A `--plan` naming a run folder resolves to its plan file (`orchestrator.plan_file`; none: exit 2).
(6) With `--dispatch` and fleet on, one `review: Tn (why); run sl fleet spawn --for-review Tn --plan P` line per task this call committed that `fleet_io.review_hints` lists.
(7) Refuses while .superlite/render-edits.json lists applied render edits (B118 follow-up).
(8) A new checkpoint of a task whose fleet report shows no red run (`fleet_io.red_gap`) prints `Tn: no red run (why); its review must prove each new test can fail` on stderr (#606).

`--also FILE` (several tasks: the first gets the files; needs `--ruling TEXT`) commits FILE with that task though
another task owns it or nobody does, and writes `- Ruling: Tn also commits FILE - TEXT` to
the ledger, after which that task owns FILE for the rest of the run; a FILE with no change is noted on stderr and ignored. The commit message is
`autocommit.subject()`: `KEY Tn: title` with a `**Ticket:** KEY` (the task's own, else the plan header's), or the plan's subject template.
With autocommit on, the run's stored trailer lines (`sl autocommit trailers`) end the commit message (#1218), and the commit
holds only the task's own paths: a file someone else staged stays staged (during a merge or cherry-pick git commits the whole index, so a file already staged outside the task's fails the task).
A FILE holding whitespace is backticked in its ledger line (#1214).

Default is checkpoint mode: instead of committing, a shadow commit (never on HEAD, the
branch or the user's index) is stored under refs/superlite/<run>/<Tn> and its SHA is what
the ledger, probes and seam checks use; `sl autocommit on` (or SUPERLITE_AUTOCOMMIT=1)
makes real commits.

Files outside Owns: a task's plan `**Also-touches:**` files and the in-repo targets of its owned symlinks count as owned (run_tests --task syncs the same set); `--claim` prints `next: commit_task Tn --plan P (a claim commits nothing; it records the ruling)` after its claim lines, or, when Tn is running (busy in pool.json or fleet.json), `next: commit_task Tn --plan P once Tn reports DONE (a claim commits nothing; Tn is still running)`.

Steps: scope check (a change outside every task's Owns blocks the commit and is logged as an incident when it was dirty
before the run (stable.json `baseline_dirty`) or the run recorded no baseline; with a baseline, any other such file is
unrelated to the task: it is left uncommitted and listed as `left uncommitted (outside every Owns): F`; files another
task owns are left uncommitted; when its owner is committed and not running and the file changed after the newest
checkpoint, `left uncommitted (owned by T2, changed after its checkpoint; run commit_task T2): F` says so. A changed file another task owns that Tn's fresh fleet report lists (or that nothing but Tn can have written) fails `Tn FAILED: edits F owned by Tm` with a `next: ... --also F --ruling` line (#907). A file another task claims (`--also` or `--claim` ruling) prints nothing when its claimer is in this call or the file equals the newest checkpoint, else `left uncommitted (claimed by T2, changed after its checkpoint; run commit_task T2): F` (claimer committed, not running) or `left uncommitted (claimed by T2; commit_task T2 commits it once T2 is done): F`. Each stderr note
prints once per call, not once per task). A file this task owns that a running sibling (busy in pool.json, outside this call) also owns and that
differs from the newest checkpoint is held out: one `left uncommitted (shared with running T2; commit_task T1 again once it is done): F` note per task;
a task left with nothing fails `nothing to commit; held for running T2: F`; --also files and the Wave 0 task are never held, py_compile plus an import check on each touched .py file (a file under a `fixtures/` folder is a data script and is skipped, noted `import check skipped (fixture): F`; a `__main__.py` is compiled but not imported, noted `import check skipped (__main__ runs the program): F`; an import that blocks fails `import F:0 TimeoutExpired: import did not finish in N s ...` naming the file, `SUPERLITE_IMPORT_TIMEOUT` (seconds) overrides the 120 s limit; a ModuleNotFoundError for a package found in the repo outside the import roots names the `"pythonpath"` fix; #1068: the check runs under the project's environment, a declared main dependency missing there is the non-blocking note `import warning F:L ... (declared dependency not installed under CMD; environment gap, not blocking)`, a uv environment that never starts the check is `import check not run under CMD: WHY (environment gap, not blocking)`, and a standalone script whose top-level code runs the program is never imported, noted `import check skipped (script: top-level code runs the program): F; #1457: a file whose module-level code starts work (subprocess, os.system and its family, concurrent.futures, threading.Thread, multiprocessing pools, asyncio.run) or calls anything but a setup call outside if __name__ == "__main__" is compiled only, never imported, noted import check skipped (compiled only: <reason>): F`; so is a file whose import would run a work starter (its package `__init__.py` or a project file it imports at module level, at any depth, whose module-level code calls one; a top-level call statement there does not count), noted `compiled only: imports G (<reason>)`; #1174: an import that reaches another pending task's `NotImplementedError: Tn...` stub is the non-blocking note `import warning F:L <error> (import reaches Tn's stub, not blocking)`), commit
with the task title, append the SHA to the progress ledger, then launch in the
background `sl probe_run --commit SHA [--plan P]` and, for every seam of the task graph
(`sl plan_tools taskgraph --format full`) that involves this task and whose both
sides are now committed per the ledger, `sl pt_review contract --plan P --seam
Ta,Tb --log LOG` (mismatches become incidents, a pass logs `verified`). Prints the
SHA, or exits 1 listing the problem files. Without --plan, run it from the repository root; with --plan P it works in the checkout holding P (state.git_root), a P outside any checkout keeps the cwd.

Scope rules: `tests/regression/` (where probe_run writes `test_probe_*.py`) is owned
by whichever task is committing, so the task or review that fixes a defect commits
the regression test it caused. `.superlite/` is never staged and never blocks; add it
to the repo's `.git/info/exclude` at setup (`setup_exclude()` here does it, and
commit_task also does it on every run). Unowned files under the plan's own folder (the
directory of --plan: sibling spec, review) never block and are never staged; owned ones commit.
A tracked, modified (not new, not deleted) file under a `tests/` folder that no task owns stays out of the checkpoint (#1505), also for T0: `left uncommitted (a test outside Tn's Owns; if Tn changed it: commit_task Tn --also F --ruling TEXT): F` on stderr, once per call, only while it differs from the newest checkpoint. `--also`, `--claim` or a ledger ruling commits it. A task left with nothing fails `nothing to commit`.
(10) The `owned by` note prints once at the end of the call, only for a file still differing from the newest checkpoint (a later task of the call may have taken it). A file the task is ruled to commit (`--claim`, earlier `--also`) is never held for a running sibling. A task whose only changes are held files fails `nothing to commit; held for ...` instead of `no change since`. Without --plan the session run's plan (stable.json, pool.json, plan.md of the state folder) is used before .superlite/plan.md.
(11) A changed file a busy package-reviewer's brief scope covers (its `Files in scope:` line through nt.owns_match, else any mention in a brief without that line; not the caller's own) is left uncommitted while it differs from the newest checkpoint, --also and Wave 0 files too (#1097): `left uncommitted (in the review scope of busy W7 (review-T1,T2); commit_task Tn again once it is done): F`; a task left with nothing fails `nothing to commit; held for busy W7: F`. busy_briefs reads only busy fixer, package-reviewer and writer workers (never research or final-reviewer: their briefs name files they do not edit) and finds a brief by the worker's stored `brief` path, then briefs/<label>.md, then the label with commas as dashes.
New tests, deletions and source files still block.
An owned file a checkpoint of this plan holds that git status no longer lists (back to its HEAD content, or a new file deleted) is staged again when it differs from the newest checkpoint; a restored one prints `restored F (back to its HEAD content)` on stderr.
Stdlib only.
"""

# Complexity notation:
# n = tasks in the plan, e = dependency edges, L = plan text size
# m = changed files in the working tree, m_py = touched .py files
# f = Owns paths of this task, o = Owns paths across the whole plan (~n*f)
# s = seams in the task graph (<= e), c = lines in the progress ledger, x = lines in .git/info/exclude
# "process spawn" = fork/exec of git, sl or python; dominates wall time over the O(...) CPU term
from __future__ import annotations  # O(1)

import argparse  # O(1)
import ast  # O(1)
import json  # O(1)
import os  # O(1)
import py_compile  # O(1)
import re  # O(1)
import shlex  # O(1)
import shutil  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import tempfile  # O(1)
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence  # O(1)
from pathlib import Path, PurePosixPath  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import next_tasks as nt  # noqa: E402 | O(1)
import autocommit  # noqa: E402 | O(1)
import finding_check  # noqa: E402 | O(1)
import pyroots  # noqa: E402 | O(1)
import _pyrun  # noqa: E402 | O(1)
from pool import currents  # noqa: E402 | O(1)
import state  # noqa: E402 | O(1)

DEFAULT_LEDGER = ".superlite/progress.md"  # O(1)
DEFAULT_LOG = ".superlite/incidents.jsonl"  # O(1)
IGNORED_PARTS = (".superlite/", "__pycache__/")  # never staged, never blocking | O(1)
SHARED_OWNS = ("tests/regression/",)  # generated probe regression tests: owned by the committer | O(1)
COMMIT_LINE = re.compile(r"^\s*[-*+]?\s*commit\s+([A-Z]{1,3}\d+[A-Za-z]?)\s+[0-9a-f]{7,40}")  # O(1)
SURROGATE = re.compile("[\ud800-\udfff]")  # lone surrogates from argv cannot be written as UTF-8 | O(1)
RESOLVED_STATES = {"fixed", "resolved", "closed", "wontfix", "accepted"}  # O(1)
TASK_ID = re.compile(r"\b[A-Z]{1,3}\d+[A-Za-z]?\b")  # O(1)

IMPORT_TIMEOUT = 120  # seconds one import batch may run unless SUPERLITE_IMPORT_TIMEOUT says otherwise | O(1)
GAP_TAIL = "; environment gap, not blocking)"  # end of an env note about a declared dependency | O(1)
IMPORT_MARK = "@import-check "  # stdout line the driver prints before each import; the last one names a blocking file | O(1)
IMPORT_DRIVER = r"""
# a file inside a package imports by its dotted name from the package base
import importlib, importlib.util, json, os, sys, traceback
sys.dont_write_bytecode = True
root = os.path.abspath(sys.argv[1])
roots = sorted((os.path.abspath(os.path.join(root, r)) for r in json.loads(sys.argv[2])), key=len, reverse=True)
files = sys.argv[3:]
scripts = set(json.loads(os.environ.get("SUPERLITE_IMPORT_SCRIPTS") or "[]"))
file_roots = json.loads(os.environ.get("SUPERLITE_IMPORT_FILE_ROOTS") or "{}")
extra = []
sys.path.insert(0, root)
if os.path.isdir(os.path.join(root, "src")):
    sys.path.insert(1, os.path.join(root, "src"))
for r in roots:
    sys.path.append(r)
failures = []
for rel in files:
    own = [os.path.abspath(os.path.join(root, r)) for r in file_roots.get(rel, [])]
    if own != extra:  # other roots: the previous file's go, and the modules loaded from them
        for r in extra:
            if r in sys.path:
                sys.path.remove(r)
            for k in [k for k, m in sys.modules.items() if (getattr(m, "__file__", None) or "").startswith(r + os.sep)]:
                del sys.modules[k]
        extra = own
        for i, r in enumerate(extra):
            sys.path.insert(i, r)
    path = os.path.join(root, rel)
    parts = rel.replace("\\", "/")[:-3].split("/")
    under = [r for r in sorted(roots + extra, key=len, reverse=True) if os.path.abspath(path).startswith(r + os.sep)]
    if under:
        parts = os.path.relpath(path, under[0])[:-3].replace("\\", "/").split("/")
    elif parts[0] == "src" and os.path.isdir(os.path.join(root, "src")):
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    base = os.path.dirname(os.path.abspath(path))
    while (os.path.isfile(os.path.join(base, "__init__.py")) and base != os.path.abspath(root)
           and base != os.path.dirname(base)):
        base = os.path.dirname(base)
    dotted = []
    if base != os.path.dirname(os.path.abspath(path)):
        dotted = os.path.relpath(path, base)[:-3].replace("\\", "/").split("/")
        if dotted[-1] == "__init__":
            dotted = dotted[:-1]
    print("@IMPORT_MARK@" + rel, flush=True)
    named = bool(parts and all(p.isidentifier() for p in parts)) or bool(dotted and all(p.isidentifier() for p in dotted))
    if named and rel in scripts:
        failures.append({"file": rel, "skip": "script: top-level code runs the program"})
        continue
    try:
        if parts and all(p.isidentifier() for p in parts):
            importlib.import_module(".".join(parts))
        elif dotted and all(p.isidentifier() for p in dotted):
            top = dotted[0]
            cached = sys.modules.get(top)
            if cached is not None and not any(os.path.abspath(q) == os.path.join(base, top)
                                              for q in getattr(cached, "__path__", [])):
                # a same-named package from another base: forget it, this file's base wins
                for k in [k for k in sys.modules if k == top or k.startswith(top + ".")]:
                    del sys.modules[k]
                if base in sys.path:
                    sys.path.remove(base)
                sys.path.insert(0, base)
            elif base not in sys.path:
                sys.path.append(base)
            importlib.import_module(".".join(dotted))
        else:
            failures.append({"file": rel, "skip": True})
            continue
    except BaseException as e:
        line = 0
        for fr in traceback.extract_tb(e.__traceback__):
            if os.path.abspath(fr.filename) == os.path.abspath(path):
                line = fr.lineno
        failures.append({"file": rel, "line": line,
                         "error": f"{type(e).__name__}: {e}"[:150]})
print(json.dumps(failures))
""".replace("@IMPORT_MARK@", IMPORT_MARK)  # O(len driver)


def git(*args: str, check: bool = True, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:  # O(output) + process spawn
    r = subprocess.run(["git", *args], capture_output=True, text=True,  # O(output) + process spawn
                       encoding="utf-8", env=env)  # O(1)
    if check and r.returncode != 0:  # O(1)
        nt.die(f"git {' '.join(args[:2])} failed: {(r.stderr or r.stdout).strip()}", 1)  # O(output)
    return r  # O(1)


def index_entries(paths: list[str]) -> dict[str, list[str]]:  # O(index entries under paths) + process spawn; path -> its `<mode> <id> <stage>\t<path>` records (several when conflicted)
    out: dict[str, list[str]] = {}  # O(1)
    if not paths:  # no pathspec would list the whole index | O(1)
        return out  # O(1)
    for rec in git("--literal-pathspecs", "ls-files", "-s", "-z", "--", *paths).stdout.split("\0"):  # O(e) iterations
        if rec:  # O(1)
            out.setdefault(rec.split("\t", 1)[1], []).append(rec)  # O(len rec)
    return out  # O(1)


def empty_blob() -> str:  # O(1) + process spawn; the object id of an empty blob (what an intent-to-add entry records)
    return subprocess.run(["git", "hash-object", "-t", "blob", "--stdin"], input="", capture_output=True, text=True).stdout.strip()  # O(1) + process spawn


def restore_index(paths: list[str], before: dict[str, list[str]], after: dict[str, list[str]], ita: set[str]) -> str | None:  # O(index entries under paths) + 3 process spawns; puts each entry this call's add changed back to `before`, the worktree untouched; a path changed since the add by another writer stays (#1625). None on success, else git's first stderr line
    if not paths:  # O(1)
        return None  # O(1)
    now = index_entries(paths)  # O(e) + process spawn
    recs = [r for v in before.values() for r in v]  # O(e)
    width = len(recs[0].split()[1]) if recs else len(next(iter(now.values()), ["0 " + "0" * 40])[0].split()[1])  # id length | O(1)
    back = [f for f in sorted(set(now) | set(before)) if now.get(f, []) == after.get(f, [])]  # paths still as the add left them | O(e)
    data = "".join(f"0 {'0' * width}\t{f}\0" + "".join(r + "\0" for r in ([] if f in ita else before.get(f, []))) for f in back)  # O(e)
    if data:  # O(1)
        r = subprocess.run(["git", "update-index", "-z", "--index-info"], input=data, capture_output=True, text=True, encoding="utf-8")  # O(e) + process spawn
        if r.returncode != 0:  # O(1)
            return (r.stderr or r.stdout).strip().splitlines()[0] if (r.stderr or r.stdout).strip() else "git update-index failed"  # O(len)
    again = [f for f in back if f in ita]  # intent-to-add entries go back as intent-to-add | O(e)
    if again:  # O(1)
        r = git("--literal-pathspecs", "add", "-N", "--", *again, check=False)  # O(e) + process spawn
        if r.returncode != 0:  # O(1)
            return (r.stderr or r.stdout).strip().splitlines()[0] if (r.stderr or r.stdout).strip() else "git add -N failed"  # O(len)
    return None  # O(1)


def ignored(path: str) -> bool:  # O(len path)
    p = "/" + path  # O(1)
    return any(f"/{part}" in p for part in IGNORED_PARTS) or path.endswith(".pyc")  # O(len path)


def plan_folder(plan: str | Path) -> str:  # O(len path) + process spawn
    """The plan's directory relative to the repo root, `dir/` with forward slashes; "" at the root or outside the repo."""
    r = git("rev-parse", "--show-toplevel", check=False)  # O(1) + process spawn
    if r.returncode != 0 or not r.stdout.strip():  # O(1)
        return ""  # O(1)
    try:  # O(1)
        rel = Path(str(plan).replace("\\", "/")).resolve().parent.relative_to(Path(r.stdout.strip()).resolve()).as_posix()  # O(len path)
    except ValueError:  # plan outside the repo | O(1)
        return ""  # O(1)
    return "" if rel == "." else rel + "/"  # O(1)


def changed_entries(skip_prefix: str = "") -> list[tuple[str, str]]:  # O(m log m) + process spawn
    """Sorted (path, XY) pairs from porcelain status; XY is the two-letter status code."""
    r = git("status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")  # O(m) output + process spawn
    entries = {}  # O(1)
    for entry in r.stdout.split("\0"):  # O(m) iterations
        if len(entry) > 3:  # O(1)
            path = entry[3:].replace("\\", "/")  # O(len path)
            if not ignored(path) and not (skip_prefix and path.startswith(skip_prefix)):  # O(len path)
                entries[path] = entry[:2]  # O(1)
    return sorted(entries.items())  # O(m log m)


def changed_files(skip_prefix: str = "") -> list[str]:  # O(m log m) + process spawn
    return [p for p, _ in changed_entries(skip_prefix)]  # O(m)


def shared_test(path: str, code: str) -> bool:  # O(len path)
    """True for a tracked, modified (not new, not deleted) file under a `tests/` folder."""
    p = "/" + path.replace("\\", "/")  # O(len path)
    return "/tests/" in p and "M" in code and set(code) <= {"M", " "}  # O(len path)


def syntax_errors(files: Iterable[str]) -> list[tuple[str, int, str]]:  # O(total size of m_py files)
    errors: list[tuple[str, int, str]] = []  # O(1)
    with tempfile.TemporaryDirectory() as tmp:  # O(1) temp dir
        for f in files:  # O(m_py) iterations
            try:  # O(1)
                py_compile.compile(f, cfile=os.path.join(tmp, "x.pyc"), doraise=True)  # O(file size) compile
            except py_compile.PyCompileError as e:  # O(1)
                exc = e.exc_value  # O(1)
                line = getattr(exc, "lineno", 0) or 0  # O(1)
                msg = getattr(exc, "msg", None) or str(e)  # O(1)
                errors.append((f, line, f"SyntaxError: {msg}"))  # O(1)
    return errors  # O(1)


def _req_name(req: object) -> str | None:  # O(len req)
    m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", req) if isinstance(req, str) else None  # O(len)
    return re.sub(r"[-.]+", "_", m.group(1)).lower() if m else None  # O(len)


def _pyproject_deps(root: str | Path) -> tuple[set[str | None], set[str | None]]:  # O(pyproject size); (main, optional) normalised names, empty when unreadable
    if sys.version_info < (3, 11):  # no tomllib (3.10): nothing readable | O(1)
        return set(), set()  # O(1)
    try:  # O(1)
        import tomllib  # O(1)
        data = tomllib.loads((Path(root) / "pyproject.toml").read_text(encoding="utf-8"))  # O(size)
    except (ImportError, OSError, ValueError):  # no tomllib (3.10), no file or broken file | O(1)
        return set(), set()  # O(1)
    proj = data.get("project") if isinstance(data.get("project"), dict) else {}  # O(1)
    main = {_req_name(r) for r in proj.get("dependencies") or []}  # O(deps)
    extra = []  # O(1)
    for v in (proj.get("optional-dependencies") or {}).values():  # O(groups)
        extra += list(v)  # O(group)
    for v in (data.get("dependency-groups") or {}).values():  # O(groups)
        extra += [r for r in v if isinstance(r, str)]  # O(group)
    uv = data.get("tool", {}).get("uv", {}) if isinstance(data.get("tool"), dict) else {}  # O(1)
    extra += list(uv.get("dev-dependencies") or []) if isinstance(uv, dict) else []  # O(deps)
    poetry = data.get("tool", {}).get("poetry", {}) if isinstance(data.get("tool"), dict) else {}  # O(1)
    poetry = poetry if isinstance(poetry, dict) else {}  # O(1)
    if isinstance(poetry.get("dependencies"), dict):  # O(1)
        main |= {_req_name(k) for k in poetry["dependencies"] if k != "python"}  # O(deps)
    for g in (poetry.get("group") or {}).values():  # O(groups)
        if isinstance(g, dict) and isinstance(g.get("dependencies"), dict):  # O(1)
            extra += list(g["dependencies"])  # O(group)
    main -= {None}  # O(deps)
    return main, {_req_name(r) for r in extra} - {None} - main  # O(deps)


def optional_deps(root: str | Path) -> set[str | None]:  # O(pyproject size)
    """Normalised names of optional and dev dependencies declared in root/pyproject.toml."""
    return _pyproject_deps(root)[1]  # O(size)


def import_timeout() -> float:  # seconds one import batch may run: SUPERLITE_IMPORT_TIMEOUT when a positive number, else IMPORT_TIMEOUT | O(1)
    try:  # O(1)
        secs = float(os.environ.get("SUPERLITE_IMPORT_TIMEOUT", ""))  # O(1)
    except ValueError:  # O(1)
        return IMPORT_TIMEOUT  # O(1)
    return secs if 0 < secs < float("inf") else IMPORT_TIMEOUT  # zero, negative, nan (compares false) and inf fall back to the default | O(1)


def _is_main_guard(test: ast.expr) -> bool:  # `__name__ == "__main__"`, either side | O(1)
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)):  # O(1)
        return False  # O(1)
    sides = [test.left, *test.comparators]  # O(1)
    return (any(isinstance(n, ast.Name) and n.id == "__name__" for n in sides)  # O(1)
            and any(isinstance(n, ast.Constant) and n.value == "__main__" for n in sides))  # O(1)


def runs_on_import(path: str | Path) -> bool:  # O(file size) parse and walk; True when the module-level code runs the program (#1068)
    """True for a standalone script: module-level code (outside def and lambda bodies and the `if __name__ == "__main__":`
    body) reads sys.argv, parses arguments, exits or raises SystemExit."""
    try:  # O(1)
        tree = ast.parse(Path(path).read_text(encoding="utf-8", errors="replace"))  # O(size)
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):  # O(1)
        return False  # O(1)
    argv_name =any(isinstance(n, ast.ImportFrom) and n.module == "sys" and any(a.name == "argv" and not a.asname for a in n.names)  # O(nodes)
                    for n in ast.walk(tree))  # O(nodes)

    def hit(n: ast.AST) -> bool:  # O(1)
        if isinstance(n, ast.Attribute):  # O(1)
            if isinstance(n.value, ast.Name) and (n.value.id, n.attr) in {("sys", "argv"), ("sys", "exit"), ("os", "_exit")}:  # O(1)
                return True  # O(1)
            return False  # O(1)
        if isinstance(n, ast.Name):  # O(1)
            return argv_name and n.id == "argv" and isinstance(n.ctx, ast.Load)  # O(1)
        if isinstance(n, ast.Call):  # O(1)
            f = n.func  # O(1)
            return (isinstance(f, ast.Attribute) and f.attr in ("parse_args", "parse_known_args")) \
                or (isinstance(f, ast.Name) and f.id in ("exit", "quit"))  # O(1)
        if isinstance(n, ast.Raise):  # O(1)
            e = n.exc.func if isinstance(n.exc, ast.Call) else n.exc  # O(1)
            return isinstance(e, ast.Name) and e.id == "SystemExit"  # O(1)
        return False  # O(1)

    def walk(node: ast.AST) -> bool:  # O(nodes)
        for child in ast.iter_child_nodes(node):  # O(children)
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):  # O(1)
                continue  # O(1)
            if hit(child):  # O(1)
                return True  # O(1)
            if isinstance(child, ast.If) and _is_main_guard(child.test):  # O(1)
                if any(walk_stmt(st) for st in child.orelse):  # O(nodes)
                    return True  # O(1)
                continue  # O(1)
            if walk(child):  # O(nodes)
                return True  # O(1)
        return False  # O(1)

    def walk_stmt(st: ast.AST) -> bool:  # a statement node itself, then its children | O(nodes)
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):  # O(1)
            return False  # O(1)
        if isinstance(st, ast.If) and _is_main_guard(st.test):  # O(1)
            return any(walk_stmt(x) for x in st.orelse)  # O(nodes)
        return hit(st) or walk(st)  # O(nodes)

    try:  # O(1)
        return walk_stmt(tree)  # O(nodes)
    except (RecursionError, MemoryError):  # too deeply nested to walk: starts_work, which reads iteratively, decides | O(1)
        return False  # O(1)


_WORK_NAMES = {"os.system", "os.popen", "os.fork", "os.forkpty", "os.startfile", "pty.spawn", "asyncio.run", "asyncio.create_subprocess_exec",
               "asyncio.create_subprocess_shell", "threading.Thread", "threading.Timer", "_thread.start_new_thread", "_thread.start_new"}  # O(1)
_WORK_LAST = {"ThreadPoolExecutor", "ProcessPoolExecutor", "Popen", "run_until_complete", "run_forever"}  # O(1)
_SETUP_NAMES = {"sys.setrecursionlimit", "sys.set_int_max_str_digits", "csv.field_size_limit", "atexit.register", "faulthandler.enable",
                "mimetypes.add_type", "mimetypes.init", "locale.setlocale", "random.seed", "codecs.register", "copyreg.pickle"}  # O(1)
_SETUP_PREFIX = ("sys.path.", "os.environ.", "logging.", "warnings.")  # O(1)
_CONTAINER_METHODS = {"append", "extend", "insert", "update", "add", "setdefault", "discard", "remove", "pop", "clear", "sort"}  # O(1)


def _aliases(tree: ast.Module) -> dict[str, str]:  # O(nodes)
    alias = {}  # name bound by an import -> dotted target | O(imports)
    for n in _import_time_nodes(tree, alias):  # the code that runs at import; it reads alias as filled so far (t.TYPE_CHECKING) | O(nodes)
        if isinstance(n, ast.Import):  # O(1)
            for a in n.names:  # O(1)
                alias[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]  # O(1)
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:  # O(1)
            for a in n.names:  # O(1)
                if a.name != "*":  # O(1)
                    alias[a.asname or a.name] = f"{n.module}.{a.name}"  # O(1)
    return alias  # O(1)


def _dotted(func: ast.expr, alias: dict[str, str]) -> str:  # dotted name of a Name or Attribute chain over a Name, else the last attribute | O(depth)
    parts = []  # O(1)
    while isinstance(func, ast.Attribute):  # O(depth)
        parts.append(func.attr)  # O(1)
        func = func.value  # O(1)
    if isinstance(func, ast.Name):  # O(1)
        return ".".join([alias.get(func.id, func.id), *reversed(parts)])  # O(depth)
    return parts[0] if parts else ""  # O(1)


def _import_time_nodes(tree: ast.AST, alias: dict[str, str]) -> Iterator[ast.AST]:  # O(nodes)
    """The nodes of the module-level code that runs on import, pre-order in source order. An explicit stack: a generated
    module nests deeper than the recursion limit."""
    stack = [tree]  # O(1)
    while stack:  # O(nodes)
        node = stack.pop()  # O(1)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):  # O(1)
            # decorators and default values run at import, the body does not; a keyword-only argument may have none
            run = [e for e in [*getattr(node, "decorator_list", []), *node.args.defaults, *node.args.kw_defaults] if e is not None]  # O(exprs)
        elif isinstance(node, ast.If) and (_is_main_guard(node.test) or _dotted(node.test, alias) == "typing.TYPE_CHECKING"):  # O(depth)
            run = node.orelse  # the body never runs at import | O(1)
        else:
            yield node  # O(1)
            run = list(ast.iter_child_nodes(node))  # O(children)
        stack.extend(reversed(run))  # O(children)


def starts_work(path: str | Path) -> str | None:  # O(file size) parse and walk; a reason when the module-level code starts work or makes a non-setup call, else None (#1457)
    """Why importing the file would run work (a process, thread, pool or event loop, or an unguarded top-level call that is no
    setup call), or None. Module-level code only: def bodies, lambda bodies, `if __name__ == "__main__":` and
    `if TYPE_CHECKING:` bodies are never read. A file too deeply nested to parse reads like a syntax error: None."""
    try:  # O(1)
        tree = ast.parse(Path(path).read_text(encoding="utf-8", errors="replace"))  # O(size)
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):  # O(1)
        return None  # O(1)
    alias = _aliases(tree)  # O(nodes)

    def resolve(func: ast.expr) -> str:  # O(depth)
        return _dotted(func, alias)  # O(depth)

    calls, stmts = [], []  # Call nodes, and Expr statement values, of the module-level code | O(nodes)
    loggers = set()  # names assigned from logging.getLogger(...) | O(assignments)
    contexts = set()  # names assigned from multiprocessing.get_context(...) | O(assignments)
    named = {"logging.getLogger": loggers, "multiprocessing.get_context": contexts}  # O(1)
    for node in _import_time_nodes(tree, alias):  # O(nodes)
        if isinstance(node, ast.Call):  # O(1)
            calls.append(node)  # O(1)
        elif isinstance(node, ast.Expr):  # O(1)
            stmts.append(node.value)  # O(1)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Call) and (made := resolve(node.value.func)) in named:  # O(depth)
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]  # O(1)
            named[made].update(t.id for t in targets if isinstance(t, ast.Name))  # O(targets)

    def sets_up_logging(func: ast.expr) -> bool:  # the callee chain, looking through Calls, starts at logging, warnings or a logger | O(depth)
        parts = []  # O(1)
        while isinstance(func, (ast.Attribute, ast.Call)):  # O(depth)
            if isinstance(func, ast.Attribute):  # O(1)
                parts.append(func.attr)  # O(1)
                func = func.value  # O(1)
            else:
                func = func.func  # O(1)
        if not isinstance(func, ast.Name) or not parts:  # O(1)
            return False  # O(1)
        return func.id in loggers or ".".join([alias.get(func.id, func.id), *reversed(parts)]).startswith(("logging.", "warnings."))  # O(depth)

    def call_root(func: ast.expr) -> str | None:  # the innermost callee of a chain that passes through Calls, else None | O(depth)
        root = None  # O(1)
        while isinstance(func, (ast.Attribute, ast.Call)):  # O(depth)
            if isinstance(func, ast.Call):  # O(1)
                root = func = func.func  # O(1)
            else:
                func = func.value  # O(1)
        return None if root is None else resolve(root)  # O(depth)

    for c in sorted(calls, key=lambda c: (c.lineno, c.col_offset)):  # rule 1: source order | O(n log n)
        name = resolve(c.func)  # O(depth)
        last = name.rsplit(".", 1)[-1]  # O(1)
        root = call_root(c.func)  # O(depth)
        f = c.func  # O(1)
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in contexts:  # a context held in a name | O(1)
            root = "multiprocessing.get_context"  # O(1)
        if root and root.startswith("multiprocessing.") and last in {"Process", "Pool", "ThreadPool", "Manager"}:  # O(1)
            return f"top-level code starts work: {root}().{last} at line {c.lineno}"  # O(1)
        if (name.startswith(("subprocess.", "concurrent.futures.", "os.exec", "os.spawn", "os.posix_spawn")) or name in _WORK_NAMES
                or (name.startswith("multiprocessing.") and last in {"Process", "Pool", "ThreadPool", "Manager"}) or last in _WORK_LAST):  # O(1)
            return f"top-level code starts work: {name} at line {c.lineno}"  # O(1)
    for value in sorted(stmts, key=lambda v: (v.lineno, v.col_offset)):  # rule 2: an unguarded call that is no setup call | O(n log n)
        queue = [value]  # breadth first, the outermost call first, lambda bodies skipped | O(1)
        call = None  # O(1)
        while queue and call is None:  # O(nodes)
            n = queue.pop(0)  # O(1)
            if isinstance(n, ast.Lambda):  # O(1)
                continue  # O(1)
            if isinstance(n, ast.Call):  # O(1)
                call = n  # O(1)
                break  # O(1)
            queue.extend(ast.iter_child_nodes(n))  # O(children)
        if call is None:  # O(1)
            continue  # O(1)
        name = resolve(call.func)  # O(depth)
        f = call.func  # O(1)
        if (name in _SETUP_NAMES or name.startswith(_SETUP_PREFIX) or sets_up_logging(f)  # O(depth)
                or (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id not in alias and f.attr in _CONTAINER_METHODS)):  # O(1)
            continue  # O(1)
        try:  # O(1)
            shown = ast.unparse(f)[:60]  # recursive | O(nodes)
        except RecursionError:  # O(1)
            shown = name  # O(1)
        return f'top-level call {shown} at line {call.lineno} outside if __name__ == "__main__"'  # O(1)
    return None  # O(1)


def _module_imports(path: str | Path) -> list[tuple[int, list[str], list[str]]]:  # O(file size) parse and walk; (level, module parts, imported names) per module-level import, in source order
    try:  # O(1)
        tree = ast.parse(Path(path).read_text(encoding="utf-8", errors="replace"))  # O(size)
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):  # O(1)
        return []  # O(1)
    found: list[tuple[int, list[str], list[str]]] = []  # O(1)
    for node in _import_time_nodes(tree, _aliases(tree)):  # the same code starts_work reads | O(nodes)
        if isinstance(node, ast.Import):  # O(1)
            found.extend((0, a.name.split("."), []) for a in node.names)  # O(names)
        elif isinstance(node, ast.ImportFrom):  # O(1)
            found.append((node.level, node.module.split(".") if node.module else [], [a.name for a in node.names if a.name != "*"]))  # O(names)
    return found  # O(1)


def _import_files(root: Path, cur: str, statement: tuple[int, list[str], list[str]], shared: Sequence[PurePosixPath]) -> list[str]:  # O(depth * (bases + names)) lookups; the project files one import statement of `cur` runs
    level, parts, names = statement  # O(1)
    folder = PurePosixPath(cur).parent  # O(depth)
    stems = [*(parts[:i] for i in range(1, len(parts) + 1)), *([*parts, n] for n in names)]  # each package, the module, each submodule | O(parts + names)
    if level:  # relative: the file's own folder, level - 1 folders up | O(1)
        if level - 1 > len(folder.parts):  # above root | O(1)
            return []  # O(1)
        for _ in range(level - 1):  # O(level)
            folder = folder.parent  # O(1)
        bases = [folder]  # O(1)
    else:
        package_base = folder  # O(1)
        while package_base.parts and (root / package_base / "__init__.py").is_file():  # O(depth)
            package_base = package_base.parent  # O(1)
        # every base that has the name, in the import driver's search order: which one Python takes is not guessed
        bases = [b for b in dict.fromkeys([*shared, package_base, folder])  # O(bases); none left: stdlib or site-packages
                 if (root / b / (parts[0] + ".py")).is_file() or (root / b / parts[0]).is_dir()]  # O(1)
    out = []  # O(1)
    for base in bases:  # O(bases)
        for stem in stems:  # a plain folder adds nothing itself | O(parts + names)
            target = base.joinpath(*stem)  # O(depth)
            for f in (target / "__init__.py", target.parent / (target.name + ".py")):  # a package wins over a module | O(1)
                if (root / f).is_file():  # O(1)
                    out.append(f.as_posix())  # O(depth)
                    break  # O(1)
    return out  # O(1)


def imports_work(rel: str | PurePosixPath, root: str | Path, roots: Sequence[str] = (), cache: dict[Any, Any] | None = None) -> str | None:  # O(files in the closure * file size); each file parsed once per cache
    """`imports F (<starts_work reason>)` for the first project file F that importing rel would run and whose module-level code
    calls a work starter (a top-level call statement there does not count), or None. Breadth first in source order: rel's
    package `__init__.py` files, its module-level imports, then theirs; never rel."""
    root = Path(root)  # O(1)
    cache = {} if cache is None else cache  # path -> starts_work reason; ("imports", path) -> its import statements | O(1)
    rel = PurePosixPath(rel).as_posix()  # O(len)
    listed = sorted((os.path.normpath(r).replace(os.sep, "/") for r in roots), key=len, reverse=True)  # O(r log r)
    src = ["src"] if (root / "src").is_dir() else []  # O(1)
    order = [*pyroots.config_roots(root, rel), ".", *src, *listed]  # IMPORT_DRIVER's sys.path order | O(r)
    shared = [PurePosixPath(b) for b in order if b != ".." and not b.startswith(("../", "/"))]  # inside root only | O(r)

    def imported(cur: str) -> list[str]:  # O(statements * depth)
        key = ("imports", cur)  # O(1)
        if key not in cache:  # O(1)
            cache[key] = _module_imports(root / cur)  # O(size)
        return [f for st in cache[key] for f in _import_files(Path(root), cur, st, shared)]  # O(statements)

    packages = [(p / "__init__.py").as_posix() for p in reversed(PurePosixPath(rel).parents) if p.parts]  # outermost first | O(depth)
    queue = [*(f for f in packages if (root / f).is_file()), *imported(rel)]  # O(depth + statements)
    seen = {rel}  # O(1)
    for cur in queue:  # grows while read: breadth first | O(files)
        if cur in seen:  # O(1)
            continue  # O(1)
        seen.add(cur)  # O(1)
        if cur not in cache:  # O(1)
            cache[cur] = starts_work(root / cur)  # O(size)
        if cache[cur] is not None and cache[cur].startswith("top-level code starts work: "):  # rule 1 only; a rule 2 call is walked through | O(1)
            return f"imports {cur} ({cache[cur]})"  # O(1)
        queue.extend(imported(cur))  # O(statements)
    return None  # O(1)


def import_errors(files: Sequence[str], roots: Sequence[str] | None = None, root: str | Path = ".", notes: list[tuple[str, str, int, str]] | None = None, stubs: Collection[str] | None = None) -> list[tuple[str, int, str]]:  # O(m_py * import cost) + 1 process spawn (batched)
    """Import every file once under the project's own environment (_pyrun.project_env: its interpreter, else uv run).
    Files no import can name are skipped, and so is a script whose top-level code runs the program (#1068); a missing
    optional dependency is a warning; a missing declared main dependency, or a uv environment that never started the
    check, is a non-blocking environment gap (#1068); the #1140 environment note goes to notes as ("venv", "", 0, note). All go to notes.
    A file whose module-level code starts work (starts_work, #1457) is never imported: a ("skip", F, 0, "compiled only: <reason>") note.
    Neither is a file whose import would run a work starter (its package `__init__.py` or a project file it imports at module
    level, at any depth, whose module-level code calls one; a top-level call statement there does not count; imports_work):
    the same note, naming that file.
    A `NotImplementedError: <id>` whose id is in stubs (another task's planned placeholder, #1174) is a ("stub", ...) note."""
    if not files:  # O(1)
        return []  # O(1)
    scripts = [f for f in files if runs_on_import(Path(root) / f)]  # O(total size)
    work = {f: why for f in files if f not in scripts and (why := starts_work(Path(root) / f))}  # compiled only, never imported (#1457) | O(total size)
    if notes is not None:  # O(1)
        notes.extend(("skip", f, 0, f"compiled only: {why}") for f, why in work.items())  # O(m)
    files = [f for f in files if f not in work]  # O(m)
    cache = {}  # shared, so each project file is parsed once per call | O(1)
    reached = {f: why for f in files if f not in scripts and (why := imports_work(f, root, roots or (), cache))}  # its import would run a work file | O(closure size)
    if notes is not None:  # O(1)
        notes.extend(("skip", f, 0, f"compiled only: {why}") for f, why in reached.items())  # O(m)
    files = [f for f in files if f not in reached]  # O(m)
    if not files:  # no process starts for a batch of work files | O(1)
        return []  # O(1)
    cmd, venv_note = _pyrun.project_env(root)  # O(d + P) file lookups, never run
    if venv_note and notes is not None:  # the main checkout's environment, or the tree's own (#1140) | O(1)
        notes.append(("venv", "", 0, venv_note))  # O(1)
    uv = len(cmd) > 1  # the uv run command | O(1)
    shown = " ".join(cmd) if uv else os.path.abspath(cmd[0])  # O(a)
    secs = import_timeout()  # O(1)

    def gap(why: str) -> list[tuple[str, int, str]]:  # O(m) one env note per file, nothing blocks
        if notes is not None:  # O(1)
            notes.extend(("env", f, 0, f"import check not run under {shown}: {why} (environment gap, not blocking)") for f in files)  # O(m)
        return []  # O(1)
    per_file = {f: c for f in files if (c := pyroots.config_roots(root, f))}  # O(m * depth)
    try:  # O(1)
        r = subprocess.run([*cmd, "-I", "-c", IMPORT_DRIVER, str(root), json.dumps(list(roots or [])), *files],  # O(output) + process spawn
                           capture_output=True, text=True, encoding="utf-8", timeout=secs,  # O(1)
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "SUPERLITE_IMPORT_SCRIPTS": json.dumps(scripts), "SUPERLITE_IMPORT_FILE_ROOTS": json.dumps(per_file)})  # O(1)
    except OSError as e:  # a venv interpreter that cannot start (not executable, wrong platform): a block, not a traceback | O(1)
        return [(files[0], 0, f"import check crashed under {shown}: {e}"[:300])]  # O(1)
    except subprocess.TimeoutExpired as e:  # a top-level import that blocks: a check result naming the file, not a crash | O(output)
        got = e.stdout or ""  # bytes or None after the kill | O(1)
        got = got.decode("utf-8", errors="replace") if isinstance(got, bytes) else got  # O(output)
        marks = [ln[len(IMPORT_MARK):] for ln in got.splitlines() if ln.startswith(IMPORT_MARK)]  # O(output)
        if uv and not marks:  # uv still building the environment: no check ran | O(1)
            return gap(f"the environment did not start in {secs:g} s")  # O(m)
        msg = (f"TimeoutExpired: import did not finish in {secs:g} s "  # O(1)
               '(top-level code that blocks: move it under if __name__ == "__main__":)')  # O(1)
        return [(marks[-1] if marks else files[0], 0, msg)]  # O(1)
    try:  # O(1)
        out = json.loads(r.stdout.strip().splitlines()[-1])  # O(output)
    except (IndexError, json.JSONDecodeError):  # O(1)
        if uv and IMPORT_MARK not in r.stdout:  # uv failed before the check started | O(output)
            return gap(r.stderr.strip()[-150:])  # O(m)
        return [(files[0], 0, f"import check crashed under {shown}: {r.stderr.strip()[-150:]}")]  # O(1) absolute, so the log names the exact file
    main, optional = _pyproject_deps(root) if any(not f.get("skip") for f in out) else (set(), set())  # O(size)
    errors: list[tuple[str, int, str]] = []  # O(1)
    for f in out:  # O(failures)
        if f.get("skip"):  # O(1)
            if notes is not None:  # O(1)
                notes.append(("skip", f["file"], 0, f["skip"] if isinstance(f["skip"], str) else "no module name"))  # O(1)
            continue  # O(1)
        st = re.match(r"NotImplementedError: ([A-Z]{1,3}\d+[A-Za-z]?)(?![A-Za-z0-9])", f["error"])  # O(len)
        if st and st.group(1) in (stubs or ()):  # another task's planned stub, #1174 | O(1)
            if notes is not None:  # O(1)
                notes.append(("stub", f["file"], f["line"], f"{f['error']} (import reaches {st.group(1)}'s stub, not blocking)"))  # O(1)
            continue  # O(1)
        m = re.match(r"ModuleNotFoundError: No module named '([^'.]+)", f["error"])  # O(len)
        name = re.sub(r"[-.]+", "_", m.group(1)).lower() if m else None  # O(len)
        if name and name in optional and name not in main:  # O(1)
            if notes is not None:  # O(1)
                notes.append(("warn", f["file"], f["line"], f["error"]))  # O(1)
            continue  # O(1)
        if name and name in main and re.fullmatch(r"ModuleNotFoundError: No module named '[^'.]+'", f["error"]):  # a declared dependency missing from the environment | O(1)
            if notes is not None:  # O(1)
                notes.append(("env", f["file"], f["line"], f"{f['error']} (declared dependency not installed under {shown}{GAP_TAIL}"))  # O(1)
            continue  # O(1)
        err = f["error"]  # O(1)
        if m:  # a package that sits in the repo outside the import roots: name the pythonpath fix (#712) | O(1)
            d = pyroots.hint(root, m.group(1), list(roots or []), f["file"])  # O(d)
            if d:  # O(1)
                err = err + "; " + pyroots.advice(root, [d])  # O(1)
        errors.append((f["file"], f["line"], err))  # O(1)
    return errors  # O(failures)


def is_fixture(path: str) -> bool:  # a script under a fixtures/ folder is data for a test, not a module | O(len path)
    return "fixtures" in PurePosixPath(path.replace("\\", "/")).parts[:-1]  # O(len path)


def is_module(path: str) -> bool:  # O(len path)
    name = Path(path).name  # O(1)
    return (path.endswith(".py") and not name.startswith("test_")  # O(1)
            and not name.endswith("_test.py") and name not in ("conftest.py", "__main__.py")  # O(1)
            and not is_fixture(path))  # O(len path)


def append_ledger(ledger: str | Path, line: str) -> None:  # O(1) file I/O
    p = Path(ledger)  # O(1)
    p.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    line = SURROGATE.sub("\ufffd", line)  # O(len line)
    new = not p.exists() or p.stat().st_size == 0  # O(1) stat
    with open(p, "a", encoding="utf-8", newline="\n") as f:  # O(1)
        if new:  # O(1)
            f.write("# Progress ledger\n\n")  # O(1)
        f.write(line + "\n")  # O(1)


def setup_exclude() -> bool:  # O(x) + process spawn
    """Add `.superlite/` to the repo's .git/info/exclude (idempotent); True if it did."""
    r = git("rev-parse", "--git-path", "info/exclude", check=False)  # O(output) + process spawn
    if r.returncode != 0 or not r.stdout.strip():  # O(1)
        return False  # O(1)
    p = Path(r.stdout.strip())  # O(1)
    try:  # O(1)
        old = p.read_text(encoding="utf-8") if p.exists() else ""  # O(x) read
        if any(ln.strip() in (".superlite", ".superlite/") for ln in old.splitlines()):  # O(x)
            return False  # O(1)
        p.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        with open(p, "a", encoding="utf-8", newline="\n") as f:  # O(1)
            f.write(("" if not old or old.endswith("\n") else "\n") + ".superlite/\n")  # O(1)
    except OSError:  # O(1)
        return False  # O(1)
    return True  # O(1)


def spawn_background(cmd: Sequence[str]) -> None:  # O(1) + process spawn
    kw: dict[str, Any] = {}  # O(1)
    if os.name == "nt":  # O(1)
        kw["creationflags"] = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | NEW_GROUP (not DETACHED: it makes NO_WINDOW ignored and console children pop windows) | O(1)
    else:  # O(1)
        kw["start_new_session"] = True  # O(1)
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,  # O(1) + process spawn
                     stderr=subprocess.DEVNULL, **kw)  # O(1)


def probe_categories(plan: str | Path) -> str:  # O(L + categories)
    """Union of the Review Focus categories in the plan, comma separated ("" if none).

    There is no plan or progress source for the app type, so --app-type is not passed."""
    try:  # O(1)
        import pt_review  # O(1) after first import
        cats: list[str] = []  # O(1)
        for _pkg, cs in pt_review.focus_packages(pt_review.parse_plan(plan)):  # O(L) parse; O(packages) iterations
            cats += [c for c in cs if c not in cats]  # O(categories^2), categories <= 6
        return ",".join(cats)  # O(categories)
    except Exception:  # O(1)
        return ""  # O(1)


def launch_probes(sha: str, plan: str | Path | None = None) -> bool:  # O(L) + process spawn
    probe = Path(os.environ.get("SUPERLITE_PROBE_RUN")  # O(1)
                 or nt.SCRIPTS.parent / "probes" / "probe_run.py")  # O(1)
    if not probe.exists():  # O(1)
        return False  # O(1)
    extra: list[str | Path] = []  # O(1)
    cats = probe_categories(plan) if plan else ""  # O(L)
    if cats:  # O(1)
        extra = ["--categories", cats]  # O(1)
    if plan and os.path.isfile(plan):  # the probe run reads dismissals from the plan's run folder | O(1) stat
        extra += ["--plan", plan]  # O(1)
    spawn_background(nt.sl_command("probe_run", "--commit", sha, *extra))  # O(1) + process spawn
    return True  # O(1)


def release_agents(pool_path: str | Path, tids: Collection[str]) -> None:  # O(pool bytes)
    """In pool.json, the agent whose `current` is a committed task: clear `current`, set
    `busy: false`, add the task to its `tasks`. No pool file: nothing to do."""
    p = Path(pool_path)  # O(1)
    if not tids or not p.exists():  # O(1)
        return  # O(1)
    try:  # O(1)
        pool = json.loads(p.read_text(encoding="utf-8"))  # O(pool bytes)
    except (OSError, ValueError) as e:  # O(1)
        print(f"warning: pool not updated: {e}", file=sys.stderr)  # O(1)
        return  # O(1)
    done = set(tids)  # O(t)
    changed = False  # O(1)
    for ag in pool.get("agents", []):  # O(a) iterations
        curs = currents(ag)  # O(len current)
        hit = [t for t in curs if t in done]  # O(batch)
        if not hit:  # O(1)
            continue  # O(1)
        for t in hit:  # O(batch) iterations
            if t not in ag.setdefault("tasks", []):  # O(tasks per agent)
                ag["tasks"].append(t)  # O(1)
        left = [t for t in curs if t not in done]  # O(batch)
        if left:  # O(1)
            ag["current"] = ",".join(left)  # O(batch)
        else:  # O(1)
            ag.pop("current", None)  # O(1)
            ag["busy"] = False  # O(1)
        changed = True  # O(1)
    if changed:  # O(1)
        tmp = p.with_name(p.name + ".tmp")  # O(1)
        tmp.write_text(json.dumps(pool, indent=1) + "\n", encoding="utf-8")  # O(pool bytes)
        tmp.replace(p)  # O(1) atomic rename


def committed_tasks(ledger: str | Path) -> set[str]:  # O(c)
    p = Path(ledger)  # O(1)
    if not p.exists():  # O(1)
        return set()  # O(1)
    out: set[str] = set()  # O(1)
    for ln in p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n"):  # O(c) iterations
        m = COMMIT_LINE.match(ln)  # O(1) regex
        if m:  # O(1)
            out.add(m.group(1))  # O(1)
    return out  # O(1)


ALSO_LINE = re.compile(r"^\s*[-*+]?\s*(?:\*\*)?Ruling:(?:\*\*)?\s*([A-Z]{1,3}\d+[A-Za-z]?) also commits (?:`([^`]+)`|(\S+)) - ")  # O(1)


def ledger_name(path: str) -> str:  # O(len path)
    """`path` as an `also commits` ledger line names it: backticked when it holds whitespace (#1214), else bare."""
    return f"`{path}`" if any(ch.isspace() for ch in path) else path  # O(len path)


def also_owned(ledger: str | Path) -> dict[str, str]:  # O(c)
    """{file or dir/ entry: task} from `Ruling: Tn also commits F - why` ledger lines; a missing ledger gives {}."""
    p = Path(ledger)  # O(1)
    if not p.exists():  # O(1)
        return {}  # O(1)
    out: dict[str, str] = {}  # O(1)
    for ln in p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n"):  # O(c) iterations
        m = ALSO_LINE.match(ln)  # O(1) regex
        if m:  # O(1)
            out[m.group(2) or m.group(3)] = m.group(1)  # O(1)
    return out  # O(1)


def add_also_owns(info: dict[str, dict[str, Any]], ledger: str | Path) -> None:  # O(c + o)
    """Append to each task's owns, once each: its recorded --also entries, its plan `**Also-touches:**` files, then the in-repo targets of its owned symlinks; ids not in the plan are ignored."""
    for entry, tid in also_owned(ledger).items():  # O(c) iterations
        if tid in info and entry not in info[tid]["owns"]:  # O(o)
            info[tid]["owns"] = info[tid]["owns"] + [entry]  # O(o)
    for tid, t in info.items():  # O(n) iterations
        for entry in nt.parse_owns(nt._field(t.get("body", ""), "Also-touches")):  # O(len body)
            if entry not in t["owns"]:  # O(o)
                t["owns"] = t["owns"] + [entry]  # O(o)
    cwd = os.path.realpath(".")  # O(1)
    for t in info.values():  # O(n) iterations
        for entry in list(t["owns"]):  # O(o) iterations, the additions included
            bare = entry.rstrip("/")  # O(1)
            if not bare or not os.path.islink(bare):  # O(1) lstat
                continue  # O(1)
            rel = os.path.relpath(os.path.realpath(bare), cwd)  # O(1)
            if rel == "." or rel == ".." or rel.startswith(".." + os.sep) or os.path.isabs(rel):  # target outside the cwd | O(1)
                continue  # O(1)
            target = Path(rel).as_posix() + ("/" if entry.endswith("/") else "")  # O(1)
            if target not in t["owns"]:  # O(o)
                t["owns"] = t["owns"] + [target]  # O(o)


def seams(plan: str | Path) -> list[tuple[str, str]]:  # O(n + e), plan parsed once per process (nt.taskgraph_full)
    """[(producer, consumer)] from the task graph; [] on failure."""
    try:  # O(1)
        data = nt.taskgraph_full(plan)  # O(L + n + e) first call, O(1) after
    except SystemExit:  # nt.die on a bad graph: commit anyway, no seams | O(1)
        print("warning: no seams (taskgraph failed)", file=sys.stderr)  # O(1)
        return []  # O(1)
    pairs: list[tuple[str, str]] = []  # O(1)
    known = set(data.get("graph") or {})  # only real task ids: `S3`, `UTF8` in seam text are not tasks | O(n)
    for s in data.get("seams") or []:  # O(s) iterations
        ids = [i for i in TASK_ID.findall(s) if not known or i in known]  # O(len seam)
        if len(ids) == 2:  # O(1)
            pairs.append((ids[0], ids[1]))  # O(1)
    if not pairs:  # seams missing from the output: derive them from the graph edges | O(1)
        for t, deps in (data.get("graph") or {}).items():  # O(n) iterations
            pairs += [(d, t) for d in deps]  # O(deps) per task, O(e) total
    return pairs  # O(1)


def awaiting(log: str | Path, task: str) -> bool:  # O(K)
    """True when an incident awaits `task`: its newest entry at the location names it and is not resolved (#1581)."""
    p = Path(log)  # O(1)
    if not p.is_file():  # O(1)
        return False  # O(1)
    newest: dict[tuple[str, int], dict[str, Any]] = {}  # O(1)
    for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():  # O(K) iterations
        try:  # O(1)
            e = json.loads(ln)  # O(m)
        except ValueError:  # O(1)
            continue  # O(1)
        if isinstance(e, dict) and "file" in e and e.get("kind") != "verified":  # O(1)
            try:  # O(1)
                line = int(e.get("line") or 0)  # O(1)
            except (TypeError, ValueError):  # O(1)
                line = 0  # O(1)
            newest[(str(e["file"]).replace("\\", "/"), line)] = e  # a later entry overwrites | O(1)
    return any(e.get("awaits") == task and str(e.get("resolution", "")).lower() not in RESOLVED_STATES for e in newest.values())  # O(K)


def launch_seam_checks(plan: str | Path, task: str, ledger: str | Path, log: str | Path) -> list[str]:  # O(c + s) + process spawn per matching seam
    """Background `pt_review contract --seam` for each seam of `task` now fully committed.

    Seams that do not involve `task` were launched when their own later side committed."""
    done = committed_tasks(ledger) | {task}  # O(c)
    launched = []  # O(1)
    for a_, b_ in seams(plan):  # O(s) iterations
        if task in (a_, b_) and a_ in done and b_ in done:  # O(1)
            spawn_background(nt.sl_command("pt_review", "contract", "--plan", plan,  # O(1) + process spawn
                                           "--seam", f"{a_},{b_}", "--log", log, "--ledger", ledger))  # O(1)
            launched.append(f"{a_},{b_}")  # O(1)
    if awaiting(log, task):  # an incident waited for this task: close it now that it is committed (#1581) | O(K)
        spawn_background(nt.sl_command("pt_review", "contract", "--plan", plan, "--after", task, "--log", log, "--ledger", ledger))  # O(1) + process spawn
        launched.append(f"after {task}")  # O(1)
    return launched  # O(1)


def log_incidents(log: str | Path, task: str, items: Iterable[tuple[str, int, str]]) -> None:  # O(k) + one append (no spawn in process)
    """items: (file, line, msg) -> one batched incident write."""
    nt.add_incidents(log, [(f, line, f"{task}: {msg}", "exception", "commit_task", "open")  # O(k)
                           for f, line, msg in items])


def changed_vs_parent(files: Sequence[str]) -> list[str]:  # O(m) + 2 git spawns, batched
    """Subset of files whose working-tree blob differs from the parent checkpoint (HEAD without one)."""
    st = None if autocommit.is_on() else autocommit.load_state()  # O(1) file read
    parent = st["entries"][-1]["sha"] if st and st.get("entries") else "HEAD"  # O(1)
    have = {}  # path -> blob sha in parent | O(1)
    for ln in git("ls-tree", "-z", parent, "--", *files, check=False).stdout.split("\0"):  # O(m) + process spawn
        if ln:  # O(1)
            meta, _, p = ln.partition("\t")  # O(len)
            have[p] = meta.split()[2]  # O(1)
    gone = [f for f in files if not os.path.lexists(f)]  # deleted: changed when the parent has it | O(m) stat
    here = [f for f in files if f not in gone]  # O(m)
    live = git("hash-object", "--", *here).stdout.split() if here else []  # O(m) + process spawn
    now = dict(zip(here, live))  # O(m)
    gone = set(gone)  # O(m)
    return [f for f in files if (f in have if f in gone else f not in now or have.get(f) != now[f])]  # O(m) unreadable hash = changed


def reverted_owned(owns: Sequence[str], live: Collection[str], plan: str | Path | None) -> list[str]:  # O(e*f + m) + 2 git spawns; checkpoint mode only
    """Files this plan's checkpoints hold that this task owns and that git status no longer lists (deleted, or back to HEAD) and differ from the newest checkpoint."""
    if autocommit.is_on():  # O(1)
        return []  # O(1)
    st = autocommit.load_state()  # O(1) file read
    if not st or autocommit.plan_key(st.get("plan")) != autocommit.plan_key(plan):  # same plan only | O(len)
        return []  # O(1)
    seen = {f for e in st.get("entries", []) for f in e.get("files", [])}  # O(e*f)
    gone = [f for f in sorted(seen) if f not in live and nt.owns_match(f, owns)]  # O(f) stat
    return changed_vs_parent(gone) if gone else []  # O(m) + process spawns


def resolve_blocked(log: str | Path, tid: str, files: Collection[str]) -> None:  # O(log size) read + one append
    """Files this commit takes in that an earlier run blocked get a resolved entry at the same location."""
    newest = {}  # file -> newest entry | O(1)
    try:  # O(1)
        for ln in Path(log).read_text(encoding="utf-8").splitlines():  # O(log size)
            try:  # O(1)
                e = json.loads(ln)  # O(len)
            except ValueError:  # O(1)
                continue  # O(1)
            if e.get("file") in files and e.get("line") == 0 and e.get("kind") != "verified":  # O(1)
                newest[e["file"]] = e  # O(1)
    except OSError:  # O(1)
        return  # O(1)
    todo = [f for f, e in newest.items() if "blocked by commit_task" in str(e.get("context", ""))  # O(f)
            and str(e.get("resolution", "")).lower() in ("", "none", "open", "unresolved")]  # O(f)
    nt.add_incidents(log, [(f, 0, f"{tid}: {f} committed with {tid}; earlier block resolved",  # O(f) one append
                            "exception", "commit_task", "resolved") for f in sorted(todo)])


def _rel(f: str) -> str:
    """Repo-relative posix form of an --also path (`./x`, absolute under the cwd)."""
    f = f.replace("\\", "/")
    try:
        if os.path.isabs(f):
            f = os.path.relpath(f, os.getcwd()).replace("\\", "/")
    except ValueError:
        pass
    return os.path.normpath(f).replace("\\", "/")


def docs_joins(f: str, owns: Iterable[str]) -> bool:  # O(o)
    """True when `f` (a docs.md) sits in the folder of an owned path, or is the root docs.md and the task owns anything."""
    d = os.path.dirname(f)  # O(len)
    return any(not d or o.replace("\\", "/").startswith(d + "/") for o in owns)  # O(o)


def note_once(a: argparse.Namespace, line: str, quiet: bool = False) -> bool:  # O(1)
    """Print `line` on stderr unless this call printed it already (kept in a.noted); True when printed (quiet: only record it)."""
    if not hasattr(a, "noted"):  # O(1)
        a.noted = set()  # O(1)
    if line in a.noted:  # O(1)
        return False  # O(1)
    a.noted.add(line)  # O(1)
    if not quiet:  # O(1)
        print(line, file=sys.stderr)  # O(1)
    return True  # O(1)


def committed_owners(path: str, info: Mapping[str, Mapping[str, Any]], call: Collection[str], done: Collection[str], running: Collection[str]) -> list[str]:  # O(n*f)
    """Plan tasks outside `call` that own `path`, in plan order: [] when one of them is in `running`, else those in `done`."""
    owners = [t for t, i in info.items() if t not in call and nt.owns_match(path, i["owns"])]  # O(n*f)
    if any(t in running for t in owners):  # O(n)
        return []  # O(1)
    return [t for t in owners if t in done]  # O(n)


def running_shared(files: Iterable[str], info: Mapping[str, Mapping[str, Any]], running: Collection[str]) -> dict[str, list[str]]:  # O(m*n*f)
    """{file: [task ids]} for each file a running task (one in `info`) owns, ids in plan order; other files are absent."""
    out = {}  # O(1)
    for f in files:  # O(m) iterations
        ids = [t for t, i in info.items() if t in running and nt.owns_match(f, i["owns"])]  # O(n*f)
        if ids:  # O(1)
            out[f] = ids  # O(1)
    return out  # O(1)


def others_running(pool_path: str | Path, tids: Collection[str]) -> list[str]:  # O(pool bytes)
    """Tasks that busy pool agents are working on, other than `tids`; [] when the pool is missing or unreadable."""
    try:  # O(1)
        pool = json.loads(Path(pool_path).read_text(encoding="utf-8"))  # O(pool bytes)
        agents = pool.get("agents", [])  # O(1)
        return sorted({t for ag in agents if ag.get("busy") for t in currents(ag)  # O(a)
                       if t not in tids})  # O(a)
    except (OSError, ValueError, AttributeError, TypeError):  # O(1)
        return []  # O(1)


def baseline_dirty(plan: str | Path) -> set[str] | None:  # O(b) paths dirty before the run from stable.json; None when unknown (missing, broken, no key)
    try:  # O(1)
        data = json.loads((state.plan_dir(plan).parent / ".superlite" / "stable.json").read_text(encoding="utf-8"))  # O(size)
        got = data.get("baseline_dirty") if isinstance(data, dict) else None  # O(1)
        return {x for x in got if isinstance(x, str)} if isinstance(got, list) else None  # O(b)
    except Exception:  # missing, unreadable, not JSON, no plan folder | O(1)
        return None  # O(1)


def wave0_stubs(plan: str) -> tuple[str, list[str]] | None:  # O(1) file read
    """(T0 id, stub files) from wave0.json, or None when missing, unreadable, without `id` or without stubs."""
    try:  # O(1)
        import wave0  # O(1) lazy
        d = json.loads((wave0.sl_dir(plan) / "briefs" / "wave0.json").read_text(encoding="utf-8"))  # O(1) file read
        stubs: list[str] = [x for x in d.get("stubs") or [] if isinstance(x, str)]  # O(s)
        return (str(d["id"]), stubs) if d.get("id") and stubs else None  # O(1)
    except Exception:  # missing, unreadable, not JSON | O(1)
        return None  # O(1)


PROBE_FILE = re.compile(r"(^|/)tests/regression/(test_probe_[^/]+\.py|_probe_adapter\.py)$")  # O(1)


BRIEF_ROLES = ("fixer", "package-reviewer", "writer")  # the editing roles whose briefs hold files (not implementer, lead, research, final-reviewer) | O(1)


def busy_briefs(sd: str | Path, me: str | None, roles: Collection[str] | None = None) -> dict[str, tuple[str, str]]:  # O(w + brief size) file reads; {worker id: (task label, brief text)} of busy fixer/package-reviewer/writer workers (only `roles` of them when given)
    import fleet_state  # O(1) lazy
    out: dict[str, tuple[str, str]] = {}  # O(1)
    try:  # an unreadable fleet.json holds nothing | O(1)
        workers = fleet_state.load(sd).get("workers") or {}  # O(w)
        for wid, w in workers.items():  # O(w) iterations
            role, label = w.get("role"), w.get("task")  # O(1)
            if w.get("state") != "busy" or wid == me or not role or role in ("implementer", "lead") or not label:  # O(1)
                continue  # O(1)
            if role not in BRIEF_ROLES or (roles is not None and role not in roles):  # read-only roles (research, final-reviewer) hold nothing: their briefs name files they never edit | O(1)
                continue  # O(1)
            stored = w.get("brief")  # O(1)
            paths = ([Path(stored)] if isinstance(stored, str) and stored else []) + [Path(sd) / "briefs" / f"{label}.md", Path(sd) / "briefs" / f"{str(label).replace(',', '-')}.md"]  # O(1)
            brief = next((p for p in paths if p.is_file()), None)  # O(1) stats
            if brief is not None:  # O(1)
                out[wid] = (label, brief.read_text(encoding="utf-8", errors="replace"))  # O(brief size)
    except (OSError, AttributeError, TypeError):  # O(1)
        return {}  # O(1)
    return out  # O(1)


def review_scope(text: str) -> list[str] | None:  # O(len text); the entries of the `Files in scope:` line, None without that line
    m = re.search(r"^\s*Files in scope:(.*)$", text, re.M)  # O(len text)
    if not m:  # O(1)
        return None  # O(1)
    return [e for e in (x.strip(" `\t") for x in m.group(1).split(",")) if e]  # O(len line)


def in_review_scope(path: str, text: str) -> bool:  # O(len text + e*f)
    entries = review_scope(text)  # O(len text)
    if entries is None:  # a hand-written brief: any mention counts | O(1)
        return brief_names(text, path)  # O(len text)
    return nt.owns_match(path, entries)  # O(e)


EDITOR_ROLES = ("", "implementer", "fixer", "package-reviewer", "writer")  # busy workers that edit files | O(1)


def names_task(label: str, tid: str) -> bool:  # O(len); True when a worker's task label names tid as a whole word
    return bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(tid) + r"(?![A-Za-z0-9])", label))  # O(len)


def busy_editors(sd: str | Path, me: str | None, tid: str) -> dict[str, str]:  # O(w); {worker id: task label} of busy editing workers other than the caller whose label does not name tid
    import fleet_state  # O(1) lazy
    out: dict[str, str] = {}  # O(1)
    try:  # an unreadable fleet.json holds nothing | O(1)
        for wid, w in (fleet_state.load(sd).get("workers") or {}).items():  # O(w) iterations
            label = str(w.get("task") or "")  # O(1)
            if w.get("state") != "busy" or wid == me or (w.get("role") or "") not in EDITOR_ROLES or not label:  # O(1)
                continue  # O(1)
            if names_task(label, tid):  # O(len)
                continue  # O(1)
            out[wid] = label  # O(1)
    except (OSError, AttributeError, TypeError):  # O(1)
        return {}  # O(1)
    return out  # O(w)


def task_running(sd: Path, pool_path: str, tid: str) -> bool:  # O(pool bytes + w)
    """True when a busy pool agent's `current` lists `tid`, or a busy editing fleet worker's task label names it; unreadable files count as not running."""
    if tid in others_running(pool_path, []):  # O(pool bytes)
        return True  # O(1)
    import fleet_state  # O(1) lazy
    try:  # an unreadable fleet.json runs nothing | O(1)
        return any(w.get("state") == "busy" and (w.get("role") or "") in EDITOR_ROLES and names_task(str(w.get("task") or ""), tid)  # O(w * len)
                   for w in (fleet_state.load(sd).get("workers") or {}).values())  # O(w)
    except (OSError, ValueError, AttributeError, TypeError):  # O(1)
        return False  # O(1)


def report_files(sd: str | Path, tid: str) -> list[str]:  # O(r*B); the `files` of tid's newest fleet report (label names tid), [] when none
    best = None  # (mtime, files) | O(1)
    for p in (Path(sd) / "fleet" / "reports").glob("*.json"):  # O(r) iterations
        try:  # O(1)
            rep = json.loads(p.read_text(encoding="utf-8"))  # O(B)
            when = p.stat().st_mtime  # O(1)
        except (OSError, ValueError):  # O(1)
            continue  # O(1)
        if not isinstance(rep, dict) or tid not in [x.strip() for x in str(rep.get("label") or "").split(",")]:  # O(k)
            continue  # O(1)
        if best is None or when > best[0]:  # O(1)
            best = (when, rep.get("files"))  # O(1)
    files = best[1] if best else None  # O(1)
    return [_rel(x) for x in files if isinstance(x, str)] if isinstance(files, list) else []  # O(files)


def fresh_report(sd: Path, tid: str, since: float | None, roles: tuple[str, ...] | None = None) -> dict[str, Any] | None:  # O(r*B); tid's newest fleet report (of `roles` when given) newer than `since` (epoch seconds; None = always)
    best = None  # (mtime, report) | O(1)
    for p in (Path(sd) / "fleet" / "reports").glob("*.json") if sd else []:  # O(r) iterations
        try:  # O(1)
            rep = json.loads(p.read_text(encoding="utf-8"))  # O(B)
            when = p.stat().st_mtime  # O(1)
        except (OSError, ValueError):  # O(1)
            continue  # O(1)
        if not isinstance(rep, dict) or tid not in [x.strip() for x in str(rep.get("label") or "").split(",")]:  # O(k)
            continue  # O(1)
        if roles and rep.get("role") and rep["role"] not in roles:  # a report without a role counts | O(1)
            continue  # O(1)
        if best is None or when > best[0]:  # O(1)
            best = (when, rep)  # O(1)
    if best is None or (since is not None and best[0] <= since):  # O(1)
        return None  # O(1)
    return best[1]  # O(1)


def fresh_report_files(sd: Path, tid: str, since: float | None, roles: tuple[str, ...] | None = None) -> list[str]:  # O(r*B); the `files` of fresh_report, [] when none
    files = (fresh_report(sd, tid, since, roles) or {}).get("files")  # O(r*B)
    return [_rel(x) for x in files if isinstance(x, str)] if isinstance(files, list) else []  # O(files)


def shrunk(sha: str, files: list[str]) -> list[tuple[str, int, int]]:  # O(size of shrunk candidates) + git spawns
    """(file, old lines, new lines) of each file still present at `sha` that kept at most 30% of 100 or more lines (#1379)."""
    if not files:  # O(1)
        return []  # O(1)
    diff = git("diff", "--numstat", "-z", "--no-renames", f"{sha}^", sha, "--", *files, check=False)  # O(output) + process spawn
    out = []  # O(1)
    for row in diff.stdout.split("\0"):  # O(m) iterations
        parts = row.split("\t", 2)  # O(len)
        if len(parts) < 3 or parts[0] == "-":  # binary or empty | O(1)
            continue  # O(1)
        added, removed, f = int(parts[0]), int(parts[1]), parts[2]  # O(1)
        if removed < 70:  # 100 lines losing 70% removes at least 70: no further spawn | O(1)
            continue  # O(1)
        if not git("ls-tree", sha, "--", f, check=False).stdout:  # deleted | O(1) + process spawn
            continue  # O(1)
        before = subprocess.run(["git", "show", f"{sha}^:{f}"], capture_output=True).stdout  # O(file) + process spawn
        old = before.count(b"\n") + (1 if before and not before.endswith(b"\n") else 0)  # O(file)
        new = old - removed + added  # O(1)
        if old >= 100 and new * 10 <= old * 3:  # O(1)
            out.append((f, old, new))  # O(1)
    return out  # O(1)


def last_checkpoint(ledger: str | Path, tid: str) -> str | None:  # O(c); the sha of the newest `commit tid sha` ledger line, None when there is none or no ledger
    p = Path(ledger)  # O(1)
    if not p.exists():  # O(1)
        return None  # O(1)
    found: str | None = None  # O(1)
    for ln in p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n"):  # O(c) iterations
        m = COMMIT_LINE.match(ln)  # O(1) regex
        if m and m.group(1) == tid:  # O(1)
            m2 = re.search(r"commit\s+\S+\s+([0-9a-f]{7,40})", ln)  # O(len)
            if m2:  # COMMIT_LINE matched this line, so the search does too; keep the old value otherwise | O(1)
                found = str(m2.group(1))  # O(1)
    return found  # O(1)


def pool_readable(path: str | Path) -> bool:  # O(pool bytes); True when the pool file parses as a JSON object
    try:  # O(1)
        return isinstance(json.loads(Path(path).read_text(encoding="utf-8")), dict)  # O(pool bytes)
    except (OSError, ValueError):  # O(1)
        return False  # O(1)


def brief_names(text: str, f: str) -> bool:  # O(len text)
    return re.search(r"(?<![\w./-])" + re.escape(f) + r"(?![\w/-])", text) is not None  # O(len text)


def red_note(sd: str | Path, tid: str, owns: Sequence[str]) -> str | None:  # the stderr line for a task whose fleet report shows no red run, else None (#606) | O(r*B)
    if not (Path(sd) / "fleet" / "reports").is_dir():  # O(1) stat
        return None  # O(1)
    try:  # O(1) the note runs after the commit: a failed lookup must not crash the call
        import fleet_io  # O(1) lazy: only a fleet run has reports
        gap = fleet_io.red_gap(sd, tid, owns)  # O(r*B)
    except Exception:  # O(1)
        return None  # O(1)
    return f"{tid}: no red run ({gap}); its review must prove each new test can fail" if gap else None  # O(len)


def commit_snapshot(index: str, mine: Sequence[str], commit: Sequence[str]) -> tuple[list[str], subprocess.CompletedProcess[str] | None]:  # O(index) + git spawns
    """Commit a whole index (all git takes during a merge or cherry-pick) from a private copy, checked on that same copy, so
    a file staged meanwhile stays out (#1505): (the copy's staged files outside `mine`, git's result or None when refused)."""
    with tempfile.TemporaryDirectory() as d:  # O(1)
        env = {**os.environ, "GIT_INDEX_FILE": shutil.copy2(index, d)}  # O(index)
        out = git("diff", "--cached", "--name-only", "--no-renames", "-z", env=env).stdout  # O(index) + process spawn
        foreign = sorted({f for f in out.split("\0") if f} - {f.rstrip("/") for f in mine})  # O(m log m)
        return foreign, None if foreign else git(*commit, check=False, env=env)  # O(m) + process spawn


FIX_ID = re.compile(r"F-(?:[A-Z]{1,3}\d+[A-Za-z]?|C)-\d+")  # the middle part is a task id or C, as findings route emits it | O(1)


def fix_ids(values: Iterable[str]) -> list[str]:  # O(k); the ids of --fix values (repeated or comma-joined), first-seen order; a bad id exits 2 naming the form
    ids: list[str] = []  # O(1)
    for v in values:  # O(k)
        for x in (p.strip() for p in v.split(",")):  # O(len v)
            if not FIX_ID.fullmatch(x):  # O(1)
                nt.die(f"--fix takes finding ids like F-T3-1 (or F-C-1), not {x!r}")  # O(1)
            if x not in ids:  # O(k)
                ids.append(x)  # O(1)
    return ids  # O(1)


def fix_mark(sd: Path, ids: list[str]) -> autocommit.FixMark:  # O(r); the problem of the newest ledger row of the first id, "" without one
    rows = [r for r in finding_check.load(sd) if r.get("id") == ids[0]]  # O(r)
    return autocommit.FixMark(tuple(ids), str(rows[-1].get("problem") or "") if rows else "")  # O(1)


def commit_one(a: argparse.Namespace, tid: str, info: dict[str, dict[str, Any]], own_files: Collection[str]) -> tuple[int, str | None]:  # O(m*o + py size) + git spawns (status, add, commit, rev-parse)
    """Commit one task; (exit code, sha or None). Files other tasks own are left alone. A task not committed leaves its
    reason in a.failed[tid] for the `Tn FAILED: <reason>` line."""
    def fail(code: int, why: str) -> tuple[int, None]:  # O(1)
        a.failed[tid] = why  # O(1)
        return code, None  # O(1)
    if tid not in info:  # O(1)
        print(f"error: unknown task {tid}", file=sys.stderr)  # O(1)
        return fail(2, "unknown task")  # O(1)
    task = info[tid]  # O(1)
    owns = task["owns"]  # O(1)
    if not owns:  # O(1)
        print(f"error: {tid} has no Owns line", file=sys.stderr)  # O(1)
        return fail(2, "no Owns line")  # O(1)
    owns = owns + [o for o in SHARED_OWNS if o not in owns]  # O(f)
    other = [o for t, i in info.items() if t != tid for o in i["owns"]  # O(o)
             if o not in SHARED_OWNS]

    call = getattr(a, "task", [tid])  # O(1)
    claimed = {}  # file -> claimer outside this call, no line printed yet | O(1)
    busy_held = {}  # O(1)
    mine, out_of_scope, theirs = [], [], []  # theirs: files another task owns, no ruling | O(1)
    w0, done = getattr(a, "w0", None), committed_tasks(a.ledger)  # stub record of T0, tasks already committed | O(c)
    skip = plan_folder(a.plan)  # O(1) + process spawn
    cand = []  # modified tracked tests no task owns: left out of the checkpoint (#1505) | O(1)
    entries = changed_entries()  # O(m log m) + process spawn
    live = {f for f, _ in entries}  # O(m)
    also = [_rel(f).rstrip("/") for f in (getattr(a, "also", None) or [])]  # O(k)
    hit = lambda f, e: f == e or f.startswith(e + "/")  # file, or file under a directory entry | O(len f)
    ruled = {e.replace("\\", "/").rstrip("/"): t for e, t in {**also_owned(a.ledger), **getattr(a, "claims", {})}.items()}  # ledger rulings and claims | O(c)
    named = {}  # entry -> name as given (directory entries keep the user's text) | O(1)
    for raw in (getattr(a, "also", None) or []):  # O(k) iterations
        named[_rel(raw).rstrip("/")] = raw if raw.replace("\\", "/").endswith("/") else _rel(raw)  # O(1)
    for e in also:  # O(k) iterations
        if not any(hit(f, e) for f in live):  # O(m)
            print(f"also {e}: unchanged, ignored", file=sys.stderr)  # O(1)
    also = [e for e in also if any(hit(f, e) for f in live)]  # entries committed with this task whoever owns them | O(k*m)
    for f, code in entries:  # O(m) iterations
        if any(hit(f, e) for e in also):  # O(k)
            mine.append(f)  # O(1)
            continue  # O(1)
        if skip and f.startswith(skip) and not nt.owns_match(f, owns):  # plan folder: only owned paths count | O(f)
            continue  # O(1)
        if f.startswith("docs/") and f.endswith(".md") and not nt.owns_match(f, owns):  # docs: only owned ones count | O(f)
            continue  # O(1)
        if f in own_files and not nt.owns_match(f, owns):  # O(f)
            continue  # O(1)
        if w0 and tid == w0[0] and tid not in done and nt.owns_match(f, w0[1]) and not any(  # a stub whose owner is not committed yet: T0 commits it | O(t*o)
                t2 in done and nt.owns_match(f, i2["owns"]) for t2, i2 in info.items() if t2 != tid):  # O(t*o)
            mine.append(f)  # O(1)
            continue  # O(1)
        if tid == "T0" and nt.owns_match(f, other):  # Wave 0 globs never take another task's file | O(f)
            continue  # O(1)
        if nt.owns_match(f, owns):  # O(f)
            mine.append(f)  # O(1)
        elif nt.owns_match(f, other):  # O(o)
            t2 = next((t3 for e, t3 in ruled.items() if t3 != tid and hit(f, e)), None)  # the claimer: first ruling or claim naming the file | O(r*len f)
            if t2 is None:  # no ruling or claim | O(1)
                theirs.append(f)  # O(1)
            elif t2 not in call:  # a claimer in this call commits the file itself | O(call)
                claimed[f] = t2  # O(1)
            continue  # another task's file, built in parallel in this tree: leave it alone | O(1)
        elif os.path.basename(f) == "docs.md" and docs_joins(f, task["owns"]):  # a folder's docs.md joins the task owning a path in it | O(o)
            mine.append(f)  # O(1)
        elif shared_test(f, code):  # a test outside every Owns stays out unless --also or --claim names it | O(len path)
            cand.append(f)  # O(1)
        else:  # O(1)
            out_of_scope.append(f)  # O(1)

    if out_of_scope and not autocommit.is_on():  # a file already in the parent checkpoint (an earlier --also) is no new change | O(1)
        keep = set(changed_vs_parent(out_of_scope))  # O(m) + process spawns
        out_of_scope = [f for f in out_of_scope if f in keep]  # O(m)
    back = reverted_owned(owns, live, a.plan)  # an owned file only the checkpoints hold, deleted or restored to HEAD since | O(e*f) + process spawns
    for f in back:  # O(m) iterations
        if os.path.lexists(f):  # a deleted one prints nothing | O(1) stat
            print(f"restored {f} (back to its HEAD content)", file=sys.stderr)  # O(1)
    mine += back  # O(m)
    for f in (changed_vs_parent(cand) if cand else []):  # a test already in the parent checkpoint is no new change | O(m) + process spawns
        if note_once(a, f"unowned-test {f}", quiet=True):  # one note per file and call, whichever task of the call meets it first | O(1)
            print(f"left uncommitted (a test outside {tid}'s Owns; if {tid} changed it: commit_task {tid} --also {shlex.quote(f)} --ruling TEXT): {f}", file=sys.stderr)  # O(len f)

    pool_path = getattr(a, "pool", None) or state.pool_path()  # O(1)
    running = others_running(pool_path, call) if theirs or mine or claimed else []  # tasks running outside this call | O(pool bytes)
    owned = {f: committed_owners(f, info, call, done, running) for f in theirs}  # O(m*n*f)
    owned = {f: o for f, o in owned.items() if o}  # O(m)
    if owned:  # a file changed after its committed owner's checkpoint: say so (#397) | O(1)
        if not hasattr(a, "owned_notes"):  # printed by main after the last task of the call (#667) | O(1)
            a.owned_notes = {}  # O(1)
        a.owned_notes.update(owned)  # O(m)
    for f in (changed_vs_parent(list(claimed)) if claimed else []):  # a claimed file equal to the newest checkpoint prints nothing (#419) | O(m) + process spawns
        t2 = claimed[f]  # O(1)
        if t2 in done and t2 not in running:  # O(call)
            note_once(a, f"left uncommitted (claimed by {t2}, changed after its checkpoint; run commit_task {t2}): {f}")  # O(1)
        else:  # O(1)
            note_once(a, f"left uncommitted (claimed by {t2}; commit_task {t2} commits it once {t2} is done): {f}")  # O(1)
    running_tid = others_running(pool_path, [tid]) if out_of_scope else []  # a batch agent's in-call sibling counts here | O(pool bytes)
    if out_of_scope and running_tid:  # a running task's stray file is not this task's block | O(m)
        for f in out_of_scope:  # O(m) iterations
            note_once(a, f"left uncommitted (another task is running: {', '.join(running_tid)}): {f}")  # O(1)
        out_of_scope = []  # O(1)
    base: set[str] | None = None  # O(1)
    if out_of_scope:  # O(1)
        base = baseline_dirty(a.plan)  # O(b)
        unrelated = [f for f in out_of_scope if base is not None and f not in base]  # the run recorded its start and this file is not in it: not this task's (#179) | O(m)
        out_of_scope = [f for f in out_of_scope if f not in unrelated]  # a file dirty before the run, or with no baseline known, blocks as before | O(m)
        for f in unrelated:  # O(m) iterations
            if f not in a.left:  # once per call, not per task | O(1)
                a.left.add(f)  # O(1)
                print(f"left uncommitted (outside every Owns): {f}", file=sys.stderr)  # stdout stays the bare SHA | O(1)
        if unrelated:  # O(1)
            nt.add_incidents(a.log, [(f, 0, f"{tid}: {f} left uncommitted (outside every Owns)", "workaround", "commit_task", "accepted")  # O(m) one append
                                     for f in unrelated])
    if out_of_scope:  # O(1)
        why = {f: (" (dirty before the run)" if base and f in base else "") for f in out_of_scope}  # O(m)
        for f in out_of_scope:  # O(m) iterations
            print(f"out-of-scope {f}{why[f]}")  # O(1)
            a.blocked.add(f)  # O(1)
        log_incidents(a.log, tid, [(f, 0, f"change outside Owns{why[f]} blocked by commit_task; "  # O(m) one append
                                    "nothing committed") for f in out_of_scope])
        return fail(1, "out-of-scope " + ", ".join(out_of_scope[:5]) + (" ..." if len(out_of_scope) > 5 else ""))  # O(m)
    owners_of: dict[str, list[str]] = {}  # O(1)
    since: float | None = None  # O(1)
    sd_: Any = getattr(a, "sd", None)  # O(1)
    cands = []  # changed files another task owns, no owner in this call: maybe this task's edit (#907) | O(1)
    if theirs:  # O(1)
        owners_of = {f: [t for t, i in info.items() if t != tid and nt.owns_match(f, i["owns"])] for f in theirs}  # O(m*n*f)
        cands = [f for f in theirs if not any(t in call for t in owners_of[f])]  # O(m*call)
        cands = changed_vs_parent(cands) if cands else []  # O(m) + process spawns
    if cands:  # O(1)
        ck = last_checkpoint(a.ledger, tid)  # O(c)
        if ck:  # O(1)
            cp = git("show", "-s", "--format=%ct", ck, check=False)  # O(1) + process spawn
            since = float(cp.stdout.strip()) if cp.returncode == 0 and cp.stdout.strip().isdigit() else None  # O(1)
        reported = set(fresh_report_files(sd_, tid, since))  # O(r*B)
        edits = [f for f in cands if f in reported]  # O(m)
        rest = [f for f in cands if f not in reported]  # O(m)
        if rest and call == [tid]:  # no report names it: only Tn can have written it | O(1)
            me = os.environ.get("SUPERLITE_FLEET_WORKER")  # O(1)
            base = baseline_dirty(a.plan)  # O(b)
            if pool_readable(pool_path) and not others_running(pool_path, call) and base is not None \
                    and not (sd_ and busy_editors(sd_, me, tid)):  # O(pool bytes + w)
                edits += [f for f in rest if f not in base  # O(m*n)
                          and not any(t in done or t in running for t in owners_of[f])]
        edits = sorted(edits)  # O(m log m)
    else:  # O(1)
        edits = []  # O(1)
    if edits:  # nothing staged: the hunk would ride in with its owner later (#907) | O(1)
        if getattr(a, "owned_notes", None):  # the failure says it already | O(m)
            for f in edits:  # O(m) iterations
                a.owned_notes.pop(f, None)  # O(1)
        reason = "; ".join(f"edits {f} owned by {', '.join(owners_of[f])}" for f in edits)  # O(m*n)
        plan_arg = getattr(a, "plan_arg", a.plan)  # O(1)
        unlisted = []  # edits tid's own report does not list: left to their owners (#1379) | O(1)
        if sd_ and fresh_report(sd_, tid, since) is not None:  # no report at all (fleet off): every edit keeps the --also cue | O(r*B)
            own = set(fresh_report_files(sd_, tid, since, roles=("implementer", "fixer")))  # O(r*B)
            unlisted = [f for f in edits if f not in own and any(t in done or t in running for t in owners_of[f])]  # an owner that never ran has nothing to commit | O(m*n)
        listed = [f for f in edits if f not in unlisted]  # O(m^2)
        groups = {}  # owners -> unlisted files | O(1)
        for f in unlisted:  # O(m) iterations
            groups.setdefault(tuple(owners_of[f]), []).append(f)  # O(n)
        order = list(info)  # O(n)
        for owners, fs in sorted(groups.items(), key=lambda g: [order.index(t) for t in g[0]]):  # owners in plan order | O(g log g * n)
            what = f"{', '.join(fs)} {'is' if len(fs) == 1 else 'are'} not in {tid}'s report; leave {'it to its' if len(fs) == 1 else 'them to their'} owner"  # O(m)
            busy = [t for t in owners if t in running]  # O(n)
            if busy:  # O(1)
                note_once(a, f"next: {what}: once {', '.join(busy)} {'is' if len(busy) == 1 else 'are'} done: commit_task {' '.join(owners)} {tid} --plan {plan_arg}")  # O(n)
            else:  # O(1)
                note_once(a, f"next: {what}: commit_task {' '.join(owners)} --plan {plan_arg}, then commit_task {tid} --plan {plan_arg}")  # O(n)
        run_owners = [t for t in info if any(t in running and t in owners_of[f] for f in listed)]  # plan order | O(n*m)
        every_run = all(any(t in running for t in owners_of[f]) for f in listed)  # O(m*n)
        also_call = f"commit_task {tid} --also {' '.join(map(shlex.quote, listed))} --ruling TEXT --plan {plan_arg}"  # O(m)
        if not listed:  # O(1)
            pass  # O(1)
        elif every_run:  # O(1)
            who = f"{run_owners[0]} is" if len(run_owners) == 1 else f"{', '.join(run_owners)} are"  # O(n)
            note_once(a, f"next: once {who} done: commit_task {' '.join(run_owners)} {tid} --plan {plan_arg}, or {also_call}")  # O(1)
        else:  # O(1)
            note_once(a, f"next: {also_call}")  # O(1)
        return fail(1, reason)  # O(m)
    sib: list[str] = []  # O(1)
    files = ""  # O(1)
    held = {}  # file -> running siblings that also own it (#399) | O(1)
    if running and mine and not (w0 and tid == w0[0]):  # Wave 0 stubs commit while their owner runs; a running sibling's edits in a shared file stay out of this checkpoint | O(1)
        cand_hold = [f for f in mine if not any(hit(f, e) for e in also)  # --also entries and files this task is ruled to commit are never held | O(m*k)
                     and not any(t3 == tid and hit(f, e) for e, t3 in ruled.items())]  # O(m*r)
        shared_run = running_shared(cand_hold, info, running)  # O(m*n*f)
        if shared_run:  # O(1)
            diff = set(changed_vs_parent(list(shared_run)))  # O(m) + process spawns
            held = {f: ids for f, ids in shared_run.items() if f in diff}  # O(m)
    if held:  # O(1)
        mine = [f for f in mine if f not in held]  # O(m)
        sib = [t for t in info if any(t in ids for ids in held.values())]  # plan order | O(n*m)
        files = ", ".join(sorted(held))  # O(m log m)
        note_once(a, f"left uncommitted (shared with running {', '.join(sib)}; commit_task {tid} again once it is done): {files}")  # O(1)
    sd_r = getattr(a, "sd", None)  # O(1)
    revs = busy_briefs(sd_r, os.environ.get("SUPERLITE_FLEET_WORKER"), roles=("package-reviewer",)) if mine and sd_r else {}  # O(w + brief size)
    if revs:  # a busy package-reviewer's scope: its files may be mid-mutation (#1097) | O(1)
        rev_who = {f: [(wid, lab) for wid, (lab, text) in sorted(revs.items()) if in_review_scope(f, text)] for f in mine}  # O(m*w*brief size)
        rev_files = set(changed_vs_parent([f for f, w in rev_who.items() if w]) if any(rev_who.values()) else [])  # O(m) + process spawns
        mine = [f for f in mine if f not in rev_files]  # O(m)
        for f in sorted(rev_files):  # O(m) iterations
            who = rev_who[f]  # O(1)
            names = ", ".join(f"{wid} ({lab})" for wid, lab in who)  # O(w)
            if len(who) == 1:  # O(1)
                note_once(a, f"left uncommitted (in the review scope of busy {names}; commit_task {tid} again once it is done): {f}")  # O(w)
            else:  # O(1)
                note_once(a, f"left uncommitted (in the review scope of busy {names}; commit_task {tid} again once they are done): {f}")  # O(w)
            busy_held[f] = who  # O(1)
    if not mine or ((held or busy_held) and not changed_vs_parent(mine)):  # nothing, or only held files differ from the newest checkpoint (#667) | O(m) + process spawns
        print(f"nothing to commit for {tid}", file=sys.stderr)  # O(1)
        if held:  # O(1)
            return fail(1, f"nothing to commit; held for running {', '.join(sib)}: {files}")  # O(1)
        if busy_held:  # O(1)
            ids = sorted({wid for who in busy_held.values() for wid, _ in who})  # O(m*w)
            return fail(1, f"nothing to commit; held for busy {', '.join(ids)}: {', '.join(sorted(busy_held))}")  # O(m log m)
        return fail(1, "nothing to commit")  # O(1)

    present = [f for f in mine if os.path.exists(f)]  # O(m) stat
    py = [f for f in present if f.endswith(".py")]  # O(m)
    problems = syntax_errors(py)  # O(size of py files)
    if not problems:  # O(1)
        gate = []  # skip and warn notes from the import check | O(1)
        for f in py:  # O(m_py) iterations
            if is_fixture(f):  # O(1)
                print(f"import check skipped (fixture): {f}", file=sys.stderr)  # O(1)
            elif Path(f).name == "__main__.py":  # O(1)
                print(f"import check skipped (__main__ runs the program): {f}", file=sys.stderr)  # O(1)
        problems = import_errors([f for f in py if is_module(f)], a.roots, notes=gate,
                                stubs={t for t in info if t != tid and t not in done})  # O(m_py * import cost) + process spawn
        for kind, f, line, msg in gate:  # O(notes) iterations
            if kind == "skip":  # O(1)
                print(f"import check skipped ({msg}): {f}", file=sys.stderr)  # O(1)
            elif kind == "env":  # O(1)
                print(f"import warning {f}:{line} {msg}", file=sys.stderr)  # O(1)
            elif kind == "venv":  # O(1)
                print(f"import check: {msg}", file=sys.stderr)  # O(1)
            elif kind == "stub":  # O(1)
                print(f"import warning {f}:{line} {msg}", file=sys.stderr)  # O(1)
            else:  # O(1)
                print(f"import warning {f}:{line} {msg} (optional dependency not installed; not blocking)", file=sys.stderr)  # O(1)
    if problems:  # O(1)
        shown = [f"{'syntax' if msg.startswith('SyntaxError') else 'import'} {f}:{line} {msg}" for f, line, msg in problems]  # O(problems)
        for ln in shown:  # O(problems) iterations
            print(ln)  # O(1)
        log_incidents(a.log, tid, [(f, line, f"{msg}; nothing committed")  # O(problems) one append
                                   for f, line, msg in problems])
        return fail(1, "; ".join(shown[:3]) + (" ..." if len(shown) > 3 else ""))  # O(problems)

    reused = False  # O(1)
    if autocommit.is_on():  # opt-in: a real commit on the user's branch | O(1)
        indexed = set(git("--literal-pathspecs", "ls-files", "-z", "--", *mine).stdout.split("\0"))  # O(m) + process spawn
        add = [f for f in mine if os.path.lexists(f) or f in indexed]  # a staged deletion (git rm) has nothing left to add | O(m) stat
        before = index_entries(add) if add else {}  # the index entries a failure puts back (#1625) | O(e) + process spawn
        after: dict[str, list[str]] = {}  # O(1)
        ita: set[str] = set()  # paths staged as intent-to-add before the call | O(1)
        empty = empty_blob() if before else ""  # one id for every record | O(1) + process spawn
        if any(r.split()[1] == empty for v in before.values() for r in v):  # O(e)
            ita = {rec[3:] for rec in git("--literal-pathspecs", "status", "--porcelain", "-z", "--untracked-files=no", "--", *add).stdout.split("\0") if rec.startswith(" A ")}  # O(e) + process spawn

        def put_back() -> None:  # O(e) + process spawns
            text = restore_index(add, before, after, ita)  # O(e) + process spawns
            if text:  # O(1)
                print(f"{tid}: the index was not put back ({text}); staged by this call: {', '.join(add)}", file=sys.stderr)  # O(m)

        def undo(why: str) -> tuple[int, None]:  # put the index back, then fail | O(e) + process spawns
            put_back()  # O(e) + process spawns
            return fail(1, why)  # O(1)
        try:  # an nt.die between the add and the commit still puts the index back | O(1)
            if add:  # O(1)
                git("--literal-pathspecs", "add", "-A", "--", *add)  # O(m) + process spawn
                after = index_entries(add)  # O(e) + process spawn
            fix = fix_mark(a.sd, a.fix) if getattr(a, "fix", None) else None  # O(r) file read
            title = autocommit.fix_subject(tid, fix, a.plan) if fix else autocommit.subject(tid, task["title"], a.plan)  # O(L) file read
            trailers = autocommit.stored_trailers()  # the run's stored attribution lines (#1218) | O(file)
            commit = ["--literal-pathspecs", "commit", "-m", title, *(["-m", "\n".join(trailers)] if trailers else [])]  # O(1)
            index, *heads = git("rev-parse", "--git-path", "index", "--git-path", "MERGE_HEAD", "--git-path", "CHERRY_PICK_HEAD").stdout.splitlines()  # O(1) + process spawn
            if any(os.path.exists(h) for h in heads):  # git takes no partial commit now | O(1) stat
                foreign, r = commit_snapshot(index, mine, commit)  # O(index) + git spawns
                if r is None:  # O(1)
                    return undo("a merge or cherry-pick is in progress and the index holds files outside this commit: "  # O(m)
                                + ", ".join(foreign[:5]) + (" ..." if len(foreign) > 5 else ""))
            else:  # always name the paths: a file staged at any moment stays out (#1505) | O(1)
                staged = set(git("diff", "--cached", "--name-only", "--no-renames", "-z").stdout.split("\0"))  # O(index) + process spawn
                own = [f.rstrip("/") for f in mine if f.rstrip("/") in staged]  # O(m)
                if not own:  # no path here would commit the whole index | O(1)
                    return undo("nothing to commit")  # O(1)
                r = git(*commit, "--", *own, check=False)  # O(m) + process spawn
            if r.returncode != 0:  # O(1)
                err = (r.stderr or r.stdout).strip()  # O(len)
                print(err, file=sys.stderr)  # O(1)
                return undo("git commit failed: " + (err.splitlines() or ["no output"])[0][:120])  # O(len)
            sha = git("rev-parse", "HEAD").stdout.strip()  # O(1) + process spawn
        except SystemExit:  # O(1)
            put_back()  # O(e) + process spawns
            raise  # O(1)
    else:  # default: shadow checkpoint under refs/superlite, HEAD/branch/index/tree untouched | O(m) + git spawns
        sha, reused = autocommit.record(tid, task["title"], mine, a.plan, fix=fix_mark(a.sd, a.fix) if getattr(a, "fix", None) else None)  # O(m + r) + process spawn
        if reused:  # nothing changed since the task's own checkpoint: no new commit | O(1)
            if not hasattr(a, "unchanged"):  # O(1)
                a.unchanged = set()  # O(1)
            a.unchanged.add(tid)  # O(1)
    if tid not in done or not reused:  # a reused checkpoint is in the ledger already | O(1)
        append_ledger(a.ledger, f"- commit {tid} {sha[:10]} {task['title']}")  # O(1) file I/O
    for f in also:  # O(k) iterations
        append_ledger(a.ledger, f"- Ruling: {tid} also commits {ledger_name(named.get(f, f))} - {a.ruling}")  # O(1) file I/O
    resolve_blocked(a.log, tid, set(mine))  # O(log size)
    if not reused:  # O(1)
        warned = []  # O(1)
        for f, old, new in shrunk(sha, mine):  # O(size of shrunk files) + git spawns
            text = f"{tid}: {f} lost {old - new} of {old} lines ({round((old - new) * 100 / old)}%); check that a write did not truncate it (#1379)"  # O(1)
            print(text, file=sys.stderr)  # O(1)
            warned.append((f, 0, text, "unsure", "commit_task", "open"))  # O(1)
        nt.add_incidents(a.log, warned)  # O(k) one append
        pf = sorted(f for f in mine if PROBE_FILE.search(f) and os.path.exists(f))  # O(m log m) stat
        if pf:  # O(1)
            a.probe_files[tid] = pf  # O(1)
        launch_probes(sha, a.plan)  # O(L) + process spawn
        launch_seam_checks(a.plan, tid, a.ledger, a.log)  # O(c + s) + process spawn per seam (graph memoized)
    return 0, sha  # O(1)


def main(argv: list[str] | None = None) -> int:  # O(L + t*(m*o)) + git spawns per task; one process for all tasks
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])  # O(1)
    ap.add_argument("task", nargs="*", help="one or more task ids, committed in order")  # O(1)
    ap.add_argument("--plan", help=f"default: {nt.DEFAULT_PLAN}")  # O(1)
    ap.add_argument("--ledger", help="default: progress.md of the run folder")  # O(1)
    ap.add_argument("--log", help="default: incidents.jsonl of the run folder")  # O(1)
    ap.add_argument("--allow-other-tasks", action="store_true",  # O(1)
                    help="no-op alias (kept for compatibility): other tasks' files are always left alone")  # O(1)
    ap.add_argument("--dispatch", action="store_true",  # O(1)
                    help="after committing, print `dispatch` output (next tasks and agents)")  # O(1)
    ap.add_argument("--pool", help="pool for --dispatch; default: pool.json of the run folder")  # O(1)
    ap.add_argument("--running", help="running tasks for --dispatch (default: from the pool)")  # O(1)
    ap.add_argument("--cap", type=int, default=10, help="cap for --dispatch")  # O(1)
    ap.add_argument("--batch", type=int, help="batch for --dispatch (1 = one task per agent); default: the plan's experiment claim")  # O(1)
    ap.add_argument("--also", action="extend", nargs="+", default=[], metavar="FILE",  # O(1)
                    help="commit FILE with the one named task even if another task owns it or nobody does")  # O(1)
    ap.add_argument("--claim", action="extend", nargs="+", default=[], metavar="FILE",  # O(1)
                    help="record that the one named task also commits FILE (needs --ruling); commits nothing")  # O(1)
    ap.add_argument("--ruling", help="why --also or --claim is needed; written to the ledger")  # O(1)
    ap.add_argument("--fix", action="append", default=[], metavar="IDS",  # O(1)
                    help="the checkpoint of one task closes these findings (F-Tn-k[,F-Tn-m], repeatable): fix subject and fix mark")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    given = bool(a.plan)  # O(1)
    plan_arg = a.plan or nt.DEFAULT_PLAN  # the --plan value as passed, for the dismiss hint | O(1)
    sd = state.for_plan(a.plan) if a.plan else state.resolve()  # the run folder: --plan's own once started (#178), else the session's | O(d)
    a.sd = sd  # O(1)
    a.plan_arg = plan_arg  # O(1)
    if a.plan and os.path.isdir(a.plan):  # a run folder as --plan: its plan file (#456) | O(1) stat
        import orchestrator  # O(1) lazy
        found = orchestrator.plan_file(state.plan_dir(a.plan))  # O(file)
        if found is None:  # O(1)
            print(f"error: --plan {a.plan} is a run folder with no plan file (stable.json, pool.json or plan.md name none); pass the plan file", file=sys.stderr)  # O(1)
            return 2  # O(1)
        a.plan = str(found)  # O(1)
    if not a.plan:  # the session run's own plan (stable.json, pool.json, sd/plan.md), else the default | O(file)
        import orchestrator  # O(1) lazy
        found = orchestrator.plan_file(sd)  # O(file)
        a.plan = str(found) if found else nt.DEFAULT_PLAN  # O(1)
    if not a.claim:  # a claim only writes a ruling | O(1)
        import render_edit  # O(1) lazy
        left = render_edit.applied(sd)  # O(a log a)
        if left:  # O(1)
            print(f"BLOCKED: render edits still applied: {', '.join(left)}; run sl render_edit restore first")  # O(a)
            return 2  # O(1)
    a.ledger = a.ledger or str(sd / "progress.md")  # defaults follow the parsed --plan, not the session's binding | O(1)
    a.log = a.log or str(sd / "incidents.jsonl")  # O(1)
    a.pool = a.pool or str(sd / "pool.json")  # O(1)
    root = state.git_root(a.plan) if given else state.default_root()  # O(d) stat walk, no spawn; no --plan: the project root (#1131)
    if root and Path(root).resolve() != Path.cwd().resolve():  # --plan in another checkout: work there (#365) | O(1)
        a.plan, a.ledger, a.log, a.pool = (os.path.abspath(x) for x in (a.plan, a.ledger, a.log, a.pool))  # O(1)
        os.chdir(root)  # O(1)
        os.environ["PWD"] = str(root)  # O(1)
    ids = [x for x in a.also + a.claim if re.fullmatch(r"T\d+", x) and not os.path.exists(x)]  # `--also F T1`: the greedy flag took the task id | O(k)
    a.also = [x for x in a.also if x not in ids]  # O(k)
    a.claim = [x for x in a.claim if x not in ids]  # `--claim F T1` too | O(k)
    a.task = a.task + ids  # O(k)
    if not a.task:  # O(1)
        ap.error("the following arguments are required: task")  # O(1)
    if a.also and not a.ruling:  # O(1)
        nt.die("--also needs --ruling TEXT")  # O(1)
    if a.claim and not a.ruling:  # O(1)
        nt.die("--claim needs --ruling TEXT")  # O(1)
    a.fix = fix_ids(a.fix)  # O(k)
    if a.fix and (a.claim or len(a.task) != 1):  # O(1)
        nt.die("--fix takes one task and cannot be combined with --claim")  # O(1)
    if a.claim and a.also:  # O(1)
        nt.die("--claim and --also cannot be combined")  # O(1)
    if a.claim and len(a.task) != 1:  # O(1)
        files = " ".join(map(shlex.quote, a.claim))  # a spaced path stays one argument (#1214) | O(k)
        nt.die(f"--claim takes one task and commits nothing; to commit {files} with {a.task[0]} and commit {' '.join(a.task[1:])} in one call: "  # O(k)
               f"commit_task {' '.join(a.task)} --also {files} --ruling TEXT")  # O(k)

    info = nt.parse_plan(a.plan)  # O(L) parse plan, once for every task
    if "T0" not in info:  # a Wave 0 task synthesized by `wave0` | O(1)
        import wave0  # O(1) lazy
        w0 = wave0.synth_info(a.plan)  # O(1) file read
        if w0:  # O(1)
            info["T0"] = {"id": "T0", "title": w0["title"], "owns": w0["owns"], "body": ""}  # O(1)
    a.w0 = wave0_stubs(a.plan)  # O(1) file read, once per call
    add_also_owns(info, a.ledger)  # O(c + o) --also files stay owned by their task
    if a.claim:  # a claim only records the ruling: nothing is committed | O(k)
        if a.task[0] not in info:  # O(1)
            nt.die(f"unknown task {a.task[0]}")  # O(1)
        for raw in a.claim:  # O(k) iterations
            name = raw if raw.replace("\\", "/").endswith("/") else _rel(raw)  # O(1)
            append_ledger(a.ledger, f"- Ruling: {a.task[0]} also commits {ledger_name(name)} - {a.ruling}")  # O(1) file I/O
            print(f"{a.task[0]} claimed {name}")  # O(1)
        tid = a.task[0]  # O(1)
        busy = task_running(sd, a.pool, tid)  # a running task's files are not ready to commit (#1212) | O(pool bytes + w)
        tail = f" once {tid} reports DONE (a claim commits nothing; {tid} is still running)" if busy else " (a claim commits nothing; it records the ruling)"  # O(1)
        print(f"next: commit_task {tid} --plan {plan_arg}{tail}")  # O(1)
        return 0  # O(1)
    a.claims = {}  # entry -> task for this call's --also, known to every task in the call | O(1)
    if a.also and a.task[0] in info:  # O(k)
        for raw in a.also:  # O(k) iterations
            e = _rel(raw).rstrip("/")  # O(1)
            a.claims[e] = a.task[0]  # O(1)
            if e not in info[a.task[0]]["owns"]:  # O(o)
                info[a.task[0]]["owns"] = info[a.task[0]]["owns"] + [e]  # O(o)
    unknown = [t for t in a.task if t not in info]  # O(t)
    if len(a.task) == 1 and unknown:  # O(1)
        nt.die(f"unknown task {unknown[0]}")  # O(1)
    if len(a.task) == 1 and not info[a.task[0]]["owns"]:  # O(1)
        nt.die(f"{a.task[0]} has no Owns line")  # O(1)
    setup_exclude()  # O(x) + process spawn, once

    own_files = set()  # bookkeeping files of the run itself, never in scope | O(1)
    for p in (a.plan, a.ledger, a.log):  # O(1) iterations (3 paths)
        try:  # O(1)
            own_files.add(Path(p).resolve().relative_to(Path.cwd().resolve()).as_posix())  # O(1)
        except ValueError:  # O(1)
            pass  # O(1)

    a.roots = pyroots.import_roots(Path("."), a.plan)  # O(dirs) once per process
    a.blocked = set()  # files reported out-of-scope by any task | O(1)
    a.left = set()  # unrelated files already listed as left uncommitted | O(1)
    a.failed = {}  # task -> why it was not checkpointed | O(1)
    a.probe_files = {}  # task -> generated probe files its new checkpoint took | O(1)
    worst = 0  # O(1)
    committed = []  # O(1)
    also_all = a.also  # only the first task receives --also | O(1)
    for i, tid in enumerate(a.task):  # O(t) iterations
        a.also = also_all if i == 0 else []  # O(1)
        code, sha = commit_one(a, tid, info, own_files)  # see commit_one
        add_also_owns(info, a.ledger)  # O(c + o) rulings just recorded
        worst = max(worst, code)  # O(1)
        if sha:  # O(1)
            committed.append(tid)  # O(1)
            if tid in getattr(a, "unchanged", ()):  # O(1)
                print(f"{tid}: no change since its last checkpoint {sha}")  # O(1)
            else:  # O(1)
                print(sha if len(a.task) == 1 else f"{tid} {sha}")  # O(1)
                note = red_note(sd, tid, info[tid]["owns"])  # O(r*B)
                if note:  # O(1)
                    print(note, file=sys.stderr)  # O(1)
                if tid in a.probe_files:  # O(1)
                    pf = a.probe_files[tid]  # O(1)
                    tests = [Path(f).stem for f in pf if Path(f).name != "_probe_adapter.py"]  # O(m)
                    hint = f"; only if ruled no defect: sl probe_run --dismiss {tests[0]} --plan {plan_arg}; a test for a fixed defect stays" if tests else ""  # O(1) (#1323)
                    print(f"{tid}: probe files committed: {' '.join(pf)} (a background probe_run wrote them{hint})")  # O(m)
        else:  # a task that is not checkpointed always says so, one task or several (#179) | O(1)
            print(f"{tid} FAILED: {a.failed.get(tid, 'not checkpointed')}")  # O(1)
    if committed and not autocommit.is_on():  # the SHA is a hidden checkpoint: say how to get branch commits (#1606) | O(c)
        print(f"{' '.join(committed)}: checkpoint, not on the branch: sl autocommit apply --plan {shlex.quote(plan_arg if given else a.plan)}", file=sys.stderr)  # O(c)
    if getattr(a, "owned_notes", None):  # a file a later task of this call checkpointed prints nothing (#667) | O(m) + process spawns
        for f in changed_vs_parent(list(a.owned_notes)):  # O(m)
            note_once(a, f"left uncommitted (owned by {', '.join(a.owned_notes[f])}, changed after its checkpoint; run commit_task {a.owned_notes[f][0]}): {f}")  # O(1)
    if a.blocked:  # one hint for every task, not one per task | O(1)
        print("hint: commit or exclude these files, they are outside every Owns: " + ", ".join(sorted(a.blocked)))  # O(b log b)
    release_agents(a.pool, committed)  # O(pool bytes)
    try:  # a checkpointed task's test tree is not needed again; best effort (#614) | O(c) drops
        import trees  # O(1) lazy
        gone = [t for t in committed if not trees.is_busy(".", t) and trees.drop(".", t)]  # O(c) drops
        if gone:  # O(1)
            print("commit_task: removed test tree(s) nothing needs: " + ", ".join(gone), file=sys.stderr)  # O(c)
    except Exception:  # O(1)
        pass  # O(1)

    if a.dispatch:  # O(1)
        print("next:")  # O(1)
        try:  # the commits stand whatever happens here | O(1)
            import dispatch  # O(1) lazy: dispatch imports this module
            batch = a.batch  # O(1)
            if batch is None:  # the run claimed an experiment (`sl experiment`, #53): its batch, as dispatch.main reads it | O(f)
                import experiment  # O(1)
                batch = (experiment.for_plan(a.plan, Path(a.pool).parent) or {}).get("batch")  # O(f)
            dispatch.render(*dispatch.run(a.plan, a.pool, a.ledger, None, a.running, a.cap, batch=batch))  # see dispatch.run
        except (SystemExit, Exception) as e:  # O(1)
            print(f"warning: dispatch failed ({e}); run `dispatch` after fixing it", file=sys.stderr)  # O(1)
        try:  # review hints for the tasks this call committed, only while fleet is on (#455) | O(1)
            import fleet_state, fleet_io  # O(1) lazy
            if committed and fleet_state.is_on(sd):  # O(w)
                for line in fleet_io.hint_lines(sd, a.plan, nt.SCRIPTS / "sl", set(committed)):  # O(n) iterations
                    print(line)  # O(k)
        except Exception as e:  # O(1)
            print(f"warning: no review hints ({e})", file=sys.stderr)  # O(1)
    return worst  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
