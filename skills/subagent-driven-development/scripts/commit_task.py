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

from __future__ import annotations

import argparse
import ast
import json
import os
import py_compile
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import next_tasks as nt  # noqa: E402
import autocommit  # noqa: E402
import finding_check  # noqa: E402
import pyroots  # noqa: E402
import _pyrun  # noqa: E402
from pool import currents  # noqa: E402
import state  # noqa: E402

DEFAULT_LEDGER = ".superlite/progress.md"
DEFAULT_LOG = ".superlite/incidents.jsonl"
IGNORED_PARTS = (".superlite/", "__pycache__/")  # never staged, never blocking
SHARED_OWNS = ("tests/regression/",)  # generated probe regression tests: owned by the committer
COMMIT_LINE = re.compile(r"^\s*[-*+]?\s*commit\s+([A-Z]{1,3}\d+[A-Za-z]?)\s+[0-9a-f]{7,40}")
SURROGATE = re.compile("[\ud800-\udfff]")  # lone surrogates from argv cannot be written as UTF-8
RESOLVED_STATES = {"fixed", "resolved", "closed", "wontfix", "accepted"}
TASK_ID = re.compile(r"\b[A-Z]{1,3}\d+[A-Za-z]?\b")

IMPORT_TIMEOUT = 120  # seconds one import batch may run unless SUPERLITE_IMPORT_TIMEOUT says otherwise
GAP_TAIL = "; environment gap, not blocking)"  # end of an env note about a declared dependency
IMPORT_MARK = "@import-check "  # stdout line the driver prints before each import; the last one names a blocking file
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
""".replace("@IMPORT_MARK@", IMPORT_MARK)


def git(*args: str, check: bool = True, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    r = subprocess.run(["git", *args], capture_output=True, text=True,
                       encoding="utf-8", env=env)
    if check and r.returncode != 0:
        nt.die(f"git {' '.join(args[:2])} failed: {(r.stderr or r.stdout).strip()}", 1)
    return r


def index_entries(paths: list[str]) -> dict[str, list[str]]:  # process spawn; path -> its `<mode> <id> <stage>\t<path>` records (several when conflicted)
    out: dict[str, list[str]] = {}
    if not paths:  # no pathspec would list the whole index
        return out
    for rec in git("--literal-pathspecs", "ls-files", "-s", "-z", "--", *paths).stdout.split("\0"):
        if rec:
            out.setdefault(rec.split("\t", 1)[1], []).append(rec)
    return out


def empty_blob() -> str:  # process spawn; the object id of an empty blob (what an intent-to-add entry records)
    return subprocess.run(["git", "hash-object", "-t", "blob", "--stdin"], input="", capture_output=True, text=True).stdout.strip()


def restore_index(paths: list[str], before: dict[str, list[str]], after: dict[str, list[str]], ita: set[str]) -> str | None:  # 3 process spawns; puts each entry this call's add changed back to `before`, the worktree untouched; a path changed since the add by another writer stays (#1625). None on success, else git's first stderr line
    if not paths:
        return None
    now = index_entries(paths)
    recs = [r for v in before.values() for r in v]
    width = len(recs[0].split()[1]) if recs else len(next(iter(now.values()), ["0 " + "0" * 40])[0].split()[1])  # id length
    back = [f for f in sorted(set(now) | set(before)) if now.get(f, []) == after.get(f, [])]  # paths still as the add left them
    data = "".join(f"0 {'0' * width}\t{f}\0" + "".join(r + "\0" for r in ([] if f in ita else before.get(f, []))) for f in back)
    if data:
        r = subprocess.run(["git", "update-index", "-z", "--index-info"], input=data, capture_output=True, text=True, encoding="utf-8")
        if r.returncode != 0:
            return (r.stderr or r.stdout).strip().splitlines()[0] if (r.stderr or r.stdout).strip() else "git update-index failed"
    again = [f for f in back if f in ita]  # intent-to-add entries go back as intent-to-add
    if again:
        r = git("--literal-pathspecs", "add", "-N", "--", *again, check=False)
        if r.returncode != 0:
            return (r.stderr or r.stdout).strip().splitlines()[0] if (r.stderr or r.stdout).strip() else "git add -N failed"
    return None


def ignored(path: str) -> bool:
    p = "/" + path
    return any(f"/{part}" in p for part in IGNORED_PARTS) or path.endswith(".pyc")


def plan_folder(plan: str | Path) -> str:
    """The plan's directory relative to the repo root, `dir/` with forward slashes; "" at the root or outside the repo."""
    r = git("rev-parse", "--show-toplevel", check=False)
    if r.returncode != 0 or not r.stdout.strip():
        return ""
    try:
        rel = Path(str(plan).replace("\\", "/")).resolve().parent.relative_to(Path(r.stdout.strip()).resolve()).as_posix()
    except ValueError:  # plan outside the repo
        return ""
    return "" if rel == "." else rel + "/"


def changed_entries(skip_prefix: str = "") -> list[tuple[str, str]]:
    """Sorted (path, XY) pairs from porcelain status; XY is the two-letter status code."""
    r = git("status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")  # output + process spawn
    entries = {}
    for entry in r.stdout.split("\0"):
        if len(entry) > 3:
            path = entry[3:].replace("\\", "/")
            if not ignored(path) and not (skip_prefix and path.startswith(skip_prefix)):
                entries[path] = entry[:2]
    return sorted(entries.items())


def changed_files(skip_prefix: str = "") -> list[str]:
    return [p for p, _ in changed_entries(skip_prefix)]


def shared_test(path: str, code: str) -> bool:
    """True for a tracked, modified (not new, not deleted) file under a `tests/` folder."""
    p = "/" + path.replace("\\", "/")
    return "/tests/" in p and "M" in code and set(code) <= {"M", " "}


def syntax_errors(files: Iterable[str]) -> list[tuple[str, int, str]]:
    errors: list[tuple[str, int, str]] = []
    with tempfile.TemporaryDirectory() as tmp:  # temp dir
        for f in files:
            try:
                py_compile.compile(f, cfile=os.path.join(tmp, "x.pyc"), doraise=True)
            except py_compile.PyCompileError as e:
                exc = e.exc_value
                line = getattr(exc, "lineno", 0) or 0
                msg = getattr(exc, "msg", None) or str(e)
                errors.append((f, line, f"SyntaxError: {msg}"))
    return errors


def _req_name(req: object) -> str | None:
    m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", req) if isinstance(req, str) else None
    return re.sub(r"[-.]+", "_", m.group(1)).lower() if m else None


def _pyproject_deps(root: str | Path) -> tuple[set[str | None], set[str | None]]:
    if sys.version_info < (3, 11):  # no tomllib (3.10): nothing readable
        return set(), set()
    try:
        import tomllib
        data = tomllib.loads((Path(root) / "pyproject.toml").read_text(encoding="utf-8"))
    except (ImportError, OSError, ValueError):  # no tomllib (3.10), no file or broken file
        return set(), set()
    proj = data.get("project") if isinstance(data.get("project"), dict) else {}
    main = {_req_name(r) for r in proj.get("dependencies") or []}
    extra = []
    for v in (proj.get("optional-dependencies") or {}).values():
        extra += list(v)
    for v in (data.get("dependency-groups") or {}).values():
        extra += [r for r in v if isinstance(r, str)]
    uv = data.get("tool", {}).get("uv", {}) if isinstance(data.get("tool"), dict) else {}
    extra += list(uv.get("dev-dependencies") or []) if isinstance(uv, dict) else []
    poetry = data.get("tool", {}).get("poetry", {}) if isinstance(data.get("tool"), dict) else {}
    poetry = poetry if isinstance(poetry, dict) else {}
    if isinstance(poetry.get("dependencies"), dict):
        main |= {_req_name(k) for k in poetry["dependencies"] if k != "python"}
    for g in (poetry.get("group") or {}).values():
        if isinstance(g, dict) and isinstance(g.get("dependencies"), dict):
            extra += list(g["dependencies"])
    main -= {None}
    return main, {_req_name(r) for r in extra} - {None} - main


def optional_deps(root: str | Path) -> set[str | None]:
    """Normalised names of optional and dev dependencies declared in root/pyproject.toml."""
    return _pyproject_deps(root)[1]


def import_timeout() -> float:  # seconds one import batch may run: SUPERLITE_IMPORT_TIMEOUT when a positive number, else IMPORT_TIMEOUT
    try:
        secs = float(os.environ.get("SUPERLITE_IMPORT_TIMEOUT", ""))
    except ValueError:
        return IMPORT_TIMEOUT
    return secs if 0 < secs < float("inf") else IMPORT_TIMEOUT  # zero, negative, nan (compares false) and inf fall back to the default


def _is_main_guard(test: ast.expr) -> bool:  # `__name__ == "__main__"`, either side
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)):
        return False
    sides = [test.left, *test.comparators]
    return (any(isinstance(n, ast.Name) and n.id == "__name__" for n in sides)
            and any(isinstance(n, ast.Constant) and n.value == "__main__" for n in sides))


def runs_on_import(path: str | Path) -> bool:  # parse and walk; True when the module-level code runs the program (#1068)
    """True for a standalone script: module-level code (outside def and lambda bodies and the `if __name__ == "__main__":`
    body) reads sys.argv, parses arguments, exits or raises SystemExit."""
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    argv_name =any(isinstance(n, ast.ImportFrom) and n.module == "sys" and any(a.name == "argv" and not a.asname for a in n.names)
                    for n in ast.walk(tree))

    def hit(n: ast.AST) -> bool:
        if isinstance(n, ast.Attribute):
            if isinstance(n.value, ast.Name) and (n.value.id, n.attr) in {("sys", "argv"), ("sys", "exit"), ("os", "_exit")}:
                return True
            return False
        if isinstance(n, ast.Name):
            return argv_name and n.id == "argv" and isinstance(n.ctx, ast.Load)
        if isinstance(n, ast.Call):
            f = n.func
            return (isinstance(f, ast.Attribute) and f.attr in ("parse_args", "parse_known_args")) \
                or (isinstance(f, ast.Name) and f.id in ("exit", "quit"))
        if isinstance(n, ast.Raise):
            e = n.exc.func if isinstance(n.exc, ast.Call) else n.exc
            return isinstance(e, ast.Name) and e.id == "SystemExit"
        return False

    def walk(node: ast.AST) -> bool:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if hit(child):
                return True
            if isinstance(child, ast.If) and _is_main_guard(child.test):
                if any(walk_stmt(st) for st in child.orelse):
                    return True
                continue
            if walk(child):
                return True
        return False

    def walk_stmt(st: ast.AST) -> bool:  # a statement node itself, then its children
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            return False
        if isinstance(st, ast.If) and _is_main_guard(st.test):
            return any(walk_stmt(x) for x in st.orelse)
        return hit(st) or walk(st)

    try:
        return walk_stmt(tree)
    except (RecursionError, MemoryError):  # too deeply nested to walk: starts_work, which reads iteratively, decides
        return False


_WORK_NAMES = {"os.system", "os.popen", "os.fork", "os.forkpty", "os.startfile", "pty.spawn", "asyncio.run", "asyncio.create_subprocess_exec",
               "asyncio.create_subprocess_shell", "threading.Thread", "threading.Timer", "_thread.start_new_thread", "_thread.start_new"}
_WORK_LAST = {"ThreadPoolExecutor", "ProcessPoolExecutor", "Popen", "run_until_complete", "run_forever"}
_SETUP_NAMES = {"sys.setrecursionlimit", "sys.set_int_max_str_digits", "csv.field_size_limit", "atexit.register", "faulthandler.enable",
                "mimetypes.add_type", "mimetypes.init", "locale.setlocale", "random.seed", "codecs.register", "copyreg.pickle"}
_SETUP_PREFIX = ("sys.path.", "os.environ.", "logging.", "warnings.")
_CONTAINER_METHODS = {"append", "extend", "insert", "update", "add", "setdefault", "discard", "remove", "pop", "clear", "sort"}


def _aliases(tree: ast.Module) -> dict[str, str]:
    alias = {}  # name bound by an import -> dotted target
    for n in _import_time_nodes(tree, alias):  # the code that runs at import; it reads alias as filled so far (t.TYPE_CHECKING)
        if isinstance(n, ast.Import):
            for a in n.names:
                alias[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            for a in n.names:
                if a.name != "*":
                    alias[a.asname or a.name] = f"{n.module}.{a.name}"
    return alias


def _dotted(func: ast.expr, alias: dict[str, str]) -> str:  # dotted name of a Name or Attribute chain over a Name, else the last attribute
    parts = []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    if isinstance(func, ast.Name):
        return ".".join([alias.get(func.id, func.id), *reversed(parts)])
    return parts[0] if parts else ""


def _import_time_nodes(tree: ast.AST, alias: dict[str, str]) -> Iterator[ast.AST]:
    """The nodes of the module-level code that runs on import, pre-order in source order. An explicit stack: a generated
    module nests deeper than the recursion limit."""
    stack = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            # decorators and default values run at import, the body does not; a keyword-only argument may have none
            run = [e for e in [*getattr(node, "decorator_list", []), *node.args.defaults, *node.args.kw_defaults] if e is not None]
        elif isinstance(node, ast.If) and (_is_main_guard(node.test) or _dotted(node.test, alias) == "typing.TYPE_CHECKING"):
            run = node.orelse  # the body never runs at import
        else:
            yield node
            run = list(ast.iter_child_nodes(node))
        stack.extend(reversed(run))


def starts_work(path: str | Path) -> str | None:  # parse and walk; a reason when the module-level code starts work or makes a non-setup call, else None (#1457)
    """Why importing the file would run work (a process, thread, pool or event loop, or an unguarded top-level call that is no
    setup call), or None. Module-level code only: def bodies, lambda bodies, `if __name__ == "__main__":` and
    `if TYPE_CHECKING:` bodies are never read. A file too deeply nested to parse reads like a syntax error: None."""
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    alias = _aliases(tree)

    def resolve(func: ast.expr) -> str:
        return _dotted(func, alias)

    calls, stmts = [], []  # Call nodes, and Expr statement values, of the module-level code
    loggers = set()  # names assigned from logging.getLogger(...)
    contexts = set()  # names assigned from multiprocessing.get_context(...)
    named = {"logging.getLogger": loggers, "multiprocessing.get_context": contexts}
    for node in _import_time_nodes(tree, alias):
        if isinstance(node, ast.Call):
            calls.append(node)
        elif isinstance(node, ast.Expr):
            stmts.append(node.value)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Call) and (made := resolve(node.value.func)) in named:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            named[made].update(t.id for t in targets if isinstance(t, ast.Name))

    def sets_up_logging(func: ast.expr) -> bool:  # the callee chain, looking through Calls, starts at logging, warnings or a logger
        parts = []
        while isinstance(func, (ast.Attribute, ast.Call)):
            if isinstance(func, ast.Attribute):
                parts.append(func.attr)
                func = func.value
            else:
                func = func.func
        if not isinstance(func, ast.Name) or not parts:
            return False
        return func.id in loggers or ".".join([alias.get(func.id, func.id), *reversed(parts)]).startswith(("logging.", "warnings."))

    def call_root(func: ast.expr) -> str | None:  # the innermost callee of a chain that passes through Calls, else None
        root = None
        while isinstance(func, (ast.Attribute, ast.Call)):
            if isinstance(func, ast.Call):
                root = func = func.func
            else:
                func = func.value
        return None if root is None else resolve(root)

    for c in sorted(calls, key=lambda c: (c.lineno, c.col_offset)):  # rule 1: source order
        name = resolve(c.func)
        last = name.rsplit(".", 1)[-1]
        root = call_root(c.func)
        f = c.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in contexts:  # a context held in a name
            root = "multiprocessing.get_context"
        if root and root.startswith("multiprocessing.") and last in {"Process", "Pool", "ThreadPool", "Manager"}:
            return f"top-level code starts work: {root}().{last} at line {c.lineno}"
        if (name.startswith(("subprocess.", "concurrent.futures.", "os.exec", "os.spawn", "os.posix_spawn")) or name in _WORK_NAMES
                or (name.startswith("multiprocessing.") and last in {"Process", "Pool", "ThreadPool", "Manager"}) or last in _WORK_LAST):
            return f"top-level code starts work: {name} at line {c.lineno}"
    for value in sorted(stmts, key=lambda v: (v.lineno, v.col_offset)):  # rule 2: an unguarded call that is no setup call
        queue = [value]  # breadth first, the outermost call first, lambda bodies skipped
        call = None
        while queue and call is None:
            n = queue.pop(0)
            if isinstance(n, ast.Lambda):
                continue
            if isinstance(n, ast.Call):
                call = n
                break
            queue.extend(ast.iter_child_nodes(n))
        if call is None:
            continue
        name = resolve(call.func)
        f = call.func
        if (name in _SETUP_NAMES or name.startswith(_SETUP_PREFIX) or sets_up_logging(f)
                or (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id not in alias and f.attr in _CONTAINER_METHODS)):
            continue
        try:
            shown = ast.unparse(f)[:60]  # recursive
        except RecursionError:
            shown = name
        return f'top-level call {shown} at line {call.lineno} outside if __name__ == "__main__"'
    return None


def _module_imports(path: str | Path) -> list[tuple[int, list[str], list[str]]]:  # parse and walk; (level, module parts, imported names) per module-level import, in source order
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    found: list[tuple[int, list[str], list[str]]] = []
    for node in _import_time_nodes(tree, _aliases(tree)):  # the same code starts_work reads
        if isinstance(node, ast.Import):
            found.extend((0, a.name.split("."), []) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.append((node.level, node.module.split(".") if node.module else [], [a.name for a in node.names if a.name != "*"]))
    return found


def _import_files(root: Path, cur: str, statement: tuple[int, list[str], list[str]], shared: Sequence[PurePosixPath]) -> list[str]:  # lookups; the project files one import statement of `cur` runs
    level, parts, names = statement
    folder = PurePosixPath(cur).parent
    stems = [*(parts[:i] for i in range(1, len(parts) + 1)), *([*parts, n] for n in names)]  # each package, the module, each submodule
    if level:  # relative: the file's own folder, level - 1 folders up
        if level - 1 > len(folder.parts):  # above root
            return []
        for _ in range(level - 1):
            folder = folder.parent
        bases = [folder]
    else:
        package_base = folder
        while package_base.parts and (root / package_base / "__init__.py").is_file():
            package_base = package_base.parent
        # every base that has the name, in the import driver's search order: which one Python takes is not guessed
        bases = [b for b in dict.fromkeys([*shared, package_base, folder])  # none left: stdlib or site-packages
                 if (root / b / (parts[0] + ".py")).is_file() or (root / b / parts[0]).is_dir()]
    out = []
    for base in bases:
        for stem in stems:  # a plain folder adds nothing itself
            target = base.joinpath(*stem)
            for f in (target / "__init__.py", target.parent / (target.name + ".py")):  # a package wins over a module
                if (root / f).is_file():
                    out.append(f.as_posix())
                    break
    return out


def imports_work(rel: str | PurePosixPath, root: str | Path, roots: Sequence[str] = (), cache: dict[Any, Any] | None = None) -> str | None:  # each file parsed once per cache
    """`imports F (<starts_work reason>)` for the first project file F that importing rel would run and whose module-level code
    calls a work starter (a top-level call statement there does not count), or None. Breadth first in source order: rel's
    package `__init__.py` files, its module-level imports, then theirs; never rel."""
    root = Path(root)
    cache = {} if cache is None else cache  # path -> starts_work reason; ("imports", path) -> its import statements
    rel = PurePosixPath(rel).as_posix()
    listed = sorted((os.path.normpath(r).replace(os.sep, "/") for r in roots), key=len, reverse=True)
    src = ["src"] if (root / "src").is_dir() else []
    order = [*pyroots.config_roots(root, rel), ".", *src, *listed]  # IMPORT_DRIVER's sys.path order
    shared = [PurePosixPath(b) for b in order if b != ".." and not b.startswith(("../", "/"))]  # inside root only

    def imported(cur: str) -> list[str]:
        key = ("imports", cur)
        if key not in cache:
            cache[key] = _module_imports(root / cur)
        return [f for st in cache[key] for f in _import_files(Path(root), cur, st, shared)]

    packages = [(p / "__init__.py").as_posix() for p in reversed(PurePosixPath(rel).parents) if p.parts]  # outermost first
    queue = [*(f for f in packages if (root / f).is_file()), *imported(rel)]
    seen = {rel}
    for cur in queue:  # grows while read: breadth first
        if cur in seen:
            continue
        seen.add(cur)
        if cur not in cache:
            cache[cur] = starts_work(root / cur)
        if cache[cur] is not None and cache[cur].startswith("top-level code starts work: "):  # rule 1 only; a rule 2 call is walked through
            return f"imports {cur} ({cache[cur]})"
        queue.extend(imported(cur))
    return None


def import_errors(files: Sequence[str], roots: Sequence[str] | None = None, root: str | Path = ".", notes: list[tuple[str, str, int, str]] | None = None, stubs: Collection[str] | None = None) -> list[tuple[str, int, str]]:
    """Import every file once under the project's own environment (_pyrun.project_env: its interpreter, else uv run).
    Files no import can name are skipped, and so is a script whose top-level code runs the program (#1068); a missing
    optional dependency is a warning; a missing declared main dependency, or a uv environment that never started the
    check, is a non-blocking environment gap (#1068); the #1140 environment note goes to notes as ("venv", "", 0, note). All go to notes.
    A file whose module-level code starts work (starts_work, #1457) is never imported: a ("skip", F, 0, "compiled only: <reason>") note.
    Neither is a file whose import would run a work starter (its package `__init__.py` or a project file it imports at module
    level, at any depth, whose module-level code calls one; a top-level call statement there does not count; imports_work):
    the same note, naming that file.
    A `NotImplementedError: <id>` whose id is in stubs (another task's planned placeholder, #1174) is a ("stub", ...) note."""
    if not files:
        return []
    scripts = [f for f in files if runs_on_import(Path(root) / f)]
    work = {f: why for f in files if f not in scripts and (why := starts_work(Path(root) / f))}  # compiled only, never imported (#1457)
    if notes is not None:
        notes.extend(("skip", f, 0, f"compiled only: {why}") for f, why in work.items())
    files = [f for f in files if f not in work]
    cache = {}  # shared, so each project file is parsed once per call
    reached = {f: why for f in files if f not in scripts and (why := imports_work(f, root, roots or (), cache))}  # its import would run a work file
    if notes is not None:
        notes.extend(("skip", f, 0, f"compiled only: {why}") for f, why in reached.items())
    files = [f for f in files if f not in reached]
    if not files:  # no process starts for a batch of work files
        return []
    cmd, venv_note = _pyrun.project_env(root)
    if venv_note and notes is not None:  # the main checkout's environment, or the tree's own (#1140)
        notes.append(("venv", "", 0, venv_note))
    uv = len(cmd) > 1  # the uv run command
    shown = " ".join(cmd) if uv else os.path.abspath(cmd[0])
    secs = import_timeout()

    def gap(why: str) -> list[tuple[str, int, str]]:  # one env note per file, nothing blocks
        if notes is not None:
            notes.extend(("env", f, 0, f"import check not run under {shown}: {why} (environment gap, not blocking)") for f in files)
        return []
    per_file = {f: c for f in files if (c := pyroots.config_roots(root, f))}
    try:
        r = subprocess.run([*cmd, "-I", "-c", IMPORT_DRIVER, str(root), json.dumps(list(roots or [])), *files],
                           capture_output=True, text=True, encoding="utf-8", timeout=secs,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "SUPERLITE_IMPORT_SCRIPTS": json.dumps(scripts), "SUPERLITE_IMPORT_FILE_ROOTS": json.dumps(per_file)})
    except OSError as e:  # a venv interpreter that cannot start (not executable, wrong platform): a block, not a traceback
        return [(files[0], 0, f"import check crashed under {shown}: {e}"[:300])]
    except subprocess.TimeoutExpired as e:  # a top-level import that blocks: a check result naming the file, not a crash
        got = e.stdout or ""  # bytes or None after the kill
        got = got.decode("utf-8", errors="replace") if isinstance(got, bytes) else got
        marks = [ln[len(IMPORT_MARK):] for ln in got.splitlines() if ln.startswith(IMPORT_MARK)]
        if uv and not marks:  # uv still building the environment: no check ran
            return gap(f"the environment did not start in {secs:g} s")
        msg = (f"TimeoutExpired: import did not finish in {secs:g} s "
               '(top-level code that blocks: move it under if __name__ == "__main__":)')
        return [(marks[-1] if marks else files[0], 0, msg)]
    try:
        out = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        if uv and IMPORT_MARK not in r.stdout:  # uv failed before the check started
            return gap(r.stderr.strip()[-150:])
        return [(files[0], 0, f"import check crashed under {shown}: {r.stderr.strip()[-150:]}")]  # absolute, so the log names the exact file
    main, optional = _pyproject_deps(root) if any(not f.get("skip") for f in out) else (set(), set())
    errors: list[tuple[str, int, str]] = []
    for f in out:
        if f.get("skip"):
            if notes is not None:
                notes.append(("skip", f["file"], 0, f["skip"] if isinstance(f["skip"], str) else "no module name"))
            continue
        st = re.match(r"NotImplementedError: ([A-Z]{1,3}\d+[A-Za-z]?)(?![A-Za-z0-9])", f["error"])
        if st and st.group(1) in (stubs or ()):  # another task's planned stub, #1174
            if notes is not None:
                notes.append(("stub", f["file"], f["line"], f"{f['error']} (import reaches {st.group(1)}'s stub, not blocking)"))
            continue
        m = re.match(r"ModuleNotFoundError: No module named '([^'.]+)", f["error"])
        name = re.sub(r"[-.]+", "_", m.group(1)).lower() if m else None
        if name and name in optional and name not in main:
            if notes is not None:
                notes.append(("warn", f["file"], f["line"], f["error"]))
            continue
        if name and name in main and re.fullmatch(r"ModuleNotFoundError: No module named '[^'.]+'", f["error"]):  # a declared dependency missing from the environment
            if notes is not None:
                notes.append(("env", f["file"], f["line"], f"{f['error']} (declared dependency not installed under {shown}{GAP_TAIL}"))
            continue
        err = f["error"]
        if m:  # a package that sits in the repo outside the import roots: name the pythonpath fix (#712)
            d = pyroots.hint(root, m.group(1), list(roots or []), f["file"])
            if d:
                err = err + "; " + pyroots.advice(root, [d])
        errors.append((f["file"], f["line"], err))
    return errors


def is_fixture(path: str) -> bool:  # a script under a fixtures/ folder is data for a test, not a module
    return "fixtures" in PurePosixPath(path.replace("\\", "/")).parts[:-1]


def is_module(path: str) -> bool:
    name = Path(path).name
    return (path.endswith(".py") and not name.startswith("test_")
            and not name.endswith("_test.py") and name not in ("conftest.py", "__main__.py")
            and not is_fixture(path))


def append_ledger(ledger: str | Path, line: str) -> None:
    p = Path(ledger)
    p.parent.mkdir(parents=True, exist_ok=True)
    line = SURROGATE.sub("\ufffd", line)
    new = not p.exists() or p.stat().st_size == 0
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        if new:
            f.write("# Progress ledger\n\n")
        f.write(line + "\n")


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


def spawn_background(cmd: Sequence[str]) -> None:
    kw: dict[str, Any] = {}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | NEW_GROUP (not DETACHED: it makes NO_WINDOW ignored and console children pop windows)
    else:
        kw["start_new_session"] = True
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, **kw)


def probe_categories(plan: str | Path) -> str:
    """Union of the Review Focus categories in the plan, comma separated ("" if none).

    There is no plan or progress source for the app type, so --app-type is not passed."""
    try:
        import pt_review  # after first import
        cats: list[str] = []
        for _pkg, cs in pt_review.focus_packages(pt_review.parse_plan(plan)):
            cats += [c for c in cs if c not in cats]  # categories <= 6
        return ",".join(cats)
    except Exception:
        return ""


def launch_probes(sha: str, plan: str | Path | None = None) -> bool:
    probe = Path(os.environ.get("SUPERLITE_PROBE_RUN")
                 or nt.SCRIPTS.parent / "probes" / "probe_run.py")
    if not probe.exists():
        return False
    extra: list[str | Path] = []
    cats = probe_categories(plan) if plan else ""
    if cats:
        extra = ["--categories", cats]
    if plan and os.path.isfile(plan):  # the probe run reads dismissals from the plan's run folder
        extra += ["--plan", plan]
    spawn_background(nt.sl_command("probe_run", "--commit", sha, *extra))
    return True


def release_agents(pool_path: str | Path, tids: Collection[str]) -> None:
    """In pool.json, the agent whose `current` is a committed task: clear `current`, set
    `busy: false`, add the task to its `tasks`. No pool file: nothing to do."""
    p = Path(pool_path)
    if not tids or not p.exists():
        return
    try:
        pool = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"warning: pool not updated: {e}", file=sys.stderr)
        return
    done = set(tids)
    changed = False
    for ag in pool.get("agents", []):
        curs = currents(ag)
        hit = [t for t in curs if t in done]
        if not hit:
            continue
        for t in hit:
            if t not in ag.setdefault("tasks", []):
                ag["tasks"].append(t)
        left = [t for t in curs if t not in done]
        if left:
            ag["current"] = ",".join(left)
        else:
            ag.pop("current", None)
            ag["busy"] = False
        changed = True
    if changed:
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(pool, indent=1) + "\n", encoding="utf-8")
        tmp.replace(p)


def committed_tasks(ledger: str | Path) -> set[str]:
    p = Path(ledger)
    if not p.exists():
        return set()
    out: set[str] = set()
    for ln in p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n"):
        m = COMMIT_LINE.match(ln)
        if m:
            out.add(m.group(1))
    return out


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


def seams(plan: str | Path) -> list[tuple[str, str]]:  # plan parsed once per process (nt.taskgraph_full)
    """[(producer, consumer)] from the task graph; [] on failure."""
    try:
        data = nt.taskgraph_full(plan)
    except SystemExit:  # nt.die on a bad graph: commit anyway, no seams
        print("warning: no seams (taskgraph failed)", file=sys.stderr)
        return []
    pairs: list[tuple[str, str]] = []
    known = set(data.get("graph") or {})  # only real task ids: `S3`, `UTF8` in seam text are not tasks
    for s in data.get("seams") or []:
        ids = [i for i in TASK_ID.findall(s) if not known or i in known]
        if len(ids) == 2:
            pairs.append((ids[0], ids[1]))
    if not pairs:  # seams missing from the output: derive them from the graph edges
        for t, deps in (data.get("graph") or {}).items():
            pairs += [(d, t) for d in deps]
    return pairs


def awaiting(log: str | Path, task: str) -> bool:
    """True when an incident awaits `task`: its newest entry at the location names it and is not resolved (#1581)."""
    p = Path(log)
    if not p.is_file():
        return False
    newest: dict[tuple[str, int], dict[str, Any]] = {}
    for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict) and "file" in e and e.get("kind") != "verified":
            try:
                line = int(e.get("line") or 0)
            except (TypeError, ValueError):
                line = 0
            newest[(str(e["file"]).replace("\\", "/"), line)] = e  # a later entry overwrites
    return any(e.get("awaits") == task and str(e.get("resolution", "")).lower() not in RESOLVED_STATES for e in newest.values())


def launch_seam_checks(plan: str | Path, task: str, ledger: str | Path, log: str | Path) -> list[str]:
    """Background `pt_review contract --seam` for each seam of `task` now fully committed.

    Seams that do not involve `task` were launched when their own later side committed."""
    done = committed_tasks(ledger) | {task}
    launched = []
    for a_, b_ in seams(plan):
        if task in (a_, b_) and a_ in done and b_ in done:
            spawn_background(nt.sl_command("pt_review", "contract", "--plan", plan,
                                           "--seam", f"{a_},{b_}", "--log", log, "--ledger", ledger))
            launched.append(f"{a_},{b_}")
    if awaiting(log, task):  # an incident waited for this task: close it now that it is committed (#1581)
        spawn_background(nt.sl_command("pt_review", "contract", "--plan", plan, "--after", task, "--log", log, "--ledger", ledger))
        launched.append(f"after {task}")
    return launched


def log_incidents(log: str | Path, task: str, items: Iterable[tuple[str, int, str]]) -> None:
    """items: (file, line, msg) -> one batched incident write."""
    nt.add_incidents(log, [(f, line, f"{task}: {msg}", "exception", "commit_task", "open")
                           for f, line, msg in items])


def changed_vs_parent(files: Sequence[str]) -> list[str]:
    """Subset of files whose working-tree blob differs from the parent checkpoint (HEAD without one)."""
    st = None if autocommit.is_on() else autocommit.load_state()
    parent = st["entries"][-1]["sha"] if st and st.get("entries") else "HEAD"
    have = {}  # path -> blob sha in parent
    for ln in git("ls-tree", "-z", parent, "--", *files, check=False).stdout.split("\0"):
        if ln:
            meta, _, p = ln.partition("\t")
            have[p] = meta.split()[2]
    gone = [f for f in files if not os.path.lexists(f)]  # deleted: changed when the parent has it
    here = [f for f in files if f not in gone]
    live = git("hash-object", "--", *here).stdout.split() if here else []
    now = dict(zip(here, live))
    gone = set(gone)
    return [f for f in files if (f in have if f in gone else f not in now or have.get(f) != now[f])]  # unreadable hash = changed


def reverted_owned(owns: Sequence[str], live: Collection[str], plan: str | Path | None) -> list[str]:  # 2 git spawns; checkpoint mode only
    """Files this plan's checkpoints hold that this task owns and that git status no longer lists (deleted, or back to HEAD) and differ from the newest checkpoint."""
    if autocommit.is_on():
        return []
    st = autocommit.load_state()
    if not st or autocommit.plan_key(st.get("plan")) != autocommit.plan_key(plan):  # same plan only
        return []
    seen = {f for e in st.get("entries", []) for f in e.get("files", [])}
    gone = [f for f in sorted(seen) if f not in live and nt.owns_match(f, owns)]
    return changed_vs_parent(gone) if gone else []


def resolve_blocked(log: str | Path, tid: str, files: Collection[str]) -> None:  # read + one append
    """Files this commit takes in that an earlier run blocked get a resolved entry at the same location."""
    newest = {}  # file -> newest entry
    try:
        for ln in Path(log).read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            if e.get("file") in files and e.get("line") == 0 and e.get("kind") != "verified":
                newest[e["file"]] = e
    except OSError:
        return
    todo = [f for f, e in newest.items() if "blocked by commit_task" in str(e.get("context", ""))
            and str(e.get("resolution", "")).lower() in ("", "none", "open", "unresolved")]
    nt.add_incidents(log, [(f, 0, f"{tid}: {f} committed with {tid}; earlier block resolved",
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


def docs_joins(f: str, owns: Iterable[str]) -> bool:
    """True when `f` (a docs.md) sits in the folder of an owned path, or is the root docs.md and the task owns anything."""
    d = os.path.dirname(f)
    return any(not d or o.replace("\\", "/").startswith(d + "/") for o in owns)


def note_once(a: argparse.Namespace, line: str, quiet: bool = False) -> bool:
    """Print `line` on stderr unless this call printed it already (kept in a.noted); True when printed (quiet: only record it)."""
    if not hasattr(a, "noted"):
        a.noted = set()
    if line in a.noted:
        return False
    a.noted.add(line)
    if not quiet:
        print(line, file=sys.stderr)
    return True


def committed_owners(path: str, info: Mapping[str, Mapping[str, Any]], call: Collection[str], done: Collection[str], running: Collection[str]) -> list[str]:
    """Plan tasks outside `call` that own `path`, in plan order: [] when one of them is in `running`, else those in `done`."""
    owners = [t for t, i in info.items() if t not in call and nt.owns_match(path, i["owns"])]
    if any(t in running for t in owners):
        return []
    return [t for t in owners if t in done]


def running_shared(files: Iterable[str], info: Mapping[str, Mapping[str, Any]], running: Collection[str]) -> dict[str, list[str]]:
    """{file: [task ids]} for each file a running task (one in `info`) owns, ids in plan order; other files are absent."""
    out = {}
    for f in files:
        ids = [t for t, i in info.items() if t in running and nt.owns_match(f, i["owns"])]
        if ids:
            out[f] = ids
    return out


def others_running(pool_path: str | Path, tids: Collection[str]) -> list[str]:
    """Tasks that busy pool agents are working on, other than `tids`; [] when the pool is missing or unreadable."""
    try:
        pool = json.loads(Path(pool_path).read_text(encoding="utf-8"))
        agents = pool.get("agents", [])
        return sorted({t for ag in agents if ag.get("busy") for t in currents(ag)
                       if t not in tids})
    except (OSError, ValueError, AttributeError, TypeError):
        return []


def baseline_dirty(plan: str | Path) -> set[str] | None:  # paths dirty before the run from stable.json; None when unknown (missing, broken, no key)
    try:
        data = json.loads((state.plan_dir(plan).parent / ".superlite" / "stable.json").read_text(encoding="utf-8"))
        got = data.get("baseline_dirty") if isinstance(data, dict) else None
        return {x for x in got if isinstance(x, str)} if isinstance(got, list) else None
    except Exception:  # missing, unreadable, not JSON, no plan folder
        return None


def wave0_stubs(plan: str) -> tuple[str, list[str]] | None:
    """(T0 id, stub files) from wave0.json, or None when missing, unreadable, without `id` or without stubs."""
    try:
        import wave0  # lazy
        d = json.loads((wave0.sl_dir(plan) / "briefs" / "wave0.json").read_text(encoding="utf-8"))
        stubs: list[str] = [x for x in d.get("stubs") or [] if isinstance(x, str)]
        return (str(d["id"]), stubs) if d.get("id") and stubs else None
    except Exception:  # missing, unreadable, not JSON
        return None


PROBE_FILE = re.compile(r"(^|/)tests/regression/(test_probe_[^/]+\.py|_probe_adapter\.py)$")


BRIEF_ROLES = ("fixer", "package-reviewer", "writer")  # the editing roles whose briefs hold files (not implementer, lead, research, final-reviewer)


def busy_briefs(sd: str | Path, me: str | None, roles: Collection[str] | None = None) -> dict[str, tuple[str, str]]:  # file reads; {worker id: (task label, brief text)} of busy fixer/package-reviewer/writer workers (only `roles` of them when given)
    import fleet_state  # lazy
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


def review_scope(text: str) -> list[str] | None:  # the entries of the `Files in scope:` line, None without that line
    m = re.search(r"^\s*Files in scope:(.*)$", text, re.M)
    if not m:
        return None
    return [e for e in (x.strip(" `\t") for x in m.group(1).split(",")) if e]


def in_review_scope(path: str, text: str) -> bool:
    entries = review_scope(text)
    if entries is None:  # a hand-written brief: any mention counts
        return brief_names(text, path)
    return nt.owns_match(path, entries)


EDITOR_ROLES = ("", "implementer", "fixer", "package-reviewer", "writer")  # busy workers that edit files


def names_task(label: str, tid: str) -> bool:  # True when a worker's task label names tid as a whole word
    return bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(tid) + r"(?![A-Za-z0-9])", label))


def busy_editors(sd: str | Path, me: str | None, tid: str) -> dict[str, str]:  # {worker id: task label} of busy editing workers other than the caller whose label does not name tid
    import fleet_state  # lazy
    out: dict[str, str] = {}
    try:  # an unreadable fleet.json holds nothing
        for wid, w in (fleet_state.load(sd).get("workers") or {}).items():
            label = str(w.get("task") or "")
            if w.get("state") != "busy" or wid == me or (w.get("role") or "") not in EDITOR_ROLES or not label:
                continue
            if names_task(label, tid):
                continue
            out[wid] = label
    except (OSError, AttributeError, TypeError):
        return {}
    return out


def task_running(sd: Path, pool_path: str, tid: str) -> bool:
    """True when a busy pool agent's `current` lists `tid`, or a busy editing fleet worker's task label names it; unreadable files count as not running."""
    if tid in others_running(pool_path, []):
        return True
    import fleet_state  # lazy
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


def fresh_report(sd: Path, tid: str, since: float | None, roles: tuple[str, ...] | None = None) -> dict[str, Any] | None:  # tid's newest fleet report (of `roles` when given) newer than `since` (epoch seconds; None = always)
    best = None  # (mtime, report)
    for p in (Path(sd) / "fleet" / "reports").glob("*.json") if sd else []:
        try:
            rep = json.loads(p.read_text(encoding="utf-8"))
            when = p.stat().st_mtime
        except (OSError, ValueError):
            continue
        if not isinstance(rep, dict) or tid not in [x.strip() for x in str(rep.get("label") or "").split(",")]:
            continue
        if roles and rep.get("role") and rep["role"] not in roles:  # a report without a role counts
            continue
        if best is None or when > best[0]:
            best = (when, rep)
    if best is None or (since is not None and best[0] <= since):
        return None
    return best[1]


def fresh_report_files(sd: Path, tid: str, since: float | None, roles: tuple[str, ...] | None = None) -> list[str]:  # the `files` of fresh_report, [] when none
    files = (fresh_report(sd, tid, since, roles) or {}).get("files")
    return [_rel(x) for x in files if isinstance(x, str)] if isinstance(files, list) else []


def shrunk(sha: str, files: list[str]) -> list[tuple[str, int, int]]:
    """(file, old lines, new lines) of each file still present at `sha` that kept at most 30% of 100 or more lines (#1379)."""
    if not files:
        return []
    diff = git("diff", "--numstat", "-z", "--no-renames", f"{sha}^", sha, "--", *files, check=False)
    out = []
    for row in diff.stdout.split("\0"):
        parts = row.split("\t", 2)
        if len(parts) < 3 or parts[0] == "-":  # binary or empty
            continue
        added, removed, f = int(parts[0]), int(parts[1]), parts[2]
        if removed < 70:  # 100 lines losing 70% removes at least 70: no further spawn
            continue
        if not git("ls-tree", sha, "--", f, check=False).stdout:  # deleted
            continue
        before = subprocess.run(["git", "show", f"{sha}^:{f}"], capture_output=True).stdout
        old = before.count(b"\n") + (1 if before and not before.endswith(b"\n") else 0)
        new = old - removed + added
        if old >= 100 and new * 10 <= old * 3:
            out.append((f, old, new))
    return out


def last_checkpoint(ledger: str | Path, tid: str) -> str | None:  # the sha of the newest `commit tid sha` ledger line, None when there is none or no ledger
    p = Path(ledger)
    if not p.exists():
        return None
    found: str | None = None
    for ln in p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n"):
        m = COMMIT_LINE.match(ln)
        if m and m.group(1) == tid:
            m2 = re.search(r"commit\s+\S+\s+([0-9a-f]{7,40})", ln)
            if m2:  # COMMIT_LINE matched this line, so the search does too; keep the old value otherwise
                found = str(m2.group(1))
    return found


def pool_readable(path: str | Path) -> bool:  # True when the pool file parses as a JSON object
    try:
        return isinstance(json.loads(Path(path).read_text(encoding="utf-8")), dict)
    except (OSError, ValueError):
        return False


def brief_names(text: str, f: str) -> bool:
    return re.search(r"(?<![\w./-])" + re.escape(f) + r"(?![\w/-])", text) is not None


def red_note(sd: str | Path, tid: str, owns: Sequence[str]) -> str | None:  # the stderr line for a task whose fleet report shows no red run, else None (#606)
    if not (Path(sd) / "fleet" / "reports").is_dir():
        return None
    try:  # the note runs after the commit: a failed lookup must not crash the call
        import fleet_io  # lazy: only a fleet run has reports
        gap = fleet_io.red_gap(sd, tid, owns)
    except Exception:
        return None
    return f"{tid}: no red run ({gap}); its review must prove each new test can fail" if gap else None


def commit_snapshot(index: str, mine: Sequence[str], commit: Sequence[str]) -> tuple[list[str], subprocess.CompletedProcess[str] | None]:
    """Commit a whole index (all git takes during a merge or cherry-pick) from a private copy, checked on that same copy, so
    a file staged meanwhile stays out (#1505): (the copy's staged files outside `mine`, git's result or None when refused)."""
    with tempfile.TemporaryDirectory() as d:
        env = {**os.environ, "GIT_INDEX_FILE": shutil.copy2(index, d)}
        out = git("diff", "--cached", "--name-only", "--no-renames", "-z", env=env).stdout
        foreign = sorted({f for f in out.split("\0") if f} - {f.rstrip("/") for f in mine})
        return foreign, None if foreign else git(*commit, check=False, env=env)


FIX_ID = re.compile(r"F-(?:[A-Z]{1,3}\d+[A-Za-z]?|C)-\d+")  # the middle part is a task id or C, as findings route emits it


def fix_ids(values: Iterable[str]) -> list[str]:  # the ids of --fix values (repeated or comma-joined), first-seen order; a bad id exits 2 naming the form
    ids: list[str] = []
    for v in values:
        for x in (p.strip() for p in v.split(",")):
            if not FIX_ID.fullmatch(x):
                nt.die(f"--fix takes finding ids like F-T3-1 (or F-C-1), not {x!r}")
            if x not in ids:
                ids.append(x)
    return ids


def fix_mark(sd: Path, ids: list[str]) -> autocommit.FixMark:  # the problem of the newest ledger row of the first id, "" without one
    rows = [r for r in finding_check.load(sd) if r.get("id") == ids[0]]
    return autocommit.FixMark(tuple(ids), str(rows[-1].get("problem") or "") if rows else "")


def commit_one(a: argparse.Namespace, tid: str, info: dict[str, dict[str, Any]], own_files: Collection[str]) -> tuple[int, str | None]:
    """Commit one task; (exit code, sha or None). Files other tasks own are left alone. A task not committed leaves its
    reason in a.failed[tid] for the `Tn FAILED: <reason>` line."""
    def fail(code: int, why: str) -> tuple[int, None]:
        a.failed[tid] = why
        return code, None
    if tid not in info:
        print(f"error: unknown task {tid}", file=sys.stderr)
        return fail(2, "unknown task")
    task = info[tid]
    owns = task["owns"]
    if not owns:
        print(f"error: {tid} has no Owns line", file=sys.stderr)
        return fail(2, "no Owns line")
    owns = owns + [o for o in SHARED_OWNS if o not in owns]
    other = [o for t, i in info.items() if t != tid for o in i["owns"]
             if o not in SHARED_OWNS]

    call = getattr(a, "task", [tid])
    claimed = {}  # file -> claimer outside this call, no line printed yet
    busy_held = {}
    mine, out_of_scope, theirs = [], [], []  # theirs: files another task owns, no ruling
    w0, done = getattr(a, "w0", None), committed_tasks(a.ledger)  # stub record of T0, tasks already committed
    skip = plan_folder(a.plan)
    cand = []  # modified tracked tests no task owns: left out of the checkpoint (#1505)
    entries = changed_entries()
    live = {f for f, _ in entries}
    also = [_rel(f).rstrip("/") for f in (getattr(a, "also", None) or [])]
    hit = lambda f, e: f == e or f.startswith(e + "/")  # file, or file under a directory entry
    ruled = {e.replace("\\", "/").rstrip("/"): t for e, t in {**also_owned(a.ledger), **getattr(a, "claims", {})}.items()}  # ledger rulings and claims
    named = {}  # entry -> name as given (directory entries keep the user's text)
    for raw in (getattr(a, "also", None) or []):
        named[_rel(raw).rstrip("/")] = raw if raw.replace("\\", "/").endswith("/") else _rel(raw)
    for e in also:
        if not any(hit(f, e) for f in live):
            print(f"also {e}: unchanged, ignored", file=sys.stderr)
    also = [e for e in also if any(hit(f, e) for f in live)]  # entries committed with this task whoever owns them
    for f, code in entries:
        if any(hit(f, e) for e in also):
            mine.append(f)
            continue
        if skip and f.startswith(skip) and not nt.owns_match(f, owns):  # plan folder: only owned paths count
            continue
        if f.startswith("docs/") and f.endswith(".md") and not nt.owns_match(f, owns):  # docs: only owned ones count
            continue
        if f in own_files and not nt.owns_match(f, owns):
            continue
        if w0 and tid == w0[0] and tid not in done and nt.owns_match(f, w0[1]) and not any(  # a stub whose owner is not committed yet: T0 commits it
                t2 in done and nt.owns_match(f, i2["owns"]) for t2, i2 in info.items() if t2 != tid):
            mine.append(f)
            continue
        if tid == "T0" and nt.owns_match(f, other):  # Wave 0 globs never take another task's file
            continue
        if nt.owns_match(f, owns):
            mine.append(f)
        elif nt.owns_match(f, other):
            t2 = next((t3 for e, t3 in ruled.items() if t3 != tid and hit(f, e)), None)  # the claimer: first ruling or claim naming the file
            if t2 is None:  # no ruling or claim
                theirs.append(f)
            elif t2 not in call:  # a claimer in this call commits the file itself
                claimed[f] = t2
            continue  # another task's file, built in parallel in this tree: leave it alone
        elif os.path.basename(f) == "docs.md" and docs_joins(f, task["owns"]):  # a folder's docs.md joins the task owning a path in it
            mine.append(f)
        elif shared_test(f, code):  # a test outside every Owns stays out unless --also or --claim names it
            cand.append(f)
        else:
            out_of_scope.append(f)

    if out_of_scope and not autocommit.is_on():  # a file already in the parent checkpoint (an earlier --also) is no new change
        keep = set(changed_vs_parent(out_of_scope))
        out_of_scope = [f for f in out_of_scope if f in keep]
    back = reverted_owned(owns, live, a.plan)  # an owned file only the checkpoints hold, deleted or restored to HEAD since
    for f in back:
        if os.path.lexists(f):  # a deleted one prints nothing
            print(f"restored {f} (back to its HEAD content)", file=sys.stderr)
    mine += back
    for f in (changed_vs_parent(cand) if cand else []):  # a test already in the parent checkpoint is no new change
        if note_once(a, f"unowned-test {f}", quiet=True):  # one note per file and call, whichever task of the call meets it first
            print(f"left uncommitted (a test outside {tid}'s Owns; if {tid} changed it: commit_task {tid} --also {shlex.quote(f)} --ruling TEXT): {f}", file=sys.stderr)

    pool_path = getattr(a, "pool", None) or state.pool_path()
    running = others_running(pool_path, call) if theirs or mine or claimed else []  # tasks running outside this call
    owned = {f: committed_owners(f, info, call, done, running) for f in theirs}
    owned = {f: o for f, o in owned.items() if o}
    if owned:  # a file changed after its committed owner's checkpoint: say so (#397)
        if not hasattr(a, "owned_notes"):  # printed by main after the last task of the call (#667)
            a.owned_notes = {}
        a.owned_notes.update(owned)
    for f in (changed_vs_parent(list(claimed)) if claimed else []):  # a claimed file equal to the newest checkpoint prints nothing (#419)
        t2 = claimed[f]
        if t2 in done and t2 not in running:
            note_once(a, f"left uncommitted (claimed by {t2}, changed after its checkpoint; run commit_task {t2}): {f}")
        else:
            note_once(a, f"left uncommitted (claimed by {t2}; commit_task {t2} commits it once {t2} is done): {f}")
    running_tid = others_running(pool_path, [tid]) if out_of_scope else []  # a batch agent's in-call sibling counts here
    if out_of_scope and running_tid:  # a running task's stray file is not this task's block
        for f in out_of_scope:
            note_once(a, f"left uncommitted (another task is running: {', '.join(running_tid)}): {f}")
        out_of_scope = []
    base: set[str] | None = None
    if out_of_scope:
        base = baseline_dirty(a.plan)
        unrelated = [f for f in out_of_scope if base is not None and f not in base]  # the run recorded its start and this file is not in it: not this task's (#179)
        out_of_scope = [f for f in out_of_scope if f not in unrelated]  # a file dirty before the run, or with no baseline known, blocks as before
        for f in unrelated:
            if f not in a.left:  # once per call, not per task
                a.left.add(f)
                print(f"left uncommitted (outside every Owns): {f}", file=sys.stderr)  # stdout stays the bare SHA
        if unrelated:
            nt.add_incidents(a.log, [(f, 0, f"{tid}: {f} left uncommitted (outside every Owns)", "workaround", "commit_task", "accepted")
                                     for f in unrelated])
    if out_of_scope:
        why = {f: (" (dirty before the run)" if base and f in base else "") for f in out_of_scope}
        for f in out_of_scope:
            print(f"out-of-scope {f}{why[f]}")
            a.blocked.add(f)
        log_incidents(a.log, tid, [(f, 0, f"change outside Owns{why[f]} blocked by commit_task; "
                                    "nothing committed") for f in out_of_scope])
        return fail(1, "out-of-scope " + ", ".join(out_of_scope[:5]) + (" ..." if len(out_of_scope) > 5 else ""))
    owners_of: dict[str, list[str]] = {}
    since: float | None = None
    sd_: Any = getattr(a, "sd", None)
    cands = []  # changed files another task owns, no owner in this call: maybe this task's edit (#907)
    if theirs:
        owners_of = {f: [t for t, i in info.items() if t != tid and nt.owns_match(f, i["owns"])] for f in theirs}
        cands = [f for f in theirs if not any(t in call for t in owners_of[f])]
        cands = changed_vs_parent(cands) if cands else []
    if cands:
        ck = last_checkpoint(a.ledger, tid)
        if ck:
            cp = git("show", "-s", "--format=%ct", ck, check=False)
            since = float(cp.stdout.strip()) if cp.returncode == 0 and cp.stdout.strip().isdigit() else None
        reported = set(fresh_report_files(sd_, tid, since))
        edits = [f for f in cands if f in reported]
        rest = [f for f in cands if f not in reported]
        if rest and call == [tid]:  # no report names it: only Tn can have written it
            me = os.environ.get("SUPERLITE_FLEET_WORKER")
            base = baseline_dirty(a.plan)
            if pool_readable(pool_path) and not others_running(pool_path, call) and base is not None \
                    and not (sd_ and busy_editors(sd_, me, tid)):
                edits += [f for f in rest if f not in base
                          and not any(t in done or t in running for t in owners_of[f])]
        edits = sorted(edits)
    else:
        edits = []
    if edits:  # nothing staged: the hunk would ride in with its owner later (#907)
        if getattr(a, "owned_notes", None):  # the failure says it already
            for f in edits:
                a.owned_notes.pop(f, None)
        reason = "; ".join(f"edits {f} owned by {', '.join(owners_of[f])}" for f in edits)
        plan_arg = getattr(a, "plan_arg", a.plan)
        unlisted = []  # edits tid's own report does not list: left to their owners (#1379)
        if sd_ and fresh_report(sd_, tid, since) is not None:  # no report at all (fleet off): every edit keeps the --also cue
            own = set(fresh_report_files(sd_, tid, since, roles=("implementer", "fixer")))
            unlisted = [f for f in edits if f not in own and any(t in done or t in running for t in owners_of[f])]  # an owner that never ran has nothing to commit
        listed = [f for f in edits if f not in unlisted]
        groups = {}  # owners -> unlisted files
        for f in unlisted:
            groups.setdefault(tuple(owners_of[f]), []).append(f)
        order = list(info)
        for owners, fs in sorted(groups.items(), key=lambda g: [order.index(t) for t in g[0]]):  # owners in plan order
            what = f"{', '.join(fs)} {'is' if len(fs) == 1 else 'are'} not in {tid}'s report; leave {'it to its' if len(fs) == 1 else 'them to their'} owner"
            busy = [t for t in owners if t in running]
            if busy:
                note_once(a, f"next: {what}: once {', '.join(busy)} {'is' if len(busy) == 1 else 'are'} done: commit_task {' '.join(owners)} {tid} --plan {plan_arg}")
            else:
                note_once(a, f"next: {what}: commit_task {' '.join(owners)} --plan {plan_arg}, then commit_task {tid} --plan {plan_arg}")
        run_owners = [t for t in info if any(t in running and t in owners_of[f] for f in listed)]  # plan order
        every_run = all(any(t in running for t in owners_of[f]) for f in listed)
        also_call = f"commit_task {tid} --also {' '.join(map(shlex.quote, listed))} --ruling TEXT --plan {plan_arg}"
        if not listed:
            pass
        elif every_run:
            who = f"{run_owners[0]} is" if len(run_owners) == 1 else f"{', '.join(run_owners)} are"
            note_once(a, f"next: once {who} done: commit_task {' '.join(run_owners)} {tid} --plan {plan_arg}, or {also_call}")
        else:
            note_once(a, f"next: {also_call}")
        return fail(1, reason)
    sib: list[str] = []
    files = ""
    held = {}  # file -> running siblings that also own it (#399)
    if running and mine and not (w0 and tid == w0[0]):  # Wave 0 stubs commit while their owner runs; a running sibling's edits in a shared file stay out of this checkpoint
        cand_hold = [f for f in mine if not any(hit(f, e) for e in also)  # --also entries and files this task is ruled to commit are never held
                     and not any(t3 == tid and hit(f, e) for e, t3 in ruled.items())]
        shared_run = running_shared(cand_hold, info, running)
        if shared_run:
            diff = set(changed_vs_parent(list(shared_run)))
            held = {f: ids for f, ids in shared_run.items() if f in diff}
    if held:
        mine = [f for f in mine if f not in held]
        sib = [t for t in info if any(t in ids for ids in held.values())]  # plan order
        files = ", ".join(sorted(held))
        note_once(a, f"left uncommitted (shared with running {', '.join(sib)}; commit_task {tid} again once it is done): {files}")
    sd_r = getattr(a, "sd", None)
    revs = busy_briefs(sd_r, os.environ.get("SUPERLITE_FLEET_WORKER"), roles=("package-reviewer",)) if mine and sd_r else {}
    if revs:  # a busy package-reviewer's scope: its files may be mid-mutation (#1097)
        rev_who = {f: [(wid, lab) for wid, (lab, text) in sorted(revs.items()) if in_review_scope(f, text)] for f in mine}
        rev_files = set(changed_vs_parent([f for f, w in rev_who.items() if w]) if any(rev_who.values()) else [])
        mine = [f for f in mine if f not in rev_files]
        for f in sorted(rev_files):
            who = rev_who[f]
            names = ", ".join(f"{wid} ({lab})" for wid, lab in who)
            if len(who) == 1:
                note_once(a, f"left uncommitted (in the review scope of busy {names}; commit_task {tid} again once it is done): {f}")
            else:
                note_once(a, f"left uncommitted (in the review scope of busy {names}; commit_task {tid} again once they are done): {f}")
            busy_held[f] = who
    if not mine or ((held or busy_held) and not changed_vs_parent(mine)):  # nothing, or only held files differ from the newest checkpoint (#667)
        print(f"nothing to commit for {tid}", file=sys.stderr)
        if held:
            return fail(1, f"nothing to commit; held for running {', '.join(sib)}: {files}")
        if busy_held:
            ids = sorted({wid for who in busy_held.values() for wid, _ in who})
            return fail(1, f"nothing to commit; held for busy {', '.join(ids)}: {', '.join(sorted(busy_held))}")
        return fail(1, "nothing to commit")

    present = [f for f in mine if os.path.exists(f)]
    py = [f for f in present if f.endswith(".py")]
    problems = syntax_errors(py)
    if not problems:
        gate = []  # skip and warn notes from the import check
        for f in py:
            if is_fixture(f):
                print(f"import check skipped (fixture): {f}", file=sys.stderr)
            elif Path(f).name == "__main__.py":
                print(f"import check skipped (__main__ runs the program): {f}", file=sys.stderr)
        problems = import_errors([f for f in py if is_module(f)], a.roots, notes=gate,
                                stubs={t for t in info if t != tid and t not in done})
        for kind, f, line, msg in gate:
            if kind == "skip":
                print(f"import check skipped ({msg}): {f}", file=sys.stderr)
            elif kind == "env":
                print(f"import warning {f}:{line} {msg}", file=sys.stderr)
            elif kind == "venv":
                print(f"import check: {msg}", file=sys.stderr)
            elif kind == "stub":
                print(f"import warning {f}:{line} {msg}", file=sys.stderr)
            else:
                print(f"import warning {f}:{line} {msg} (optional dependency not installed; not blocking)", file=sys.stderr)
    if problems:
        shown = [f"{'syntax' if msg.startswith('SyntaxError') else 'import'} {f}:{line} {msg}" for f, line, msg in problems]
        for ln in shown:
            print(ln)
        log_incidents(a.log, tid, [(f, line, f"{msg}; nothing committed")
                                   for f, line, msg in problems])
        return fail(1, "; ".join(shown[:3]) + (" ..." if len(shown) > 3 else ""))

    reused = False
    if autocommit.is_on():  # opt-in: a real commit on the user's branch
        indexed = set(git("--literal-pathspecs", "ls-files", "-z", "--", *mine).stdout.split("\0"))
        add = [f for f in mine if os.path.lexists(f) or f in indexed]  # a staged deletion (git rm) has nothing left to add
        before = index_entries(add) if add else {}  # the index entries a failure puts back (#1625)
        after: dict[str, list[str]] = {}
        ita: set[str] = set()  # paths staged as intent-to-add before the call
        empty = empty_blob() if before else ""  # one id for every record
        if any(r.split()[1] == empty for v in before.values() for r in v):
            ita = {rec[3:] for rec in git("--literal-pathspecs", "status", "--porcelain", "-z", "--untracked-files=no", "--", *add).stdout.split("\0") if rec.startswith(" A ")}

        def put_back() -> None:
            text = restore_index(add, before, after, ita)
            if text:
                print(f"{tid}: the index was not put back ({text}); staged by this call: {', '.join(add)}", file=sys.stderr)

        def undo(why: str) -> tuple[int, None]:  # put the index back, then fail
            put_back()
            return fail(1, why)
        try:  # an nt.die between the add and the commit still puts the index back
            if add:
                git("--literal-pathspecs", "add", "-A", "--", *add)
                after = index_entries(add)
            fix = fix_mark(a.sd, a.fix) if getattr(a, "fix", None) else None
            title = autocommit.fix_subject(tid, fix, a.plan) if fix else autocommit.subject(tid, task["title"], a.plan)
            trailers = autocommit.stored_trailers()  # the run's stored attribution lines (#1218)
            commit = ["--literal-pathspecs", "commit", "-m", title, *(["-m", "\n".join(trailers)] if trailers else [])]
            index, *heads = git("rev-parse", "--git-path", "index", "--git-path", "MERGE_HEAD", "--git-path", "CHERRY_PICK_HEAD").stdout.splitlines()
            if any(os.path.exists(h) for h in heads):  # git takes no partial commit now
                foreign, r = commit_snapshot(index, mine, commit)
                if r is None:
                    return undo("a merge or cherry-pick is in progress and the index holds files outside this commit: "
                                + ", ".join(foreign[:5]) + (" ..." if len(foreign) > 5 else ""))
            else:  # always name the paths: a file staged at any moment stays out (#1505)
                staged = set(git("diff", "--cached", "--name-only", "--no-renames", "-z").stdout.split("\0"))
                own = [f.rstrip("/") for f in mine if f.rstrip("/") in staged]
                if not own:  # no path here would commit the whole index
                    return undo("nothing to commit")
                r = git(*commit, "--", *own, check=False)
            if r.returncode != 0:
                err = (r.stderr or r.stdout).strip()
                print(err, file=sys.stderr)
                return undo("git commit failed: " + (err.splitlines() or ["no output"])[0][:120])
            sha = git("rev-parse", "HEAD").stdout.strip()
        except SystemExit:
            put_back()
            raise
    else:  # default: shadow checkpoint under refs/superlite, HEAD/branch/index/tree untouched
        sha, reused = autocommit.record(tid, task["title"], mine, a.plan, fix=fix_mark(a.sd, a.fix) if getattr(a, "fix", None) else None)
        if reused:  # nothing changed since the task's own checkpoint: no new commit
            if not hasattr(a, "unchanged"):
                a.unchanged = set()
            a.unchanged.add(tid)
    if tid not in done or not reused:  # a reused checkpoint is in the ledger already
        append_ledger(a.ledger, f"- commit {tid} {sha[:10]} {task['title']}")
    for f in also:
        append_ledger(a.ledger, f"- Ruling: {tid} also commits {ledger_name(named.get(f, f))} - {a.ruling}")
    resolve_blocked(a.log, tid, set(mine))
    if not reused:
        warned = []
        for f, old, new in shrunk(sha, mine):
            text = f"{tid}: {f} lost {old - new} of {old} lines ({round((old - new) * 100 / old)}%); check that a write did not truncate it (#1379)"
            print(text, file=sys.stderr)
            warned.append((f, 0, text, "unsure", "commit_task", "open"))
        nt.add_incidents(a.log, warned)
        pf = sorted(f for f in mine if PROBE_FILE.search(f) and os.path.exists(f))
        if pf:
            a.probe_files[tid] = pf
        launch_probes(sha, a.plan)
        launch_seam_checks(a.plan, tid, a.ledger, a.log)
    return 0, sha


def main(argv: list[str] | None = None) -> int:  # git spawns per task; one process for all tasks
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("task", nargs="*", help="one or more task ids, committed in order")
    ap.add_argument("--plan", help=f"default: {nt.DEFAULT_PLAN}")
    ap.add_argument("--ledger", help="default: progress.md of the run folder")
    ap.add_argument("--log", help="default: incidents.jsonl of the run folder")
    ap.add_argument("--allow-other-tasks", action="store_true",
                    help="no-op alias (kept for compatibility): other tasks' files are always left alone")
    ap.add_argument("--dispatch", action="store_true",
                    help="after committing, print `dispatch` output (next tasks and agents)")
    ap.add_argument("--pool", help="pool for --dispatch; default: pool.json of the run folder")
    ap.add_argument("--running", help="running tasks for --dispatch (default: from the pool)")
    ap.add_argument("--cap", type=int, default=10, help="cap for --dispatch")
    ap.add_argument("--batch", type=int, help="batch for --dispatch (1 = one task per agent); default: the plan's experiment claim")
    ap.add_argument("--also", action="extend", nargs="+", default=[], metavar="FILE",
                    help="commit FILE with the one named task even if another task owns it or nobody does")
    ap.add_argument("--claim", action="extend", nargs="+", default=[], metavar="FILE",
                    help="record that the one named task also commits FILE (needs --ruling); commits nothing")
    ap.add_argument("--ruling", help="why --also or --claim is needed; written to the ledger")
    ap.add_argument("--fix", action="append", default=[], metavar="IDS",
                    help="the checkpoint of one task closes these findings (F-Tn-k[,F-Tn-m], repeatable): fix subject and fix mark")
    a = ap.parse_args(argv)
    given = bool(a.plan)
    plan_arg = a.plan or nt.DEFAULT_PLAN  # the --plan value as passed, for the dismiss hint
    sd = state.for_plan(a.plan) if a.plan else state.resolve()  # the run folder: --plan's own once started (#178), else the session's
    a.sd = sd
    a.plan_arg = plan_arg
    if a.plan and os.path.isdir(a.plan):  # a run folder as --plan: its plan file (#456)
        import orchestrator  # lazy
        found = orchestrator.plan_file(state.plan_dir(a.plan))
        if found is None:
            print(f"error: --plan {a.plan} is a run folder with no plan file (stable.json, pool.json or plan.md name none); pass the plan file", file=sys.stderr)
            return 2
        a.plan = str(found)
    if not a.plan:  # the session run's own plan (stable.json, pool.json, sd/plan.md), else the default
        import orchestrator  # lazy
        found = orchestrator.plan_file(sd)
        a.plan = str(found) if found else nt.DEFAULT_PLAN
    if not a.claim:  # a claim only writes a ruling
        import render_edit  # lazy
        left = render_edit.applied(sd)
        if left:
            print(f"BLOCKED: render edits still applied: {', '.join(left)}; run sl render_edit restore first")
            return 2
    a.ledger = a.ledger or str(sd / "progress.md")  # defaults follow the parsed --plan, not the session's binding
    a.log = a.log or str(sd / "incidents.jsonl")
    a.pool = a.pool or str(sd / "pool.json")
    root = state.git_root(a.plan) if given else state.default_root()  # stat walk, no spawn; no --plan: the project root (#1131)
    if root and Path(root).resolve() != Path.cwd().resolve():  # --plan in another checkout: work there (#365)
        a.plan, a.ledger, a.log, a.pool = (os.path.abspath(x) for x in (a.plan, a.ledger, a.log, a.pool))
        os.chdir(root)
        os.environ["PWD"] = str(root)
    ids = [x for x in a.also + a.claim if re.fullmatch(r"T\d+", x) and not os.path.exists(x)]  # `--also F T1`: the greedy flag took the task id
    a.also = [x for x in a.also if x not in ids]
    a.claim = [x for x in a.claim if x not in ids]  # `--claim F T1` too
    a.task = a.task + ids
    if not a.task:
        ap.error("the following arguments are required: task")
    if a.also and not a.ruling:
        nt.die("--also needs --ruling TEXT")
    if a.claim and not a.ruling:
        nt.die("--claim needs --ruling TEXT")
    a.fix = fix_ids(a.fix)
    if a.fix and (a.claim or len(a.task) != 1):
        nt.die("--fix takes one task and cannot be combined with --claim")
    if a.claim and a.also:
        nt.die("--claim and --also cannot be combined")
    if a.claim and len(a.task) != 1:
        files = " ".join(map(shlex.quote, a.claim))  # a spaced path stays one argument (#1214)
        nt.die(f"--claim takes one task and commits nothing; to commit {files} with {a.task[0]} and commit {' '.join(a.task[1:])} in one call: "
               f"commit_task {' '.join(a.task)} --also {files} --ruling TEXT")

    info = nt.parse_plan(a.plan)  # parse plan, once for every task
    if "T0" not in info:  # a Wave 0 task synthesized by `wave0`
        import wave0  # lazy
        w0 = wave0.synth_info(a.plan)
        if w0:
            info["T0"] = {"id": "T0", "title": w0["title"], "owns": w0["owns"], "body": ""}
    a.w0 = wave0_stubs(a.plan)
    add_also_owns(info, a.ledger)  # --also files stay owned by their task
    if a.claim:  # a claim only records the ruling: nothing is committed
        if a.task[0] not in info:
            nt.die(f"unknown task {a.task[0]}")
        for raw in a.claim:
            name = raw if raw.replace("\\", "/").endswith("/") else _rel(raw)
            append_ledger(a.ledger, f"- Ruling: {a.task[0]} also commits {ledger_name(name)} - {a.ruling}")
            print(f"{a.task[0]} claimed {name}")
        tid = a.task[0]
        busy = task_running(sd, a.pool, tid)  # a running task's files are not ready to commit (#1212)
        tail = f" once {tid} reports DONE (a claim commits nothing; {tid} is still running)" if busy else " (a claim commits nothing; it records the ruling)"
        print(f"next: commit_task {tid} --plan {plan_arg}{tail}")
        return 0
    a.claims = {}  # entry -> task for this call's --also, known to every task in the call
    if a.also and a.task[0] in info:
        for raw in a.also:
            e = _rel(raw).rstrip("/")
            a.claims[e] = a.task[0]
            if e not in info[a.task[0]]["owns"]:
                info[a.task[0]]["owns"] = info[a.task[0]]["owns"] + [e]
    unknown = [t for t in a.task if t not in info]
    if len(a.task) == 1 and unknown:
        nt.die(f"unknown task {unknown[0]}")
    if len(a.task) == 1 and not info[a.task[0]]["owns"]:
        nt.die(f"{a.task[0]} has no Owns line")
    setup_exclude()

    own_files = set()  # bookkeeping files of the run itself, never in scope
    for p in (a.plan, a.ledger, a.log):
        try:
            own_files.add(Path(p).resolve().relative_to(Path.cwd().resolve()).as_posix())
        except ValueError:
            pass

    a.roots = pyroots.import_roots(Path("."), a.plan)
    a.blocked = set()  # files reported out-of-scope by any task
    a.left = set()  # unrelated files already listed as left uncommitted
    a.failed = {}  # task -> why it was not checkpointed
    a.probe_files = {}  # task -> generated probe files its new checkpoint took
    worst = 0
    committed = []
    also_all = a.also  # only the first task receives --also
    for i, tid in enumerate(a.task):
        a.also = also_all if i == 0 else []
        code, sha = commit_one(a, tid, info, own_files)  # see commit_one
        add_also_owns(info, a.ledger)  # rulings just recorded
        worst = max(worst, code)
        if sha:
            committed.append(tid)
            if tid in getattr(a, "unchanged", ()):
                print(f"{tid}: no change since its last checkpoint {sha}")
            else:
                print(sha if len(a.task) == 1 else f"{tid} {sha}")
                note = red_note(sd, tid, info[tid]["owns"])
                if note:
                    print(note, file=sys.stderr)
                if tid in a.probe_files:
                    pf = a.probe_files[tid]
                    tests = [Path(f).stem for f in pf if Path(f).name != "_probe_adapter.py"]
                    hint = f"; only if ruled no defect: sl probe_run --dismiss {tests[0]} --plan {plan_arg}; a test for a fixed defect stays" if tests else ""
                    print(f"{tid}: probe files committed: {' '.join(pf)} (a background probe_run wrote them{hint})")
        else:  # a task that is not checkpointed always says so, one task or several (#179)
            print(f"{tid} FAILED: {a.failed.get(tid, 'not checkpointed')}")
    if committed and not autocommit.is_on():  # the SHA is a hidden checkpoint: say how to get branch commits (#1606)
        print(f"{' '.join(committed)}: checkpoint, not on the branch: sl autocommit apply --plan {shlex.quote(plan_arg if given else a.plan)}", file=sys.stderr)
    if getattr(a, "owned_notes", None):  # a file a later task of this call checkpointed prints nothing (#667)
        for f in changed_vs_parent(list(a.owned_notes)):
            note_once(a, f"left uncommitted (owned by {', '.join(a.owned_notes[f])}, changed after its checkpoint; run commit_task {a.owned_notes[f][0]}): {f}")
    if a.blocked:  # one hint for every task, not one per task
        print("hint: commit or exclude these files, they are outside every Owns: " + ", ".join(sorted(a.blocked)))
    release_agents(a.pool, committed)
    try:  # a checkpointed task's test tree is not needed again; best effort (#614) | drops
        import trees  # lazy
        gone = [t for t in committed if not trees.is_busy(".", t) and trees.drop(".", t)]  # drops
        if gone:
            print("commit_task: removed test tree(s) nothing needs: " + ", ".join(gone), file=sys.stderr)
    except Exception:
        pass

    if a.dispatch:
        print("next:")
        try:  # the commits stand whatever happens here
            import dispatch  # lazy: dispatch imports this module
            batch = a.batch
            if batch is None:  # the run claimed an experiment (`sl experiment`, #53): its batch, as dispatch.main reads it
                import experiment
                batch = (experiment.for_plan(a.plan, Path(a.pool).parent) or {}).get("batch")
            dispatch.render(*dispatch.run(a.plan, a.pool, a.ledger, None, a.running, a.cap, batch=batch))  # see dispatch.run
        except (SystemExit, Exception) as e:
            print(f"warning: dispatch failed ({e}); run `dispatch` after fixing it", file=sys.stderr)
        try:  # review hints for the tasks this call committed, only while fleet is on (#455)
            import fleet_state, fleet_io  # lazy
            if committed and fleet_state.is_on(sd):
                for line in fleet_io.hint_lines(sd, a.plan, nt.SCRIPTS / "sl", set(committed)):
                    print(line)
        except Exception as e:
            print(f"warning: no review hints ({e})", file=sys.stderr)
    return worst


if __name__ == "__main__":
    sys.exit(main())
