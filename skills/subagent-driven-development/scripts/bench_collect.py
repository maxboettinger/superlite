"""Trial assembly: merges the nodes and calls of a stream, the root's session transcripts and run folders, rolls them
up, runs a task's hidden tests and checks and scores the trial (design sections 2, 5 and 11). Stdlib only."""
# Complexity notation:
#   n = nodes of one trial, c = calls (message ids) of one trial, s = sources (stream, session, run folders),
#   L = artifact lines, t = seconds the hidden runner takes
from __future__ import annotations  # O(1)
from dataclasses import fields, replace  # O(1)
from pathlib import Path  # O(1)
from typing import Any, Callable, TypeVar  # O(1)
import inspect  # O(1)
import json  # O(1)
import os  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import tempfile  # O(1)
import time  # O(1)
import xml.etree.ElementTree as ET  # O(1)

import bench_events  # O(1)
import bench_ledger  # O(1)
import bench_process  # O(1)
import bench_session  # O(1)
import bench_stream  # O(1)
import bench_usage  # O(1)
from bench_record import Call, NodeRecord, TrialMeta, TrialRecord, Usage, score_trial  # O(1)
from bench_rollup import Totals, rollup  # O(1)

HIDDEN_TIMEOUT_S = 900  # the limit of the existing scorer (bench/harness.py:1111) | O(1)
_BUCKETS = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output", "reasoning")  # O(1)
_INPUT = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read")  # O(1)
_NULL = Usage(None, None, None, None, None, None)  # O(1)
R = TypeVar("R")  # the result of one run folder's read | O(1)
_DERIVED = {"id", "parent", "depth", "usage", "api_calls", "cache_misses", "intake_tokens"}  # set after the merge | O(1)
_WEIGHTS = Path(__file__).resolve().parents[3] / "bench" / "capabilities" / "weights.json"  # this checkout's weights | O(1)


class HiddenRunnerError(RuntimeError):  # O(1)
    """The hidden-test runner could not run or left no result file: the trial is `invalid`, reason `hidden runner`."""


def _read(path: Path | None) -> str:  # O(file)
    if path is None:  # O(1)
        return ""  # O(1)
    try:  # O(1)
        return path.read_text(encoding="utf-8", errors="replace")  # O(file)
    except OSError:  # O(1)
        return ""  # O(1)


def merge_calls(parts: list[dict[str, Call]], nodes: list[NodeRecord]) -> dict[str, Call]:  # O(s * c)
    """One call per message id: on the deeper node, at equal depth on the node of the earlier part, with the largest
    value per bucket that is not None (design section 5)."""
    depth = {n.id: n.depth for n in nodes}  # O(n)
    out: dict[str, Call] = {}  # O(1)
    for part in parts:  # O(s)
        for mid, c in part.items():  # O(c)
            old = out.get(mid)  # O(1)
            if old is None:  # O(1)
                out[mid] = c  # O(1)
                continue  # O(1)
            vals = {k: [v for v in (getattr(old.usage, k), getattr(c.usage, k)) if v is not None] for k in _BUCKETS}  # O(1)
            usage = Usage(**{k: max(v) if v else None for k, v in vals.items()})  # O(1)
            win = c if depth.get(c.node, -1) > depth.get(old.node, -1) else old  # O(1)
            out[mid] = Call(win.node, win.seq, usage)  # O(1)
    return out  # O(1)


def _rename(nodes: list[NodeRecord], calls: dict[str, Call], joins: dict[str, str],  # O(n + c)
            stream_ids: set[str]) -> dict[str, Call]:  # O(1)
    """Give a node no stream node has the id of the stream child below the root that holds one of its message ids:
    on the node, on its calls and on the `parent` of its children."""
    ren: dict[str, str] = {}  # O(1)
    for mid, c in calls.items():  # O(c)
        if c.node not in stream_ids and mid in joins and c.node not in ren:  # O(1)
            ren[c.node] = joins[mid]  # O(1)
    for n in nodes:  # O(n)
        n.id = ren.get(n.id, n.id)  # O(1)
        n.parent = ren.get(n.parent, n.parent) if n.parent is not None else None  # O(1)
    return {mid: Call(ren.get(c.node, c.node), c.seq, c.usage) for mid, c in calls.items()}  # O(c)


def _missing(v: object) -> bool:  # O(1)
    return v is None or v == [] or v == "unknown"  # an empty flag list and status `unknown` carry no value | O(1)


def _merge_nodes(sources: list[tuple[str, list[NodeRecord]]]) -> list[NodeRecord]:  # O(n * s)
    """One node per id: each field the first known value in source order; `parent` and `depth` from a session first."""
    recs: dict[str, list[tuple[str, NodeRecord]]] = {}  # O(1)
    for kind, nodes in sources:  # O(s)
        for n in nodes:  # O(n)
            recs.setdefault(n.id, []).append((kind, n))  # O(1)
    out: list[NodeRecord] = []  # O(1)
    for nid, rs in recs.items():  # O(n)
        node = replace(rs[0][1])  # O(1)
        for f in fields(NodeRecord):  # O(1)
            if f.name in _DERIVED:  # O(1)
                continue  # O(1)
            vals = [getattr(n, f.name) for _, n in rs]  # O(s)
            setattr(node, f.name, next((v for v in vals if not _missing(v)), vals[0]))  # O(s)
        nested = [n for k, n in rs if k == "session"] + [n for k, n in rs if k != "session"]  # O(s)
        node.depth = nested[0].depth  # O(1)
        node.parent = next((n.parent for n in nested if n.parent is not None), None)  # O(s)
        out.append(node)  # O(1)
    return out  # O(n)


def _apply_calls(nodes: list[NodeRecord], calls: dict[str, Call]) -> None:  # O(n + c log c)
    """Node usage, `api_calls`, `cache_misses` and `intake_tokens` from the merged calls; a node with none keeps null usage."""
    mine: dict[str, list[Call]] = {}  # O(1)
    for c in calls.values():  # O(c)
        mine.setdefault(c.node, []).append(c)  # O(1)
    for n in nodes:  # O(n)
        cs = sorted(mine.get(n.id, []), key=lambda c: c.seq)  # O(c log c)
        if not cs:  # O(1)
            n.usage = _NULL  # O(1)
            continue  # O(1)
        vals = {k: [getattr(c.usage, k) for c in cs] for k in _BUCKETS}  # O(c)
        n.usage = Usage(**{k: None if None in v else sum(x for x in v if x is not None) for k, v in vals.items()})  # O(c)
        n.api_calls = len(cs)  # O(1)
        n.cache_misses = sum(1 for c in cs[1:] if c.usage.cache_read == 0)  # O(c)
        first = [getattr(cs[0].usage, k) for k in _INPUT]  # O(1)
        n.intake_tokens = None if None in first else sum(v for v in first if v is not None)  # O(1)


def _weights() -> dict[str, Any]:  # O(file)
    try:  # O(1)
        w = json.loads(_WEIGHTS.read_text(encoding="utf-8"))  # O(file)
    except (OSError, ValueError):  # O(1)
        return {}  # O(1)
    return w if isinstance(w, dict) else {}  # O(1)


def _scopes(run_dirs: list[Path]) -> list[str]:  # O(s log s)
    """The worker id prefix of each run folder: none for the first (the work folder's own run), `r<n>:` for the n-th
    further one in sorted path order, from 2 (independent runs reuse worker ids)."""
    rank = {d: i for i, d in enumerate(sorted(run_dirs[1:], key=str), 2)}  # O(s log s)
    return ["" if i == 0 else f"r{rank[d]}:" for i, d in enumerate(run_dirs)]  # O(s)


def _claims(run_dirs: list[Path], read: Callable[[Path, Path | None, str, set[str]], R],  # O(s log s + s * read)
            archive: Path | None) -> list[R]:  # O(1)
    """`read(run_dir, archive, scope, claimed)` of each run folder, in `run_dirs` order. The run folders claim in the
    order `_scopes` ranks them (the first, then the further ones in sorted path order) through one shared set: a
    folder an earlier tree reads is never read again, so nodes and transcripts give a worker one id."""
    scopes = _scopes(run_dirs)  # O(s log s)
    claimed: set[str] = set()  # resolved run folders read so far, each owned by the tree that read it first | O(1)
    order = [0, *sorted(range(1, len(run_dirs)), key=lambda i: str(run_dirs[i]))] if run_dirs else []  # O(s log s)
    got = {i: read(run_dirs[i], archive, scopes[i], claimed) for i in order}  # O(s * read)
    return [got[i] for i in range(len(run_dirs))]  # O(s)


def collect_nodes(stream: Path | None, run_dirs: list[Path],  # O(L + n * s + c log c)
                  session: Path | None = None, archive: Path | None = None) -> tuple[list[NodeRecord], Usage | None, Totals]:  # O(1)
    """Nodes of a trial or a real run (sources read as stream, session transcripts, run folders), its session totals
    and its roll-up with this checkout's weights. `archive` holds the ended runs (default each run folder's `runs`)."""
    text = _read(stream)  # O(L)
    sources: list[tuple[str, list[NodeRecord]]] = []  # O(1)
    parts: list[dict[str, Call]] = []  # O(1)
    root: str | None = None  # O(1)
    stream_ids: set[str] = set()  # O(1)
    joins: dict[str, str] = {}  # message id -> stream node below the root | O(1)
    if stream is not None:  # O(1)
        s_nodes, s_calls, _ = bench_stream.collect_stream(text)  # O(L)
        root = s_nodes[0].id  # O(1)
        stream_ids = {n.id for n in s_nodes}  # O(n)
        depth = {n.id: n.depth for n in s_nodes}  # O(n)
        joins = {mid: c.node for mid, c in s_calls.items() if depth.get(c.node, 0) > 0}  # O(c)
        sources.append(("stream", s_nodes))  # O(1)
        parts.append(s_calls)  # O(1)
    others: list[tuple[str, tuple[list[NodeRecord], dict[str, Call]]]] = []  # O(1)
    if session is not None:  # O(1)
        others.append(("session", bench_session.collect_session(session)))  # O(L)
    others.extend(("run", got) for got in _claims(run_dirs, bench_ledger.collect_run, archive))  # O(L)
    for kind, (nodes, calls) in others:  # O(s)
        parts.append(_rename(nodes, calls, joins, stream_ids))  # O(n + c)
        sources.append((kind, nodes))  # O(1)
    merged = _merge_nodes(sources)  # O(n * s)
    fleet = {n.id for kind, ns in sources if kind == "run" for n in ns}  # O(n)
    for n in merged:  # O(n)
        if root is not None and n.id in fleet and n.id != root and n.depth == 1 and n.parent is None:  # O(1)
            n.parent = root  # the root started this lead | O(1)
    _apply_calls(merged, merge_calls(parts, merged))  # O(s * c + c log c)
    totals_in = bench_usage.session_totals(text) if stream is not None else None  # O(L)
    return merged, totals_in, rollup(merged, _weights(), totals_in)  # O(n)


def _hidden_cmd(hidden: Path, junit: Path) -> list[str]:  # O(1)
    return ["uv", "run", "--no-project", "--with", "pytest", "python", "-m", "pytest", str(hidden), "-q",  # O(1)
            "-p", "no:cacheprovider", f"--junitxml={junit}"]  # O(1)


def _junit(path: Path) -> dict[str, bool]:  # O(file)
    """Test function name to passed: a case with a failure, error or skipped child did not pass."""
    try:  # O(1)
        tree = ET.parse(path)  # O(file)
    except (OSError, ET.ParseError) as e:  # O(1)
        raise HiddenRunnerError(f"unreadable result file: {e}") from e  # O(1)
    out: dict[str, bool] = {}  # O(1)
    for case in tree.getroot().iter("testcase"):  # O(cases)
        out[str(case.get("name"))] = not any(ch.tag in ("failure", "error", "skipped") for ch in case)  # O(children)
    return out  # O(1)


def run_hidden(task: Path, work: Path) -> dict[str, bool]:  # O(t)
    """Run `<task>/hidden/` in `work` as the existing scorer does; `{}` without the folder or on timeout. Raises
    HiddenRunnerError when the runner cannot start or returns without a result file."""
    hidden = task / "hidden"  # O(1)
    if not hidden.is_dir():  # O(1)
        return {}  # O(1)
    with tempfile.TemporaryDirectory() as tmp:  # O(1)
        junit = Path(tmp) / "junit.xml"  # O(1)
        env = dict(os.environ, PYTHONPATH=str(work))  # O(env)
        try:  # O(1)
            res = bench_process.run_measured(_hidden_cmd(hidden, junit), env, work, HIDDEN_TIMEOUT_S)  # O(t)
        except OSError as e:  # O(1)
            raise HiddenRunnerError(str(e)) from e  # O(1)
        if res.get("timed_out"):  # no credit, and no result file is read | O(1)
            return {}  # O(1)
        if not junit.is_file():  # O(1)
            raise HiddenRunnerError("no result file")  # O(1)
        return _junit(junit)  # O(file)


def _init(text: str) -> dict[str, Any]:  # O(L)
    for line in text.splitlines():  # O(L)
        try:  # O(1)
            e = json.loads(line)  # O(line)
        except (ValueError, RecursionError):  # O(1)
            continue  # O(1)
        if isinstance(e, dict) and e.get("type") == "system" and e.get("subtype") == "init":  # O(1)
            return e  # O(1)
    return {}  # O(1)


def _loaded_plugin(init: dict[str, Any]) -> tuple[bool, str | None]:  # O(plugins)
    """(whether the init event lists plugins, the path of its `superlite` plugin or None)."""
    plugins = init.get("plugins")  # O(1)
    if not isinstance(plugins, list) or not plugins:  # O(1)
        return False, None  # O(1)
    for p in plugins:  # O(plugins)
        if isinstance(p, dict) and p.get("name") == "superlite" and p.get("path"):  # O(1)
            return True, str(p["path"])  # O(1)
    return True, None  # O(1)


def _same(a: str, b: str) -> bool:  # O(1)
    try:  # O(1)
        return Path(a).resolve() == Path(b).resolve()  # O(1)
    except OSError:  # O(1)
        return a == b  # O(1)


def _transcripts(run_dirs: list[Path], archive: Path | None = None) -> dict[str, str]:  # O(L)
    """Node id to transcript text for the run folders' nodes; a missing file is left out."""
    out: dict[str, str] = {}  # O(1)
    for paths in _claims(run_dirs, bench_ledger.transcript_paths, archive):  # O(s)
        for nid, p in paths.items():  # O(m)
            try:  # O(1)
                out[nid] = p.read_text(encoding="utf-8", errors="replace")  # O(file)
            except OSError:  # O(1)
                continue  # O(1)
    return out  # O(1)


def _git(cwd: Path, *args: str) -> str | None:  # O(git)
    """Stdout of a git command in `cwd` without the caller's GIT_DIR, GIT_INDEX_FILE and GIT_WORK_TREE; None on failure."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}  # O(env)
    try:  # O(1)
        r = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=60)  # O(git)
    except (OSError, subprocess.SubprocessError):  # O(1)
        return None  # O(1)
    return r.stdout if r.returncode == 0 else None  # O(1)


def _scratch(work: Path, tree: Path) -> bool:  # O(depth)
    """True when `tree` lies below `work` and its path holds a `.superlite` component: a test or mutation tree."""
    try:  # O(1)
        rel = tree.resolve().relative_to(Path(work).resolve())  # O(depth)
    except ValueError:  # O(1)
        return False  # O(1)
    return ".superlite" in rel.parts  # O(depth)


def trial_trees(work: Path, before: list[Path]) -> tuple[Path, list[Path], Path]:  # O(w * git)
    """(judged tree, run folders, archive folder) of a trial in `work`. A new tree is one `git worktree list` names that
    `before` does not and whose path below `work` holds no `.superlite` component (superlite's own test and mutation
    trees are never judged and never read). The judged tree is the new tree that holds work (commits past the root commit, or a change
    outside `.superlite/`) with the most such commits, then the newest HEAD commit; `work` without one. The run folders
    are `.superlite` of `work` and of each new tree no lead of any of these run folders owns; the archive is
    `work/.superlite/runs`."""
    work = Path(work)  # O(1)
    sd = work / ".superlite"  # O(1)
    listed = (_git(work, "worktree", "list", "--porcelain") or "").splitlines()  # O(w)
    old = {Path(p).resolve() for p in [work, *before]}  # O(w)
    new = [Path(x[len("worktree "):]) for x in listed if x.startswith("worktree ")]  # O(w)
    new = [t for t in new if t.resolve() not in old and not _scratch(work, t)]  # O(w)
    roots = [f"^{r}" for r in (_git(work, "rev-list", "--max-parents=0", "HEAD") or "").split()]  # O(commits)
    best: tuple[int, int, Path] | None = None  # O(1)
    for t in new:  # O(w)
        count = int((_git(t, "rev-list", "--count", "HEAD", *roots) or "0").strip() or 0)  # O(git)
        dirty = (_git(t, "status", "--porcelain", "--", ".", ":(exclude).superlite") or "").strip()  # O(git)
        if count == 0 and not dirty:  # O(1)
            continue  # O(1)
        when = int((_git(t, "log", "-1", "--format=%ct") or "0").strip() or 0)  # O(git)
        if best is None or (count, when) > best[:2]:  # O(1)
            best = (count, when, t)  # O(1)
    tops = [sd] + [t / ".superlite" for t in new]  # O(w)
    owned = {f.resolve() for d in tops for f, _, _ in bench_ledger._folders(d, sd / "runs")[1:]}  # noqa: SLF001  a lead's folder is read through the lead | O(w * (w + r + m))
    dirs = [sd] + [d for d in tops[1:] if d.resolve() not in owned]  # O(w)
    return (best[2] if best else work), dirs, sd / "runs"  # O(1)


def collect_trial(stream: Path, run_dirs: list[Path], work: Path, task: Path, meta: TrialMeta,  # O(L + n * s + c log c + t)
                  weights: dict[str, Any], before: list[Path] | None = None) -> TrialRecord:  # O(1)
    """Collect, merge, roll up, run the hidden tests and the task's check, and score one trial into its record. With
    `before` (the trees that existed at launch) the hidden tests and the check run in the tree `trial_trees` judges and
    the run folders of the new trees and the ended runs in `work/.superlite/runs` are read as well; the root transcript
    is found from `work` either way."""
    text = _read(stream)  # O(L)
    init = _init(text)  # O(L)
    sid = str(init.get("session_id") or "root")  # O(1)
    judged, archive = work, None  # O(1)
    if before is not None:  # O(1)
        judged, dirs, archive = trial_trees(work, before)  # O(w * git)
        have = {Path(d).resolve() for d in run_dirs}  # O(s)
        run_dirs = list(run_dirs) + [d for d in dirs if d.resolve() not in have]  # O(s)
    start = time.monotonic()  # O(1)
    try:  # O(1)
        found = bench_session.find_transcript(sid, work, meta.config_dir) if init.get("session_id") else None  # O(p)
        if archive is None:  # O(1)
            nodes, session, _ = collect_nodes(stream, run_dirs, found)  # O(L + n * s + c log c)
        else:  # O(1)
            nodes, session, _ = collect_nodes(stream, run_dirs, found, archive)  # O(L + n * s + c log c)
    except Exception as e:  # noqa: BLE001  a collector error nulls the metrics and keeps the outcome | O(1)
        print(f"bench collect: {type(e).__name__}: {e}", file=sys.stderr)  # O(1)
        nodes, session = [NodeRecord(sid, None, 0, "root", "headless", init.get("model"), usage=_NULL)], None  # O(1)
    collect_s = float(time.monotonic() - start)  # O(1)
    top = next((n for n in nodes if n.id == sid), None) or next((n for n in nodes if n.parent is None and n.depth == 0), None)  # O(n)
    if top is not None and meta.process:  # O(1)
        top.cpu_s = meta.process.get("cpu_s")  # O(1)
        top.peak_mem_bytes = meta.process.get("peak_mem_bytes")  # O(1)
        top.method = meta.process.get("method")  # O(1)
    rollup(nodes, weights, session)  # the accounting rule every reader applies; the record keeps nodes and session | O(n)
    reason = meta.invalid_reason  # O(1)
    listed, loaded = _loaded_plugin(init)  # O(plugins)
    if reason is None and listed and (loaded is None or not _same(loaded, meta.expected_plugin)):  # O(1)
        reason = "plugin"  # O(1)
    try:  # O(1)
        hidden = run_hidden(task, judged)  # O(t)
    except HiddenRunnerError as e:  # O(1)
        print(f"bench collect: hidden runner: {e}", file=sys.stderr)  # O(1)
        hidden, reason = {}, reason or "hidden runner"  # O(1)
    check = bench_events.load_module(task / "checks.py").check  # O(file)
    args: list[Any] = [judged, text, nodes, hidden]  # O(1)
    if len(inspect.signature(check).parameters) >= 5:  # O(1)
        args.append(_transcripts(run_dirs, archive))  # O(L)
    try:  # O(1)
        cps = list(check(*args))  # O(check)
    except Exception as e:  # noqa: BLE001  a defect in one check costs its trial, not the run | O(1)
        message = " ".join(str(e).splitlines())[:200]  # O(m)
        print(f"bench collect: check: {type(e).__name__}: {message}", file=sys.stderr)  # O(1)
        cps, reason = [], reason or "check error"  # O(1)
    score, status = score_trial(cps, reason)  # O(cps)
    spec = json.loads((task / "task.json").read_text(encoding="utf-8"))  # O(file)
    stamp = dict(meta.stamp)  # O(1)
    if loaded is not None:  # O(1)
        stamp["loaded_plugin"] = loaded  # kept in the untracked ledger only (design section 2) | O(1)
    name, repeat, attempt = meta.slot  # O(1)
    return TrialRecord(run_id=meta.run_id, attempt=attempt, task=name, task_version=int(spec.get("version", 0)),  # O(1)
                       capability=int(spec.get("capability", 0)), tier=str(spec.get("tier", "")), repeat=repeat,  # O(1)
                       stamp=stamp, checkpoints=cps, score=score, status=status,  # O(1)
                       invalid_reason=reason if status == "invalid" else None, nodes=nodes, session=session,  # O(1)
                       collect_s=collect_s)  # O(1)
