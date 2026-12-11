"""Trial assembly: merges the nodes and calls of a stream, the root's session transcripts and run folders, rolls them
up, runs a task's hidden tests and checks and scores the trial (design sections 2, 5 and 11). Stdlib only."""
from __future__ import annotations
from dataclasses import fields, replace
from pathlib import Path
from typing import Any, Callable, TypeVar
import inspect
import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from tools import ROOT
from tools.bench import bench_events
from tools.bench import bench_ledger
from tools.bench import bench_process
from tools.bench import bench_session
from tools.bench import bench_stream
from tools.bench import bench_usage
from tools.bench.bench_record import Call, NodeRecord, TrialMeta, TrialRecord, Usage, score_trial
from tools.bench.bench_rollup import Totals, rollup

HIDDEN_TIMEOUT_S = 900  # the limit of the existing scorer (bench/harness.py:1111)
_BUCKETS = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output", "reasoning")
_INPUT = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read")
_NULL = Usage(None, None, None, None, None, None)
R = TypeVar("R")  # the result of one run folder's read
_DERIVED = {"id", "parent", "depth", "usage", "api_calls", "cache_misses", "intake_tokens"}  # set after the merge
_WEIGHTS = ROOT / "bench" / "capabilities" / "weights.json"  # this checkout's weights


class HiddenRunnerError(RuntimeError):
    """The hidden-test runner could not run or left no result file: the trial is `invalid`, reason `hidden runner`."""


def _read(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def merge_calls(parts: list[dict[str, Call]], nodes: list[NodeRecord]) -> dict[str, Call]:
    """One call per message id: on the deeper node, at equal depth on the node of the earlier part, with the largest
    value per bucket that is not None (design section 5)."""
    depth = {n.id: n.depth for n in nodes}
    out: dict[str, Call] = {}
    for part in parts:
        for mid, c in part.items():
            old = out.get(mid)
            if old is None:
                out[mid] = c
                continue
            vals = {k: [v for v in (getattr(old.usage, k), getattr(c.usage, k)) if v is not None] for k in _BUCKETS}
            usage = Usage(**{k: max(v) if v else None for k, v in vals.items()})
            win = c if depth.get(c.node, -1) > depth.get(old.node, -1) else old
            out[mid] = Call(win.node, win.seq, usage)
    return out


def _rename(nodes: list[NodeRecord], calls: dict[str, Call], joins: dict[str, str],
            stream_ids: set[str]) -> dict[str, Call]:
    """Give a node no stream node has the id of the stream child below the root that holds one of its message ids:
    on the node, on its calls and on the `parent` of its children."""
    ren: dict[str, str] = {}
    for mid, c in calls.items():
        if c.node not in stream_ids and mid in joins and c.node not in ren:
            ren[c.node] = joins[mid]
    for n in nodes:
        n.id = ren.get(n.id, n.id)
        n.parent = ren.get(n.parent, n.parent) if n.parent is not None else None
    return {mid: Call(ren.get(c.node, c.node), c.seq, c.usage) for mid, c in calls.items()}


def _missing(v: object) -> bool:
    return v is None or v == [] or v == "unknown"  # an empty flag list and status `unknown` carry no value


def _merge_nodes(sources: list[tuple[str, list[NodeRecord]]]) -> list[NodeRecord]:
    """One node per id: each field the first known value in source order; `parent` and `depth` from a session first."""
    recs: dict[str, list[tuple[str, NodeRecord]]] = {}
    for kind, nodes in sources:
        for n in nodes:
            recs.setdefault(n.id, []).append((kind, n))
    out: list[NodeRecord] = []
    for nid, rs in recs.items():
        node = replace(rs[0][1])
        for f in fields(NodeRecord):
            if f.name in _DERIVED:
                continue
            vals = [getattr(n, f.name) for _, n in rs]
            setattr(node, f.name, next((v for v in vals if not _missing(v)), vals[0]))
        nested = [n for k, n in rs if k == "session"] + [n for k, n in rs if k != "session"]
        node.depth = nested[0].depth
        node.parent = next((n.parent for n in nested if n.parent is not None), None)
        out.append(node)
    return out


def _apply_calls(nodes: list[NodeRecord], calls: dict[str, Call]) -> None:
    """Node usage, `api_calls`, `cache_misses` and `intake_tokens` from the merged calls; a node with none keeps null usage."""
    mine: dict[str, list[Call]] = {}
    for c in calls.values():
        mine.setdefault(c.node, []).append(c)
    for n in nodes:
        cs = sorted(mine.get(n.id, []), key=lambda c: c.seq)
        if not cs:
            n.usage = _NULL
            continue
        vals = {k: [getattr(c.usage, k) for c in cs] for k in _BUCKETS}
        n.usage = Usage(**{k: None if None in v else sum(x for x in v if x is not None) for k, v in vals.items()})
        n.api_calls = len(cs)
        n.cache_misses = sum(1 for c in cs[1:] if c.usage.cache_read == 0)
        first = [getattr(cs[0].usage, k) for k in _INPUT]
        n.intake_tokens = None if None in first else sum(v for v in first if v is not None)


def _weights() -> dict[str, Any]:
    try:
        w = json.loads(_WEIGHTS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return w if isinstance(w, dict) else {}


def _scopes(run_dirs: list[Path]) -> list[str]:
    """The worker id prefix of each run folder: none for the first (the work folder's own run), `r<n>:` for the n-th
    further one in sorted path order, from 2 (independent runs reuse worker ids)."""
    rank = {d: i for i, d in enumerate(sorted(run_dirs[1:], key=str), 2)}
    return ["" if i == 0 else f"r{rank[d]}:" for i, d in enumerate(run_dirs)]


def _claims(run_dirs: list[Path], read: Callable[[Path, Path | None, str, set[str]], R],
            archive: Path | None) -> list[R]:
    """`read(run_dir, archive, scope, claimed)` of each run folder, in `run_dirs` order. The run folders claim in the
    order `_scopes` ranks them (the first, then the further ones in sorted path order) through one shared set: a
    folder an earlier tree reads is never read again, so nodes and transcripts give a worker one id."""
    scopes = _scopes(run_dirs)
    claimed: set[str] = set()  # resolved run folders read so far, each owned by the tree that read it first
    order = [0, *sorted(range(1, len(run_dirs)), key=lambda i: str(run_dirs[i]))] if run_dirs else []
    got = {i: read(run_dirs[i], archive, scopes[i], claimed) for i in order}
    return [got[i] for i in range(len(run_dirs))]


def collect_nodes(stream: Path | None, run_dirs: list[Path],
                  session: Path | None = None, archive: Path | None = None) -> tuple[list[NodeRecord], Usage | None, Totals]:
    """Nodes of a trial or a real run (sources read as stream, session transcripts, run folders), its session totals
    and its roll-up with this checkout's weights. `archive` holds the ended runs (default each run folder's `runs`)."""
    text = _read(stream)
    sources: list[tuple[str, list[NodeRecord]]] = []
    parts: list[dict[str, Call]] = []
    root: str | None = None
    stream_ids: set[str] = set()
    joins: dict[str, str] = {}  # message id -> stream node below the root
    if stream is not None:
        s_nodes, s_calls, _ = bench_stream.collect_stream(text)
        root = s_nodes[0].id
        stream_ids = {n.id for n in s_nodes}
        depth = {n.id: n.depth for n in s_nodes}
        joins = {mid: c.node for mid, c in s_calls.items() if depth.get(c.node, 0) > 0}
        sources.append(("stream", s_nodes))
        parts.append(s_calls)
    others: list[tuple[str, tuple[list[NodeRecord], dict[str, Call]]]] = []
    if session is not None:
        others.append(("session", bench_session.collect_session(session)))
    others.extend(("run", got) for got in _claims(run_dirs, bench_ledger.collect_run, archive))
    for kind, (nodes, calls) in others:
        parts.append(_rename(nodes, calls, joins, stream_ids))
        sources.append((kind, nodes))
    merged = _merge_nodes(sources)
    fleet = {n.id for kind, ns in sources if kind == "run" for n in ns}
    for n in merged:
        if root is not None and n.id in fleet and n.id != root and n.depth == 1 and n.parent is None:
            n.parent = root  # the root started this lead
    _apply_calls(merged, merge_calls(parts, merged))
    totals_in = bench_usage.session_totals(text) if stream is not None else None
    return merged, totals_in, rollup(merged, _weights(), totals_in)


def _hidden_cmd(hidden: Path, junit: Path) -> list[str]:
    return ["uv", "run", "--no-project", "--with", "pytest", "python", "-m", "pytest", str(hidden), "-q",
            "-p", "no:cacheprovider", f"--junitxml={junit}"]


def _junit(path: Path) -> dict[str, bool]:
    """Test function name to passed: a case with a failure, error or skipped child did not pass."""
    try:
        tree = ET.parse(path)
    except (OSError, ET.ParseError) as e:
        raise HiddenRunnerError(f"unreadable result file: {e}") from e
    out: dict[str, bool] = {}
    for case in tree.getroot().iter("testcase"):
        out[str(case.get("name"))] = not any(ch.tag in ("failure", "error", "skipped") for ch in case)
    return out


def run_hidden(task: Path, work: Path) -> dict[str, bool]:
    """Run `<task>/hidden/` in `work` as the existing scorer does; `{}` without the folder or on timeout. Raises
    HiddenRunnerError when the runner cannot start or returns without a result file."""
    hidden = task / "hidden"
    if not hidden.is_dir():
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        junit = Path(tmp) / "junit.xml"
        env = dict(os.environ, PYTHONPATH=str(work))
        try:
            res = bench_process.run_measured(_hidden_cmd(hidden, junit), env, work, HIDDEN_TIMEOUT_S)
        except OSError as e:
            raise HiddenRunnerError(str(e)) from e
        if res.get("timed_out"):  # no credit, and no result file is read
            return {}
        if not junit.is_file():
            raise HiddenRunnerError("no result file")
        return _junit(junit)


def _init(text: str) -> dict[str, Any]:
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(e, dict) and e.get("type") == "system" and e.get("subtype") == "init":
            return e
    return {}


def _loaded_plugin(init: dict[str, Any]) -> tuple[bool, str | None]:
    """(whether the init event lists plugins, the path of its `superlite` plugin or None)."""
    plugins = init.get("plugins")
    if not isinstance(plugins, list) or not plugins:
        return False, None
    for p in plugins:
        if isinstance(p, dict) and p.get("name") == "superlite" and p.get("path"):
            return True, str(p["path"])
    return True, None


def _same(a: str, b: str) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return a == b


def _transcripts(run_dirs: list[Path], archive: Path | None = None) -> dict[str, str]:
    """Node id to transcript text for the run folders' nodes; a missing file is left out."""
    out: dict[str, str] = {}
    for paths in _claims(run_dirs, bench_ledger.transcript_paths, archive):
        for nid, p in paths.items():
            try:
                out[nid] = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
    return out


def _git(cwd: Path, *args: str) -> str | None:
    """Stdout of a git command in `cwd` without the caller's GIT_DIR, GIT_INDEX_FILE and GIT_WORK_TREE; None on failure."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    try:
        r = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _scratch(work: Path, tree: Path) -> bool:
    """True when `tree` lies below `work` and its path holds a `.superlite` component: a test or mutation tree."""
    try:
        rel = tree.resolve().relative_to(Path(work).resolve())
    except ValueError:
        return False
    return ".superlite" in rel.parts


def trial_trees(work: Path, before: list[Path]) -> tuple[Path, list[Path], Path]:
    """(judged tree, run folders, archive folder) of a trial in `work`. A new tree is one `git worktree list` names that
    `before` does not and whose path below `work` holds no `.superlite` component (superlite's own test and mutation
    trees are never judged and never read). The judged tree is the new tree that holds work (commits past the root commit, or a change
    outside `.superlite/`) with the most such commits, then the newest HEAD commit; `work` without one. The run folders
    are `.superlite` of `work` and of each new tree no lead of any of these run folders owns; the archive is
    `work/.superlite/runs`."""
    work = Path(work)
    sd = work / ".superlite"
    listed = (_git(work, "worktree", "list", "--porcelain") or "").splitlines()
    old = {Path(p).resolve() for p in [work, *before]}
    new = [Path(x[len("worktree "):]) for x in listed if x.startswith("worktree ")]
    new = [t for t in new if t.resolve() not in old and not _scratch(work, t)]
    roots = [f"^{r}" for r in (_git(work, "rev-list", "--max-parents=0", "HEAD") or "").split()]
    best: tuple[int, int, Path] | None = None
    for t in new:
        count = int((_git(t, "rev-list", "--count", "HEAD", *roots) or "0").strip() or 0)
        dirty = (_git(t, "status", "--porcelain", "--", ".", ":(exclude).superlite") or "").strip()
        if count == 0 and not dirty:
            continue
        when = int((_git(t, "log", "-1", "--format=%ct") or "0").strip() or 0)
        if best is None or (count, when) > best[:2]:
            best = (count, when, t)
    tops = [sd] + [t / ".superlite" for t in new]
    owned = {f.resolve() for d in tops for f, _, _ in bench_ledger._folders(d, sd / "runs")[1:]}  # noqa: SLF001  a lead's folder is read through the lead
    dirs = [sd] + [d for d in tops[1:] if d.resolve() not in owned]
    return (best[2] if best else work), dirs, sd / "runs"


def collect_trial(stream: Path, run_dirs: list[Path], work: Path, task: Path, meta: TrialMeta,
                  weights: dict[str, Any], before: list[Path] | None = None) -> TrialRecord:
    """Collect, merge, roll up, run the hidden tests and the task's check, and score one trial into its record. With
    `before` (the trees that existed at launch) the hidden tests and the check run in the tree `trial_trees` judges and
    the run folders of the new trees and the ended runs in `work/.superlite/runs` are read as well; the root transcript
    is found from `work` either way."""
    text = _read(stream)
    init = _init(text)
    sid = str(init.get("session_id") or "root")
    judged, archive = work, None
    if before is not None:
        judged, dirs, archive = trial_trees(work, before)
        have = {Path(d).resolve() for d in run_dirs}
        run_dirs = list(run_dirs) + [d for d in dirs if d.resolve() not in have]
    start = time.monotonic()
    try:
        found = bench_session.find_transcript(sid, work, meta.config_dir) if init.get("session_id") else None
        if archive is None:
            nodes, session, _ = collect_nodes(stream, run_dirs, found)
        else:
            nodes, session, _ = collect_nodes(stream, run_dirs, found, archive)
    except Exception as e:  # noqa: BLE001  a collector error nulls the metrics and keeps the outcome
        print(f"bench collect: {type(e).__name__}: {e}", file=sys.stderr)
        nodes, session = [NodeRecord(sid, None, 0, "root", "headless", init.get("model"), usage=_NULL)], None
    collect_s = float(time.monotonic() - start)
    top = next((n for n in nodes if n.id == sid), None) or next((n for n in nodes if n.parent is None and n.depth == 0), None)
    if top is not None and meta.process:
        top.cpu_s = meta.process.get("cpu_s")
        top.peak_mem_bytes = meta.process.get("peak_mem_bytes")
        top.method = meta.process.get("method")
    rollup(nodes, weights, session)  # the accounting rule every reader applies; the record keeps nodes and session
    reason = meta.invalid_reason
    listed, loaded = _loaded_plugin(init)
    if reason is None and listed and (loaded is None or not _same(loaded, meta.expected_plugin)):
        reason = "plugin"
    try:
        hidden = run_hidden(task, judged)
    except HiddenRunnerError as e:
        print(f"bench collect: hidden runner: {e}", file=sys.stderr)
        hidden, reason = {}, reason or "hidden runner"
    check = bench_events.load_module(task / "checks.py").check
    args: list[Any] = [judged, text, nodes, hidden]
    if len(inspect.signature(check).parameters) >= 5:
        args.append(_transcripts(run_dirs, archive))
    try:
        cps = list(check(*args))
    except Exception as e:  # noqa: BLE001  a defect in one check costs its trial, not the run
        message = " ".join(str(e).splitlines())[:200]
        print(f"bench collect: check: {type(e).__name__}: {message}", file=sys.stderr)
        cps, reason = [], reason or "check error"
    score, status = score_trial(cps, reason)
    spec = json.loads((task / "task.json").read_text(encoding="utf-8"))
    stamp = dict(meta.stamp)
    if loaded is not None:
        stamp["loaded_plugin"] = loaded  # kept in the untracked ledger only (design section 2)
    name, repeat, attempt = meta.slot
    return TrialRecord(run_id=meta.run_id, attempt=attempt, task=name, task_version=int(spec.get("version", 0)),
                       capability=int(spec.get("capability", 0)), tier=str(spec.get("tier", "")), repeat=repeat,
                       stamp=stamp, checkpoints=cps, score=score, status=status,
                       invalid_reason=reason if status == "invalid" else None, nodes=nodes, session=session,
                       collect_s=collect_s)
