"""The run's ledger, incident and test-summary readers the orchestrator layer shares with pt_review (moved from pt_review, W3-A).

pt_review re-exports every name, so flat callers keep `pt_review.<name>`.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

from superlite.core.jsonfile import read_json

IMPORT_ROOTS: list[str] = []  # set once per command by main


RESOLVED = {"fixed", "resolved", "closed", "wontfix", "accepted"}


def module_name(root: Path, file: Path) -> str:  # path syscalls total
    file = file.resolve()
    best: tuple[int, list[str]] | None = None  # (base depth, dotted parts): the deepest import root wins
    for base in (root / "src", root, *(root / r for r in IMPORT_ROOTS)):
        b = base.resolve()
        try:
            rel = file.relative_to(b)
        except ValueError:
            continue
        if best is None or len(b.parts) > best[0]:
            best = (len(b.parts), list(rel.with_suffix("").parts))
    if best is None:
        return file.stem
    parts = best[1]
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def norm_path(root: Path, file: str) -> str:  # path syscalls total
    """A repo-relative path: the root prefix and `./` dropped, a doubled leading folder (`pkg/pkg/x`) resolved once when only the shorter path exists."""
    f = str(file).replace("\\", "/")
    if f in ("", "-"):
        return f
    f = _rel(f, root)
    parts = f.split("/")
    k = len(parts) // 2
    while k >= 1:
        if parts[:k] == parts[k:2 * k] and not (root / "/".join(parts)).exists() and (root / "/".join(parts[k:])).exists():
            parts = parts[k:]
            k = len(parts) // 2
        else:
            k -= 1
    return "/".join(parts)


def on_disk(root: Path, file: str) -> bool:
    """`-` and an empty file name stand for no file; any other must be a file under the root or its src folder."""
    if file in ("", "-"):
        return True
    return (root / file).exists() or (root / "src" / file).exists()  # a directory counts as present


def split_gone(root: Path, entries: list[dict[str, Any]], changed: set[str] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(kept, gone): verified entries are always kept; an entry whose file is missing but is the one changed path ending in `/file` is rewritten to it."""
    kept: list[dict[str, Any]] = []
    gone: list[dict[str, Any]] = []
    for e in entries:
        f = str(e["file"])
        if e.get("kind") == "verified" or on_disk(root, f) or f in (changed or ()):  # a file this run's diff deleted is still an open finding
            kept.append(e)
            continue
        hits = [c for c in (changed or ()) if c.endswith("/" + f.lstrip("/"))]
        if len(hits) == 1:
            kept.append({**e, "file": hits[0]})
        else:
            gone.append(e)
    return kept, gone


def ledger_rulings(path: Path) -> list[str]:
    """The text of every `- Ruling:` line of the ledger."""
    if not path.is_file():
        return []
    out: list[str] = []
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\s*[-*]\s*Ruling:\s*(.+)", ln)
        if m:
            out.append(m.group(1).strip())
    return out


def ruled(entry: dict[str, Any], rulings: list[str]) -> bool:
    """A ledger ruling names the entry's `file:line` (no digit after the line) or, for a test failure, its `file::test`."""
    file, line = str(entry.get("file", "")), entry.get("line", 0)
    if file in ("", "-"):
        return False
    pats = [rf"(?<![\w./-]){re.escape(file)}:{line}(?!\d)"]
    tid = str(entry.get("context", "")).split(": ", 1)[0]
    if entry.get("kind") == "test-failure" and "::" in tid and tid.startswith(file):
        pats.append(rf"(?<![\w./-]){re.escape(tid)}(?!\w)")
    return any(re.search(pt_, r) for r in rulings for pt_ in pats)


def norm_summary(d: dict[str, Any], root: Path) -> dict[str, Any]:
    """A copy of a test summary whose `files` keys and failure file parts went through norm_path."""
    out = dict(d)
    if isinstance(d.get("files"), dict):
        out["files"] = {norm_path(root, k): v for k, v in d["files"].items()}
    if isinstance(d.get("failures"), list):
        out["failures"] = [norm_path(root, str(f).split("::", 1)[0]) + "::" + str(f).split("::", 1)[1] if "::" in str(f) else f for f in d["failures"]]
    return out


def read_incidents(path: Path, root: Path | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if path.is_file():
        for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            if isinstance(e, dict) and "file" in e:
                e["file"] = str(e.get("file", "")).replace("\\", "/")
                if root is not None:
                    e["file"] = norm_path(root, e["file"])
                try:
                    e["line"] = int(e.get("line") or 0)
                except (TypeError, ValueError):
                    e["line"] = 0
                out.append(e)
    return out


def is_ruling(entry: dict[str, Any]) -> bool:
    """True for the record `sl incident resolve` writes: a resolved resolution whose context starts with it."""
    res = str(entry.get("resolution", "")).lower()
    return res in RESOLVED and str(entry.get("context", "")).lower().startswith(res + ": ")


def open_entries(entries: list[dict[str, Any]], runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The open incidents as the packet counts them: stale test failures dropped against the runs (newest first), then
    per location only the non-verified entries logged after its newest resolved entry; a resolution not in RESOLVED
    (`partial` too) or none is open, so a location whose newest entry is resolved has none (#1506)."""
    kept = [e for e in entries if not stale_in_run(e, runs) and e.get("kind") != "verified"]
    start: dict[tuple[str, int], int] = {}  # location -> index after its newest resolved entry
    for i, e in enumerate(kept):
        if str(e.get("resolution") or "").lower() in RESOLVED:
            start[(e.get("file", ""), e.get("line", 0))] = i + 1
    return [e for i, e in enumerate(kept)
            if i >= start.get((e.get("file", ""), e.get("line", 0)), 0) and str(e.get("resolution") or "").lower() not in RESOLVED]


def _rel(file: str, root: Path | None) -> str:
    f = str(file).replace("\\", "/")
    if root is not None:
        for pre in (root.resolve().as_posix().rstrip("/"), root.as_posix().rstrip("/")):  # resolved and symlinked root prefixes
            if f.startswith(pre + "/"):
                f = f[len(pre) + 1:]  # absolute -> repo-relative
                break
    while f.startswith("./"):
        f = f[2:]
    return f


def load_summary(path: Path) -> dict[str, Any] | None:
    d = read_json(path)
    return d if isinstance(d, dict) else None


def _failure_test(entry: dict[str, Any]) -> tuple[str, str]:
    """(file, test name) of a test-failure incident: the node id after `::` wins; else the first `test_x` outside any path."""
    ctx = str(entry.get("context", ""))
    m = re.search(r"\.py::(\w+(?:::\w+)*)", ctx)  # `tests/test_a.py::test_x failed`, `...::TestK::test_x`
    name = m.group(1) if m else (re.search(r"\btest_\w+", re.sub(r"[\w./\\-]*\.py\b\S*", " ", ctx)) or [""])[0]  # a `test_` inside a file path is not a test name
    return str(entry.get("file", "")), str(name)


def stale_test_failure(entry: dict[str, Any], summary: dict[str, Any] | None) -> bool:
    """A test-failure incident is stale when the newest summary shows its file or test green; a resolve record never is (#1506)."""
    if is_ruling(entry) or entry.get("kind") != "test-failure" or not summary:
        return False
    files = summary.get("files")
    if not isinstance(files, dict):
        return False
    file, name = _failure_test(entry)
    counts = files.get(file)
    if not isinstance(counts, list) or len(counts) < 2:
        return False
    failures = [str(f) for f in (summary.get("failures") or [])]
    if name:
        return not any(re.match(rf"{re.escape(file)}::{re.escape(name)}(?!\w)", f) for f in failures)  # exact name: test_x must not match test_x2
    return not counts[1]


def killed(summary: dict[str, Any]) -> bool:
    """A run that was stopped or killed (its `error` says so): no result."""
    err = str(summary.get("error") or "")
    return bool(err) and ("stopped by" in err or "were killed" in err or "SIGTERM" in err)


def applicable_full(summary: object) -> bool:
    """True when summary is an applicable full-suite verdict: mode full, not recorded or --env, and either has a result or a non-killed error."""
    if not isinstance(summary, dict):
        return False
    if summary.get("mode") != "full" or summary.get("recorded") or summary.get("env"):
        return False
    return _has_result(summary) or (bool(summary.get("error")) and not killed(summary))


def _is_failing_verdict(summary: dict[str, Any]) -> int:
    """1 when the summary represents a failure/error verdict, else 0 (used on exact legacy time ties)."""
    if summary.get("error") and not killed(summary):
        return 1
    failed = summary.get("failed")
    if isinstance(failed, int) and failed > 0:
        return 1
    return 1 if summary.get("failures") else 0


def _freeze_files(files: object) -> tuple[tuple[str, tuple[Any, ...]], ...]:
    if not isinstance(files, dict):
        return ()
    out: list[tuple[str, tuple[Any, ...]]] = []
    for k, v in sorted((str(k), v) for k, v in files.items()):
        out.append((k, tuple(v) if isinstance(v, list) else (v,)))
    return tuple(out)


def summary_identity(summary: dict[str, Any]) -> tuple[Any, ...]:
    """Run identity shared by copies of one run; legacy summaries without run_id include coverage and failure details so distinct runs do not merge."""
    rid = summary.get("run_id")
    if isinstance(rid, str) and rid:
        return ("id", rid)
    fails = summary.get("failures")
    fail_key = tuple(str(x) for x in fails) if isinstance(fails, list) else ()
    return (
        "legacy",
        _num(summary.get("started")),
        summary.get("mode"),
        summary.get("passed"),
        summary.get("failed"),
        summary.get("skipped"),
        summary.get("task"),
        summary.get("error"),
        summary.get("recorded"),
        summary.get("scope"),
        _freeze_files(summary.get("files")),
        fail_key,
    )


def summary_prepub_key(summary: dict[str, Any]) -> tuple[int, float, str]:
    """Pre-publication order key `(is_timed, started, run_id)` shared by write guards and verdict ranking."""
    started = _num(summary.get("started"))
    rid = str(summary.get("run_id") or "") if isinstance(summary.get("run_id"), str) else ""
    return (1, started, rid) if started is not None else (0, 0.0, rid)


def summary_rank(summary: dict[str, Any], mtime: float = 0.0, name: str = "") -> tuple[int, float, str, float, int, str]:
    """Total verdict rank (higher wins): timed before untimed, started desc, run_id desc, then mtime desc, failure-over-pass on exact legacy tie, filename desc."""
    started = _num(summary.get("started"))
    rid = str(summary.get("run_id") or "") if isinstance(summary.get("run_id"), str) else ""
    fail_bit = _is_failing_verdict(summary)
    if started is not None:
        return (1, started, rid, mtime, fail_bit, name)
    return (0, 0.0, rid, mtime, fail_bit, name)


def _in_run_dir(target: Path, run_dir: Path) -> bool:
    """True when target resolves inside run_dir (confines pointer targets to the active run directory)."""
    try:
        return target.resolve().parent == run_dir.resolve()
    except OSError:
        return False


def _file_mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _pick_representative(copies: list[tuple[Path, dict[str, Any], float]], primary: Path) -> tuple[Path, dict[str, Any], float]:
    """Choose one stable representative for a run identity: prefer a retained copy over the primary path, breaking ties by fixed filename order."""
    prim = primary.resolve()

    def key(item: tuple[Path, dict[str, Any], float]) -> tuple[int, str]:
        p = item[0]
        try:
            is_retained = 1 if p.resolve() != prim else 0
        except OSError:
            is_retained = 1 if p != primary else 0
        return (is_retained, p.name)

    return max(copies, key=key)


def _pointer(summary: Path) -> dict[str, Any] | None:
    d = load_summary(summary.with_name(summary.stem + ".latest"))
    return d if d and d.get("summary") else None


def _confined_pointer_target(path: Path) -> Path | None:
    ptr = _pointer(path)
    if not ptr or ptr.get("mode") != "full":
        return None
    target = Path(str(ptr["summary"]))
    if not _in_run_dir(target, path.parent) or not target.is_file():
        return None
    return target


def newest_summary_path(path: Path) -> Path:
    """Pointer resolver: returns path unless a confined full pointer is active; when active, ranks confined pointer target against path and retained foreground full copies."""
    target = _confined_pointer_target(path)
    if target is None:
        return path
    candidates = [
        target,
        path,
        path.with_name(f"{path.stem}-full{path.suffix}"),
        path.with_name(f"{path.stem}-full-error{path.suffix}"),
    ]
    groups: dict[tuple[Any, ...], list[tuple[Path, dict[str, Any], float]]] = {}
    seen: set[Path] = set()
    for p in candidates:
        if not _in_run_dir(p, path.parent) or not p.is_file():
            continue
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        d = load_summary(p)
        if d is not None:
            groups.setdefault(summary_identity(d), []).append((p, d, _file_mtime(p)))
    best_path: Path | None = None
    best_rank: tuple[int, float, str, float, int, str] | None = None
    for copies in groups.values():
        p, d, mt = _pick_representative(copies, path)
        if not applicable_full(d):
            continue
        rank = summary_rank(d, mt, p.name)
        if best_rank is None or rank > best_rank:
            best_rank = rank
            best_path = p
    return best_path if best_path is not None else target


BASE_SKIPS_FILE = "test-summary-base.json"


def run_summary_entries(path: Path) -> list[tuple[dict[str, Any], float, str]]:
    """Deduplicated readable summaries of the active run directory as `(summary, rep_mtime, rep_name)`, ordered by mtime desc with timed summaries sorted in place by verdict rank."""
    first = newest_summary_path(path)
    raw_paths: list[Path] = [first, path] + [p for p in path.parent.glob("test-summary-*.json") if p.name != BASE_SKIPS_FILE]  # the base-skips file is no run (#886)
    groups: dict[tuple[Any, ...], list[tuple[Path, dict[str, Any], float]]] = {}
    seen: set[Path] = set()
    for p in raw_paths:
        if not p.is_file() or not _in_run_dir(p, path.parent):
            continue
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        d = load_summary(p)
        if d is not None:
            groups.setdefault(summary_identity(d), []).append((p, d, _file_mtime(p)))
    reps: list[tuple[Path, dict[str, Any], float]] = [_pick_representative(copies, path) for copies in groups.values()]
    reps.sort(key=lambda item: (item[2], item[0].name), reverse=True)
    timed_idx = [i for i, item in enumerate(reps) if _num(item[1].get("started")) is not None]
    timed_sorted = sorted(
        (reps[i] for i in timed_idx),
        key=lambda item: summary_rank(item[1], item[2], item[0].name),
        reverse=True,
    )
    for idx, item in zip(timed_idx, timed_sorted):
        reps[idx] = item
    return [(d, mt, p.name) for p, d, mt in reps]


def run_summaries(path: Path) -> list[dict[str, Any]]:
    """Every readable test summary of the run, newest first: deduplicated with retained-copy preference and timed summaries ordered by verdict rank."""
    return [d for d, _mt, _nm in run_summary_entries(path)]


def _listed(entry: dict[str, Any], summary: dict[str, Any]) -> bool:
    """The summary lists this failure: a `file::test: message` line for the entry's test, under the entry's file or,
    for a run_tests entry, under any file key (runs may key a JUnit file differently). The 200-char cuts of
    make_entry (an ellipsis) and write_summary (a short line) still match."""
    tid = str(entry.get("context", "")).split(": ", 1)[0]
    cut = tid.endswith("\u2026")
    tid = tid.rstrip("\u2026")
    want = tid if cut else tid + ":"
    file, any_file = str(entry.get("file", "")), entry.get("agent") == "run_tests"
    for f in summary.get("failures") or []:
        line = str(f)
        where, sep, rest = line.partition("::")
        if not sep or (where != file and not any_file):
            continue
        if rest == tid or rest.startswith(want) or (len(line) >= 200 and want.startswith(rest)):
            return True
    return False


def _full_ran(summary: dict[str, Any]) -> bool:
    """A full run that ran tests: a crash (an `error` key; older summaries: a bare error line without `::`) decides nothing."""
    fails = summary.get("failures") or []
    return bool((summary.get("mode") == "full" and not summary.get("error") and isinstance(fails, list)
            and not summary.get("recorded")  # a recorded run (run_tests --record) never closes incidents
            and all("::" in str(f) for f in fails)
            and any(isinstance(summary.get(k), int) and summary[k] > 0 for k in ("passed", "failed", "skipped"))))


def _num(v: object) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _started_before(summary: dict[str, Any], entry: dict[str, Any]) -> bool:
    """The run started before the entry was logged, so it never ran the failing code; unknown times: False (#101)."""
    started, logged = _num(summary.get("started")), _num(entry.get("epoch"))
    return started is not None and logged is not None and started <= logged


def _has_result(summary: dict[str, Any]) -> bool:
    """A run that ran tests: no `error`, and passed + failed + skipped above zero."""
    return bool(not summary.get("error") and sum(v for k in ("passed", "failed", "skipped") if isinstance((v := summary.get(k)), int)) > 0)


def stale_in_run(entry: dict[str, Any], summaries: list[dict[str, Any]]) -> bool:
    """The newest summary that covers the entry decides; none covers it: not stale. A summary covers an entry when
    it holds the entry's file or lists the failure; a full run also covers every `run_tests` failure, so a later
    full run closes each one it does not list, `-` entries from runners without JUnit included (#81). A run that
    started before the entry was logged covers nothing (#101). A resolve record is never stale, so a later green run
    cannot drop it and surface an older entry at its spot (#1506)."""
    if is_ruling(entry):
        return False
    summaries = [s for s in summaries if isinstance(s, dict) and isinstance(s.get("failures") or [], list)]  # a malformed summary (`failures` no list) decides nothing
    kind = entry.get("kind")
    file = str(entry.get("file", ""))
    if kind == "no-result" or (kind == "test-failure" and file == "-"):  # a later run with a result closes it
        task = entry.get("task")
        for s in summaries:
            if not isinstance(s, dict) or _started_before(s, entry) or not _has_result(s) or s.get("recorded"):
                continue
            if (task and s.get("task") == task) or (kind == "no-result" and s.get("mode") == "full"):  # the newest matching run decides
                return bool(kind == "no-result" or (not s.get("failed") and not s.get("failures")))  # a `-` failure needs it green
        if kind == "no-result":
            return False
    if kind != "test-failure":
        return False
    for s in summaries:
        if not isinstance(s, dict) or _started_before(s, entry):
            continue
        files = s.get("files")
        if isinstance(files, dict) and file in files:
            return stale_test_failure(entry, s)
        if _listed(entry, s):  # still failing in that run
            return False
        if entry.get("agent") == "run_tests" and _full_ran(s):
            return True
    return False


def _imported_names(path: Path) -> set[str]:  # read + parse total
    """Every dotted name a module imports, with each dotted prefix (`from a.b import c` -> a, a.b, a.b.c)."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8", errors="replace"))):
        if isinstance(node, ast.Import):
            dotted = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            dotted = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        else:
            continue
        for d in dotted:
            parts = d.split(".")
            names.update(".".join(parts[:k]) for k in range(1, len(parts) + 1))
    return names


def test_inputs(root: Path, test_file: str, changed: set[str] | None) -> list[str]:
    """The test file, the changed `.py` files it imports, then the changed `conftest.py` files at or above its folder."""
    out = [test_file]
    f = root / test_file
    if changed is None or not test_file.endswith(".py") or not f.is_file():
        return out
    try:
        names = _imported_names(f)
    except (SyntaxError, ValueError, OSError):
        return out
    for c in sorted(changed):
        if c.endswith(".py") and c != test_file and Path(c).name != "conftest.py" and (root / c).is_file() \
                and (module_name(root, root / c) in names or Path(c).stem in names):
            out.append(c)
    folder = Path(test_file).parent
    out += sorted(c for c in changed if Path(c).name == "conftest.py" and (Path(c).parent == folder or Path(c).parent in folder.parents))
    return out


def changed_after(root: Path, files: list[str], when: float) -> str | None:
    """The first file whose mtime is later than `when`, or that is missing; None when every file is older."""
    for rel in files:
        try:
            if (root / rel).stat().st_mtime > when:
                return rel
        except OSError:  # a missing file counts as changed
            return rel
    return None


def outdated_failure(root: Path, test_file: str, when: float, changed: set[str] | None) -> str | None:
    """The file that changed after a run at `when` (the test file, a conftest, an imported changed module), else None."""
    return changed_after(root, test_inputs(root, test_file, changed), when)


def outdated_incidents(root: Path, entries: list[dict[str, Any]], changed: set[str] | None) -> list[tuple[dict[str, Any], str]]:
    """run_tests test-failure incidents whose test inputs changed after they were logged; agent-logged ones never."""
    out: list[tuple[dict[str, Any], str]] = []
    for e in entries:
        epoch = e.get("epoch")
        if is_ruling(e) or e.get("kind") != "test-failure" or e.get("agent") != "run_tests" or _num(epoch) is None or e.get("file") in ("", "-"):  # a resolve record is never outdated
            continue
        why = outdated_failure(root, str(e["file"]), float(_num(epoch) or 0.0), changed)
        if why:
            out.append((e, why))
    return out


