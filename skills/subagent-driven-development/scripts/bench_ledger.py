"""Ledger and transcript collector: reads a run folder's fleet.json files, reports, briefs and stop records into nodes
(parents through `lead_sd`, retries, comm sizes, statuses) and reads each named session transcript once. Stdlib only."""
# Complexity notation:
#   w = fleet workers of the run tree, m = stop records, r = report files, L = lines of all transcripts read
from __future__ import annotations  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import subprocess  # O(1)

import bench_session  # O(1)
from bench_record import Call, NodeRecord  # O(1)

_DONE = ("DONE", "DONE_WITH_CONCERNS", "APPROVED", "CHANGES_REQUESTED")  # O(1)
_FAILED = ("BLOCKED", "NEEDS_CONTEXT", "NEEDS_DECISION")  # O(1)


def _json(path: Path) -> Any:  # noqa: ANN401  # O(file)
    try:  # O(1)
        return json.loads(path.read_text(encoding="utf-8"))  # O(file)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)


def _chars(path: str | Path | None, base: Path) -> int | None:  # O(file)
    """The characters of a file named by a record (relative names resolve against `base`), None when unreadable."""
    if not path:  # O(1)
        return None  # O(1)
    p = Path(path)  # O(1)
    try:  # O(1)
        return len((p if p.is_absolute() else base / p).read_text(encoding="utf-8", errors="replace"))  # O(file)
    except OSError:  # O(1)
        return None  # O(1)


def _key(owner: str | None, wid: str) -> str:  # O(1)
    """Node id of a worker id read from the folder a lead `owner` owns: `<lead's node id>/<worker id>`, bare at top level."""
    return f"{owner}/{wid}" if owner else wid  # O(1)


def _cwd(transcript: Path) -> Path | None:  # O(file)
    """The working directory the first row of a session transcript that records one names, None without one."""
    try:  # O(1)
        with transcript.open(encoding="utf-8", errors="replace") as f:  # O(1)
            for line in f:  # O(file)
                try:  # O(1)
                    e = json.loads(line)  # O(line)
                except ValueError:  # O(1)
                    continue  # O(1)
                if isinstance(e, dict) and isinstance(e.get("cwd"), str) and e["cwd"]:  # O(1)
                    return Path(e["cwd"])  # O(1)
    except OSError:  # O(1)
        return None  # O(1)
    return None  # O(1)


def _trees(work: Path) -> list[Path]:  # O(git)
    """`work` and every tree `git worktree list --porcelain` names for its repository, resolved."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}  # O(env)
    try:  # O(1)
        r = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=work, env=env, capture_output=True, text=True,  # O(git)
                           timeout=60)  # O(1)
        listed = r.stdout.splitlines() if r.returncode == 0 else []  # O(w)
    except (OSError, subprocess.SubprocessError):  # O(1)
        listed = []  # O(1)
    return [work.resolve()] + [Path(x[len("worktree "):]).resolve() for x in listed if x.startswith("worktree ")]  # O(w)


def _inside(where: Path, roots: list[Path]) -> bool:  # O(roots * depth)
    """True when the tree of the resolved run folder `where` (its parent when the folder is a `.superlite`) lies in one
    of `roots` and the path below every root it lies in holds no `.superlite` component (a test or mutation tree)."""
    tree = where.parent if where.name == ".superlite" else where  # O(1)
    rels = [tree.relative_to(t).parts for t in roots if tree.is_relative_to(t)]  # O(roots * depth)
    return bool(rels) and not any(".superlite" in p for p in rels)  # O(roots * depth)


def _lead_dirs(folder: Path, owner: str | None, depth: int, runs: Path, linked: set[str]) -> list[tuple[str, Path]]:  # O(r + m)
    """(node id, `<cwd>/.superlite`) of each lead of `folder` no `fleet.json` links (ids in `linked` are): a lead is a
    `fleet:lead` stop record or a report with role `lead`, its folder the `cwd` the rows of the transcript its newest
    stop record names hold (no file superlite writes names a lead's run folder once `fleet off` removed `fleet.json`)."""
    here = [(folder, owner, depth)]  # O(1)
    latest = _latest(_stops(here, runs))  # O(m)
    leads = {k for k, e in latest.items() if e.get("type") == "fleet:lead"}  # O(m)
    leads |= {k for k, (rep, _, _) in _reports(here).items() if rep.get("role") == "lead"}  # O(r)
    out: list[tuple[str, Path]] = []  # O(1)
    for k in sorted(leads - linked):  # O(leads log leads)
        p = Path(str(latest[k]["transcript"])) if k in latest else None  # O(1)
        cwd = _cwd(p) if p is not None and not _is_sub(p) else None  # O(file)
        if cwd is not None:  # O(1)
            out.append((k, cwd / ".superlite"))  # O(1)
    return out  # O(leads)


def _folders(run_dir: Path, archive: Path | None = None,  # O(w + r + m)
             claimed: set[str] | None = None) -> list[tuple[Path, str | None, int]]:  # O(1)
    """Every run folder of the tree as (folder, lead id that owns it, depth of its workers): a lead's `lead_sd` is one;
    a lead no `fleet.json` links owns the `.superlite` of its transcript's `cwd` when that folder exists. Either route
    reads a folder only when, resolved through symlinks, it lies in the work folder (`run_dir`'s parent) or a tree
    `git worktree list` names for its repository, and not in a scratch tree (`_inside`). `archive` holds the ended
    runs (default `run_dir/runs`). `claimed` holds the resolved folders earlier run folder trees of the trial own:
    none of them is read, and each folder read here is added (one owner per folder across the trial)."""
    out: list[tuple[Path, str | None, int]] = []  # O(1)
    seen: set[str] = claimed if claimed is not None else set()  # O(1)
    todo: list[tuple[Path, str | None, int]] = [(run_dir, None, 1)]  # O(1)
    runs = archive if archive is not None else run_dir / "runs"  # O(1)
    work = run_dir.resolve().parent  # O(1)
    trees: list[Path] | None = None  # the trial's trees, read once on first need | O(1)

    def admit(cand: Path) -> bool:  # O(w * depth + git)
        """True when a lead's run folder `cand` lies in the trial (one check for both routes)."""
        nonlocal trees  # O(1)
        where = cand.resolve()  # O(depth)
        if trees is None and not where.is_relative_to(work):  # O(depth)
            trees = _trees(work)  # O(git)
        return _inside(where, [work] + (trees or []))  # O(w * depth)

    while todo:  # O(folders)
        folder, owner, depth = todo.pop(0)  # O(1)
        key = str(folder.resolve())  # O(1)
        if key in seen:  # O(1)
            continue  # O(1)
        seen.add(key)  # O(1)
        out.append((folder, owner, depth))  # O(1)
        data = _json(folder / "fleet.json")  # O(file)
        workers = data.get("workers") if isinstance(data, dict) else None  # O(1)
        linked: set[str] = set()  # O(1)
        for wid, w in (workers or {}).items():  # O(w)
            if isinstance(w, dict) and w.get("role") == "lead" and w.get("lead_sd"):  # O(1)
                if admit(Path(w["lead_sd"])):  # a folder outside the trial is never read | O(w * depth + git)
                    todo.append((Path(w["lead_sd"]), _key(owner, str(wid)), depth + 1))  # O(1)
                linked.add(_key(owner, str(wid)))  # O(1)
        for k, cand in _lead_dirs(folder, owner, depth, runs, linked):  # O(r + m)
            if admit(cand) and cand.resolve().is_dir():  # a folder outside the trial is never read | O(w * depth + git)
                todo.append((cand, k, depth + 1))  # O(1)
    return out  # O(1)


def _metric_files(archive: Path, folder: Path) -> list[Path]:  # O(runs)
    """A folder's live `metrics.jsonl`, then the `metrics.jsonl` and `leftovers/metrics.jsonl` that `orchestrator end`
    moved into an `archive/*` run whose `run.json` names the folder's worktree (a root's own run as well as a lead's)."""
    files: list[Path] = [folder / "metrics.jsonl"]  # O(1)
    tree = folder.resolve().parent  # O(1)
    for run in sorted(archive.glob("*")):  # O(runs)
        info = _json(run / "run.json")  # O(file)
        if isinstance(info, dict) and info.get("worktree") and Path(str(info["worktree"])).resolve() == tree:  # O(1)
            files += [run / "metrics.jsonl", run / "leftovers" / "metrics.jsonl"]  # O(1)
    return files  # O(runs)


def _stops(folders: list[tuple[Path, str | None, int]], archive: Path | None = None) -> list[dict[str, Any]]:  # O(m)
    """Every stop record of the folders and of their ended runs in `archive` (default the first folder's `runs`), each
    with `_key` (its node id) and `_at` (the index of the folder it belongs to)."""
    out: list[dict[str, Any]] = []  # O(1)
    seen: set[tuple[str, str]] = set()  # a record held by the live file and an archive counts once | O(1)
    runs = archive if archive is not None else folders[0][0] / "runs"  # O(1)
    for at, (folder, owner, _) in enumerate(folders):  # O(folders)
        for path in _metric_files(runs, folder):  # O(runs)
            try:  # O(1)
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()  # O(m)
            except OSError:  # O(1)
                continue  # O(1)
            for line in lines:  # O(m)
                try:  # O(1)
                    e = json.loads(line)  # O(line)
                except ValueError:  # O(1)
                    continue  # O(1)
                if isinstance(e, dict) and e.get("ev") == "stop" and e.get("agent_id") and e.get("transcript"):  # O(1)
                    key = (_key(owner, str(e["agent_id"])), json.dumps(e, sort_keys=True))  # O(line)
                    if key not in seen:  # O(1)
                        seen.add(key)  # O(1)
                        out.append({**e, "_key": key[0], "_at": at})  # O(1)
    return out  # O(m)


def _is_sub(p: Path) -> bool:  # O(1)
    return p.parent.name == "subagents" and p.name.startswith("agent-")  # O(1)


def _session_file(p: Path) -> Path:  # O(1)
    """The session transcript a stop record's file belongs to."""
    return p.parent.parent.with_suffix(".jsonl") if _is_sub(p) else p  # O(1)


def _sub_id(p: Path, agent_id: str) -> str:  # O(file)
    meta = _json(p.with_name(p.stem + ".meta.json"))  # O(file)
    return str(meta.get("toolUseId") or agent_id) if isinstance(meta, dict) else agent_id  # O(1)


def _latest(stops: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:  # O(m)
    best: dict[str, dict[str, Any]] = {}  # O(1)
    for e in stops:  # O(m)
        k = str(e["_key"])  # O(1)
        if k not in best or int(e["t"] or 0) >= int(best[k]["t"] or 0):  # O(1)
            best[k] = e  # O(1)
    return best  # O(m)


def transcript_paths(run_dir: Path, archive: Path | None = None, scope: str = "",  # O(w + r + m)
                     claimed: set[str] | None = None) -> dict[str, Path]:  # O(1)
    """Node id to the transcript file its newest stop record names: a fleet worker's id (with the `scope` prefix of its
    run folder, as `collect_run`), or a subagent file's `toolUseId`. `archive` holds the ended runs (default
    `run_dir/runs`); `claimed` the folders earlier run folders own, as `_folders`."""
    folders = _folders(run_dir, archive, claimed)  # O(w + r + m)
    if not folders:  # an earlier run folder owns this one | O(1)
        return {}  # O(1)
    wids = {n.id for n in _fleet_nodes(folders, archive)}  # O(w + r + m)
    out: dict[str, Path] = {}  # O(1)
    for aid, e in _latest(_stops(folders, archive)).items():  # O(m)
        p = Path(str(e["transcript"]))  # O(1)
        if aid in wids:  # O(1)
            out[scope + aid] = p  # O(1)
        elif _is_sub(p):  # O(1)
            out[_sub_id(p, str(e["agent_id"]))] = p  # O(file)
    return out  # O(m)


def _reports(folders: list[tuple[Path, str | None, int]]) -> dict[str, tuple[dict[str, Any], Path, list[str]]]:  # O(r)
    """Per worker id: its newest report, the folder it lives in, and every report label."""
    newest: dict[str, tuple[float, dict[str, Any], Path]] = {}  # O(1)
    labels: dict[str, list[str]] = {}  # O(1)
    for folder, owner, _ in folders:  # O(folders)
        for p in sorted((folder / "fleet" / "reports").glob("*.json")):  # O(r)
            rep = _json(p)  # O(file)
            if not isinstance(rep, dict) or not rep.get("id"):  # O(1)
                continue  # O(1)
            wid = _key(owner, str(rep["id"]))  # O(1)
            labels.setdefault(wid, []).append(str(rep.get("label") or ""))  # O(1)
            when = p.stat().st_mtime  # O(1)
            if wid not in newest or when >= newest[wid][0]:  # O(1)
                newest[wid] = (when, rep, folder)  # O(1)
    return {k: (v[1], v[2], labels[k]) for k, v in newest.items()}  # O(r)


def _status(w: dict[str, Any], rep: dict[str, Any] | None) -> str:  # O(1)
    st = str((rep or {}).get("status") or "")  # O(1)
    if st in _DONE:  # O(1)
        return "done"  # O(1)
    if st in _FAILED:  # O(1)
        return "failed"  # O(1)
    if w.get("dead"):  # O(1)
        return "crashed"  # O(1)
    return "stopped" if w.get("state") == "stopped" else "unknown"  # O(1)


def _retry(labels: list[str], brief: str, w: dict[str, Any]) -> str | None:  # O(len)
    """The retry kind a worker's labels, brief and record show, or None."""
    text = " ".join(labels)  # O(len)
    if w.get("escalated_from"):  # O(1)
        return "escalate"  # O(1)
    if re.search(r"FR\d+", text):  # O(len)
        return "rework"  # O(len)
    if re.search(r"re-?review", text, re.I):  # O(len)
        return "rereview"  # O(len)
    return "rerun" if "repeat of" in brief else None  # O(len)


def _fleet_nodes(folders: list[tuple[Path, str | None, int]], archive: Path | None = None) -> list[NodeRecord]:  # O(w + r + m)
    """One node per worker a `fleet.json` lists, plus one per worker only a report or a fleet stop record names (the run
    ended and `fleet off` removed `fleet.json`): role and status from its report, `sent` and the brief unknown."""
    reports = _reports(folders)  # O(r)
    latest = _latest(_stops(folders, archive))  # O(m)
    stopped = {k: int(e["t"]) for k, e in latest.items() if isinstance(e.get("t"), int)}  # O(m)
    rows: list[tuple[int, str, dict[str, Any], str | None, int, Path]] = []  # O(1)
    for folder, owner, depth in folders:  # O(folders)
        data = _json(folder / "fleet.json")  # O(file)
        for wid, w in ((data or {}).get("workers") or {}).items() if isinstance(data, dict) else []:  # O(w)
            if isinstance(w, dict):  # O(1)
                rows.append((int(w.get("sent") or 0), _key(owner, str(wid)), w, owner, depth, folder))  # O(1)
    have = {r[1] for r in rows}  # O(w)
    place = {f: (o, d) for f, o, d in folders}  # O(folders)
    named = {k: rf for k, (_, rf, _) in reports.items()}  # worker id -> the folder its report lives in | O(r)
    for k, e in latest.items():  # O(m)
        if str(e.get("type") or "").startswith("fleet:"):  # written by hooks/capture-worker-stop for a fleet worker | O(1)
            named.setdefault(k, folders[int(e["_at"])][0])  # O(1)
    for k, folder in named.items():  # O(r + m)
        if k not in have:  # O(1)
            got = reports.get(k)  # O(1)
            role = got[0].get("role") if got else None  # O(1)
            if (latest.get(k) or {}).get("type") == "fleet:lead":  # fleet_lead.py starts a lead with agent `lead` | O(1)
                role = "lead"  # O(1)
            owner, depth = place[folder]  # O(1)
            rows.append((0, k, {"role": str(role)} if role else {}, owner, depth, folder))  # O(1)
    nodes: list[NodeRecord] = []  # O(1)
    prev: str | None = None  # the worker sent before this one | O(1)
    for _, wid, w, owner, depth, folder in sorted(rows, key=lambda r: r[0]):  # O(w log w)
        rep, rfolder, rlabels = reports.get(wid, (None, folder, []))  # O(1)
        lead = w.get("role") == "lead"  # O(1)
        brief = w.get("brief") or (str(Path(w["lead_sd"]) / "briefs" / "lead.md") if lead and w.get("lead_sd") else None)  # O(1)
        text = ""  # O(1)
        if brief:  # O(1)
            try:  # O(1)
                text = Path(brief).read_text(encoding="utf-8", errors="replace")  # O(file)
            except OSError:  # O(1)
                text = ""  # O(1)
        labels = [str(w.get(k) or "") for k in ("task", "last_task")] + rlabels  # O(1)
        kind = None if lead else _retry(labels, text, w)  # O(len)
        nodes.append(NodeRecord(  # O(1)
            wid, owner, depth, str(w.get("role") or "implementer"), "lead" if lead else "fleet", w.get("model"),
            handoff_in_chars=_chars(brief, folder), reply_chars=_chars((rep or {}).get("report"), rfolder),
            sent=int(w["sent"]) if w.get("sent") else None, stopped=stopped.get(wid),
            collected=int(w["collected"]) if w.get("collected") else None, status=_status(w, rep),
            retry_of=prev if kind else None, retry_kind=kind))
        if not lead:  # O(1)
            prev = wid  # O(1)
    return nodes  # O(w)


def collect_run(run_dir: Path, archive: Path | None = None,  # O(w + r + L)
                scope: str = "", claimed: set[str] | None = None) -> tuple[list[NodeRecord], dict[str, Call]]:  # O(1)
    """Nodes of the run folder tree and the calls of every session its stop records name, each session read once.
    `archive` holds the ended runs whose `run.json` may name a folder of the tree (default `run_dir/runs`). `scope`
    prefixes every fleet worker id (`r2:W1`, `r2:W1/W3`) on its node, parent and retry links and calls. `claimed`
    holds the folders earlier run folders of the trial own, as `_folders`: none of them is read."""
    folders = _folders(run_dir, archive, claimed)  # O(w + r + m)
    if not folders:  # an earlier run folder owns this one | O(1)
        return [], {}  # O(1)
    nodes = _fleet_nodes(folders, archive)  # O(w + r + m)
    fleet = {n.id: n for n in nodes}  # O(w)
    calls: dict[str, Call] = {}  # O(1)
    owner_of: dict[Path, str] = {}  # session file -> fleet node id | O(1)
    sessions: list[Path] = []  # O(1)
    stops = _stops(folders, archive)  # O(m)
    for aid, e in _latest(stops).items():  # O(m)
        p = Path(str(e["transcript"]))  # O(1)
        if aid in fleet and not _is_sub(p):  # O(1)
            owner_of[p] = aid  # O(1)
    for e in stops:  # O(m)
        s = _session_file(Path(str(e["transcript"])))  # O(1)
        if s not in sessions:  # O(sessions)
            sessions.append(s)  # O(1)
    have = set(fleet)  # O(1)
    for s in sessions:  # O(sessions)
        got, got_calls = bench_session.collect_session(s)  # O(L)
        root, kids = got[0], got[1:]  # O(1)
        owner = fleet.get(owner_of.get(s, ""))  # O(1)
        if owner is None:  # O(1)
            added = [n for n in got if n.id not in have]  # O(n)
            nodes.extend(added)  # O(n)
            have.update(n.id for n in added)  # O(n)
            calls.update(got_calls)  # O(c)
            continue  # O(1)
        if owner.model is None:  # O(1)
            owner.model = root.model  # O(1)
        for n in kids:  # O(n)
            if n.id in have:  # O(1)
                continue  # O(1)
            if n.parent == root.id:  # O(1)
                n.parent = owner.id  # O(1)
            n.depth += owner.depth  # O(1)
            nodes.append(n)  # O(1)
            have.add(n.id)  # O(1)
        for mid, c in got_calls.items():  # O(c)
            calls[mid] = Call(owner.id, c.seq, c.usage) if c.node == root.id else c  # O(1)
    if not scope:  # O(1)
        return nodes, calls  # O(1)
    ren = {k: scope + k for k in fleet}  # worker ids of independent run folders repeat: scope them | O(w)
    for n in nodes:  # O(n)
        n.id = ren.get(n.id, n.id)  # O(1)
        n.parent = ren.get(n.parent, n.parent) if n.parent is not None else None  # O(1)
        n.retry_of = ren.get(n.retry_of, n.retry_of) if n.retry_of is not None else None  # O(1)
    return nodes, {mid: Call(ren.get(c.node, c.node), c.seq, c.usage) for mid, c in calls.items()}  # O(c)
