"""Ledger and transcript collector: reads a run folder's fleet.json files, reports, briefs and stop records into nodes
(parents through `lead_sd`, retries, comm sizes, statuses) and reads each named session transcript once. Stdlib only."""
from __future__ import annotations
from pathlib import Path
from typing import Any
import json
import os
import re
import subprocess

from tools.bench import bench_session
from tools.bench.bench_record import Call, NodeRecord

_DONE = ("DONE", "DONE_WITH_CONCERNS", "APPROVED", "CHANGES_REQUESTED")
_FAILED = ("BLOCKED", "NEEDS_CONTEXT", "NEEDS_DECISION")


def _json(path: Path) -> Any:  # noqa: ANN401
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _chars(path: str | Path | None, base: Path) -> int | None:
    """The characters of a file named by a record (relative names resolve against `base`), None when unreadable."""
    if not path:
        return None
    p = Path(path)
    try:
        return len((p if p.is_absolute() else base / p).read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None


def _key(owner: str | None, wid: str) -> str:
    """Node id of a worker id read from the folder a lead `owner` owns: `<lead's node id>/<worker id>`, bare at top level."""
    return f"{owner}/{wid}" if owner else wid


def _cwd(transcript: Path) -> Path | None:
    """The working directory the first row of a session transcript that records one names, None without one."""
    try:
        with transcript.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and isinstance(e.get("cwd"), str) and e["cwd"]:
                    return Path(e["cwd"])
    except OSError:
        return None
    return None


def _trees(work: Path) -> list[Path]:
    """`work` and every tree `git worktree list --porcelain` names for its repository, resolved."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    try:
        r = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=work, env=env, capture_output=True, text=True,
                           timeout=60)
        listed = r.stdout.splitlines() if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        listed = []
    return [work.resolve()] + [Path(x[len("worktree "):]).resolve() for x in listed if x.startswith("worktree ")]


def _inside(where: Path, roots: list[Path]) -> bool:
    """True when the tree of the resolved run folder `where` (its parent when the folder is a `.superlite`) lies in one
    of `roots` and the path below every root it lies in holds no `.superlite` component (a test or mutation tree)."""
    tree = where.parent if where.name == ".superlite" else where
    rels = [tree.relative_to(t).parts for t in roots if tree.is_relative_to(t)]
    return bool(rels) and not any(".superlite" in p for p in rels)


def _lead_dirs(folder: Path, owner: str | None, depth: int, runs: Path, linked: set[str]) -> list[tuple[str, Path]]:
    """(node id, `<cwd>/.superlite`) of each lead of `folder` no `fleet.json` links (ids in `linked` are): a lead is a
    `fleet:lead` stop record or a report with role `lead`, its folder the `cwd` the rows of the transcript its newest
    stop record names hold (no file superlite writes names a lead's run folder once `fleet off` removed `fleet.json`)."""
    here = [(folder, owner, depth)]
    latest = _latest(_stops(here, runs))
    leads = {k for k, e in latest.items() if e.get("type") == "fleet:lead"}
    leads |= {k for k, (rep, _, _) in _reports(here).items() if rep.get("role") == "lead"}
    out: list[tuple[str, Path]] = []
    for k in sorted(leads - linked):
        p = Path(str(latest[k]["transcript"])) if k in latest else None
        cwd = _cwd(p) if p is not None and not _is_sub(p) else None
        if cwd is not None:
            out.append((k, cwd / ".superlite"))
    return out


def _folders(run_dir: Path, archive: Path | None = None,
             claimed: set[str] | None = None) -> list[tuple[Path, str | None, int]]:
    """Every run folder of the tree as (folder, lead id that owns it, depth of its workers): a lead's `lead_sd` is one;
    a lead no `fleet.json` links owns the `.superlite` of its transcript's `cwd` when that folder exists. Either route
    reads a folder only when, resolved through symlinks, it lies in the work folder (`run_dir`'s parent) or a tree
    `git worktree list` names for its repository, and not in a scratch tree (`_inside`). `archive` holds the ended
    runs (default `run_dir/runs`). `claimed` holds the resolved folders earlier run folder trees of the trial own:
    none of them is read, and each folder read here is added (one owner per folder across the trial)."""
    out: list[tuple[Path, str | None, int]] = []
    seen: set[str] = claimed if claimed is not None else set()
    todo: list[tuple[Path, str | None, int]] = [(run_dir, None, 1)]
    runs = archive if archive is not None else run_dir / "runs"
    work = run_dir.resolve().parent
    trees: list[Path] | None = None  # the trial's trees, read once on first need

    def admit(cand: Path) -> bool:
        """True when a lead's run folder `cand` lies in the trial (one check for both routes)."""
        nonlocal trees
        where = cand.resolve()
        if trees is None and not where.is_relative_to(work):
            trees = _trees(work)
        return _inside(where, [work] + (trees or []))

    while todo:
        folder, owner, depth = todo.pop(0)
        key = str(folder.resolve())
        if key in seen:
            continue
        seen.add(key)
        out.append((folder, owner, depth))
        data = _json(folder / "fleet.json")
        workers = data.get("workers") if isinstance(data, dict) else None
        linked: set[str] = set()
        for wid, w in (workers or {}).items():
            if isinstance(w, dict) and w.get("role") == "lead" and w.get("lead_sd"):
                if admit(Path(w["lead_sd"])):  # a folder outside the trial is never read
                    todo.append((Path(w["lead_sd"]), _key(owner, str(wid)), depth + 1))
                linked.add(_key(owner, str(wid)))
        for k, cand in _lead_dirs(folder, owner, depth, runs, linked):
            if admit(cand) and cand.resolve().is_dir():  # a folder outside the trial is never read
                todo.append((cand, k, depth + 1))
    return out


def _metric_files(archive: Path, folder: Path) -> list[Path]:
    """A folder's live `metrics.jsonl`, then the `metrics.jsonl` and `leftovers/metrics.jsonl` that `orchestrator end`
    moved into an `archive/*` run whose `run.json` names the folder's worktree (a root's own run as well as a lead's)."""
    files: list[Path] = [folder / "metrics.jsonl"]
    tree = folder.resolve().parent
    for run in sorted(archive.glob("*")):
        info = _json(run / "run.json")
        if isinstance(info, dict) and info.get("worktree") and Path(str(info["worktree"])).resolve() == tree:
            files += [run / "metrics.jsonl", run / "leftovers" / "metrics.jsonl"]
    return files


def _stops(folders: list[tuple[Path, str | None, int]], archive: Path | None = None) -> list[dict[str, Any]]:
    """Every stop record of the folders and of their ended runs in `archive` (default the first folder's `runs`), each
    with `_key` (its node id) and `_at` (the index of the folder it belongs to)."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()  # a record held by the live file and an archive counts once
    runs = archive if archive is not None else folders[0][0] / "runs"
    for at, (folder, owner, _) in enumerate(folders):
        for path in _metric_files(runs, folder):
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and e.get("ev") == "stop" and e.get("agent_id") and e.get("transcript"):
                    key = (_key(owner, str(e["agent_id"])), json.dumps(e, sort_keys=True))
                    if key not in seen:
                        seen.add(key)
                        out.append({**e, "_key": key[0], "_at": at})
    return out


def _is_sub(p: Path) -> bool:
    return p.parent.name == "subagents" and p.name.startswith("agent-")


def _session_file(p: Path) -> Path:
    """The session transcript a stop record's file belongs to."""
    return p.parent.parent.with_suffix(".jsonl") if _is_sub(p) else p


def _sub_id(p: Path, agent_id: str) -> str:
    meta = _json(p.with_name(p.stem + ".meta.json"))
    return str(meta.get("toolUseId") or agent_id) if isinstance(meta, dict) else agent_id


def _latest(stops: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    best: dict[str, dict[str, Any]] = {}
    for e in stops:
        k = str(e["_key"])
        if k not in best or int(e["t"] or 0) >= int(best[k]["t"] or 0):
            best[k] = e
    return best


def transcript_paths(run_dir: Path, archive: Path | None = None, scope: str = "",
                     claimed: set[str] | None = None) -> dict[str, Path]:
    """Node id to the transcript file its newest stop record names: a fleet worker's id (with the `scope` prefix of its
    run folder, as `collect_run`), or a subagent file's `toolUseId`. `archive` holds the ended runs (default
    `run_dir/runs`); `claimed` the folders earlier run folders own, as `_folders`."""
    folders = _folders(run_dir, archive, claimed)
    if not folders:  # an earlier run folder owns this one
        return {}
    wids = {n.id for n in _fleet_nodes(folders, archive)}
    out: dict[str, Path] = {}
    for aid, e in _latest(_stops(folders, archive)).items():
        p = Path(str(e["transcript"]))
        if aid in wids:
            out[scope + aid] = p
        elif _is_sub(p):
            out[_sub_id(p, str(e["agent_id"]))] = p
    return out


def _reports(folders: list[tuple[Path, str | None, int]]) -> dict[str, tuple[dict[str, Any], Path, list[str]]]:
    """Per worker id: its newest report, the folder it lives in, and every report label."""
    newest: dict[str, tuple[float, dict[str, Any], Path]] = {}
    labels: dict[str, list[str]] = {}
    for folder, owner, _ in folders:
        for p in sorted((folder / "fleet" / "reports").glob("*.json")):
            rep = _json(p)
            if not isinstance(rep, dict) or not rep.get("id"):
                continue
            wid = _key(owner, str(rep["id"]))
            labels.setdefault(wid, []).append(str(rep.get("label") or ""))
            when = p.stat().st_mtime
            if wid not in newest or when >= newest[wid][0]:
                newest[wid] = (when, rep, folder)
    return {k: (v[1], v[2], labels[k]) for k, v in newest.items()}


def _status(w: dict[str, Any], rep: dict[str, Any] | None) -> str:
    st = str((rep or {}).get("status") or "")
    if st in _DONE:
        return "done"
    if st in _FAILED:
        return "failed"
    if w.get("dead"):
        return "crashed"
    return "stopped" if w.get("state") == "stopped" else "unknown"


def _retry(labels: list[str], brief: str, w: dict[str, Any]) -> str | None:
    """The retry kind a worker's labels, brief and record show, or None."""
    text = " ".join(labels)
    if w.get("escalated_from"):
        return "escalate"
    if re.search(r"FR\d+", text):
        return "rework"
    if re.search(r"re-?review", text, re.I):
        return "rereview"
    return "rerun" if "repeat of" in brief else None


def _fleet_nodes(folders: list[tuple[Path, str | None, int]], archive: Path | None = None) -> list[NodeRecord]:
    """One node per worker a `fleet.json` lists, plus one per worker only a report or a fleet stop record names (the run
    ended and `fleet off` removed `fleet.json`): role and status from its report, `sent` and the brief unknown."""
    reports = _reports(folders)
    latest = _latest(_stops(folders, archive))
    stopped = {k: int(e["t"]) for k, e in latest.items() if isinstance(e.get("t"), int)}
    rows: list[tuple[int, str, dict[str, Any], str | None, int, Path]] = []
    for folder, owner, depth in folders:
        data = _json(folder / "fleet.json")
        for wid, w in ((data or {}).get("workers") or {}).items() if isinstance(data, dict) else []:
            if isinstance(w, dict):
                rows.append((int(w.get("sent") or 0), _key(owner, str(wid)), w, owner, depth, folder))
    have = {r[1] for r in rows}
    place = {f: (o, d) for f, o, d in folders}
    named = {k: rf for k, (_, rf, _) in reports.items()}  # worker id -> the folder its report lives in
    for k, e in latest.items():
        if str(e.get("type") or "").startswith("fleet:"):  # written by hooks/capture-worker-stop for a fleet worker
            named.setdefault(k, folders[int(e["_at"])][0])
    for k, folder in named.items():
        if k not in have:
            got = reports.get(k)
            role = got[0].get("role") if got else None
            if (latest.get(k) or {}).get("type") == "fleet:lead":  # fleet_lead.py starts a lead with agent `lead`
                role = "lead"
            owner, depth = place[folder]
            rows.append((0, k, {"role": str(role)} if role else {}, owner, depth, folder))
    nodes: list[NodeRecord] = []
    prev: str | None = None  # the worker sent before this one
    for _, wid, w, owner, depth, folder in sorted(rows, key=lambda r: r[0]):
        rep, rfolder, rlabels = reports.get(wid, (None, folder, []))
        lead = w.get("role") == "lead"
        brief = w.get("brief") or (str(Path(w["lead_sd"]) / "briefs" / "lead.md") if lead and w.get("lead_sd") else None)
        text = ""
        if brief:
            try:
                text = Path(brief).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
        labels = [str(w.get(k) or "") for k in ("task", "last_task")] + rlabels
        kind = None if lead else _retry(labels, text, w)
        nodes.append(NodeRecord(
            wid, owner, depth, str(w.get("role") or "implementer"), "lead" if lead else "fleet", w.get("model"),
            handoff_in_chars=_chars(brief, folder), reply_chars=_chars((rep or {}).get("report"), rfolder),
            sent=int(w["sent"]) if w.get("sent") else None, stopped=stopped.get(wid),
            collected=int(w["collected"]) if w.get("collected") else None, status=_status(w, rep),
            retry_of=prev if kind else None, retry_kind=kind))
        if not lead:
            prev = wid
    return nodes


def collect_run(run_dir: Path, archive: Path | None = None,
                scope: str = "", claimed: set[str] | None = None) -> tuple[list[NodeRecord], dict[str, Call]]:
    """Nodes of the run folder tree and the calls of every session its stop records name, each session read once.
    `archive` holds the ended runs whose `run.json` may name a folder of the tree (default `run_dir/runs`). `scope`
    prefixes every fleet worker id (`r2:W1`, `r2:W1/W3`) on its node, parent and retry links and calls. `claimed`
    holds the folders earlier run folders of the trial own, as `_folders`: none of them is read."""
    folders = _folders(run_dir, archive, claimed)
    if not folders:  # an earlier run folder owns this one
        return [], {}
    nodes = _fleet_nodes(folders, archive)
    fleet = {n.id: n for n in nodes}
    calls: dict[str, Call] = {}
    owner_of: dict[Path, str] = {}  # session file -> fleet node id
    sessions: list[Path] = []
    stops = _stops(folders, archive)
    for aid, e in _latest(stops).items():
        p = Path(str(e["transcript"]))
        if aid in fleet and not _is_sub(p):
            owner_of[p] = aid
    for e in stops:
        s = _session_file(Path(str(e["transcript"])))
        if s not in sessions:
            sessions.append(s)
    have = set(fleet)
    for s in sessions:
        got, got_calls = bench_session.collect_session(s)
        root, kids = got[0], got[1:]
        owner = fleet.get(owner_of.get(s, ""))
        if owner is None:
            added = [n for n in got if n.id not in have]
            nodes.extend(added)
            have.update(n.id for n in added)
            calls.update(got_calls)
            continue
        if owner.model is None:
            owner.model = root.model
        for n in kids:
            if n.id in have:
                continue
            if n.parent == root.id:
                n.parent = owner.id
            n.depth += owner.depth
            nodes.append(n)
            have.add(n.id)
        for mid, c in got_calls.items():
            calls[mid] = Call(owner.id, c.seq, c.usage) if c.node == root.id else c
    if not scope:
        return nodes, calls
    ren = {k: scope + k for k in fleet}  # worker ids of independent run folders repeat: scope them
    for n in nodes:
        n.id = ren.get(n.id, n.id)
        n.parent = ren.get(n.parent, n.parent) if n.parent is not None else None
        n.retry_of = ren.get(n.retry_of, n.retry_of) if n.retry_of is not None else None
    return nodes, {mid: Call(ren.get(c.node, c.node), c.seq, c.usage) for mid, c in calls.items()}
