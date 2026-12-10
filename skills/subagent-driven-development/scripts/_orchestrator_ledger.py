"""The run's ledger, incident and test-summary readers the orchestrator layer shares with pt_review (moved from pt_review, W3-A).

pt_review re-exports every name, so flat callers keep `pt_review.<name>`.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

import _moved  # noqa: F401 | puts src/ on sys.path for the superlite package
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


def _pointer(summary: Path) -> dict[str, Any] | None:
    d = load_summary(summary.with_name(summary.stem + ".latest"))
    return d if d and d.get("summary") else None


def newest_summary_path(path: Path) -> Path:
    ptr = _pointer(path)
    if ptr and ptr.get("mode") == "full" and Path(str(ptr["summary"])).is_file():
        return Path(str(ptr["summary"]))
    return path


BASE_SKIPS_FILE = "test-summary-base.json"


def run_summaries(path: Path) -> list[dict[str, Any]]:
    """Every readable test summary of the run, newest first: the one the packet reads, then `path` and `test-summary-*.json` by mtime."""
    first = newest_summary_path(path)
    rest = [path] + [p for p in path.parent.glob("test-summary-*.json") if p.name != BASE_SKIPS_FILE]  # the base-skips file is no run (#886)

    def mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0
    rest.sort(key=mtime, reverse=True)
    out: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for p in [first] + rest:
        if p in seen:
            continue
        seen.add(p)
        d = load_summary(p)
        if d is not None:
            out.append(d)
    return out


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


