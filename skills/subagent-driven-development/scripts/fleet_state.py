#!/usr/bin/env python3
"""The run's fleet state: on/off, accounts, workspace and workers.

With a session id the fleet file lives in a session folder `~/.superlite/fleets/<name>/fleet.json` and each run it serves holds
`<run>/.superlite/fleet.json` as a symlink to it (#786); `path` returns the file the link names, so `load`, `save` and `locked` follow it.
`remember` stores per session, in `~/.superlite/sessions/<sid>.fleet`, the folder that holds the session's fleet; `session_fleet` reads it
back; `follow` links a further run to it (first moving a fleet kept as a plain file in a run into the session folder); `home` still
follows the `moved_to` an old run left; the pointer stays on the first fleet of the session that is on (#1464), `set_off` hands it on; each worker record keeps the `state_dir` its stop hook writes to."""

# Complexity notation:
# w = workers in the fleet, p = panes of a tab, a = agents herdr lists
from __future__ import annotations  # O(1)
import contextlib  # O(1)
import fcntl  # O(1)
import hashlib  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import shutil  # O(1)
import tempfile  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

import history  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Callable, Container, Generator, Iterable, Mapping, Sequence  # O(1)

MAX_PANES = 4  # O(1) a tab holds at most this many worker panes
MIN_ROWS = 20  # O(1) a pane never splits down below this many rows


def default() -> dict[str, Any]:  # O(1)
    return {"on": False, "workers": {}, "next": 1, "accounts": [], "workspace_id": None, "root_pane": None, "label": ""}  # O(1)


def path(sd: str | Path) -> Path:  # O(1)
    """The fleet file of the run `sd`: the file its `fleet.json` link names, else `sd/fleet.json`."""
    p = Path(sd) / "fleet.json"  # O(1)
    if p.is_symlink():  # O(1)
        with contextlib.suppress(OSError):  # O(1)
            t = Path(os.readlink(p))  # O(1)
            return t if t.is_absolute() else p.parent / t  # O(1)
    return p  # O(1)


def link(sd: str | Path, home: str | Path) -> None:  # O(1)
    """Make `sd/fleet.json` an absolute symlink to `home/fleet.json` (a temp link, then an atomic replace)."""
    d = Path(sd)  # O(1)
    tmp = d / f"fleet.json.{os.getpid()}.lnk"  # O(1)
    try:  # O(1)
        tmp.unlink(missing_ok=True)  # O(1)
        os.symlink(str(Path(home).resolve() / "fleet.json"), tmp)  # O(1)
        os.replace(tmp, d / "fleet.json")  # O(1)
    except BaseException:  # O(1)
        with contextlib.suppress(OSError):  # O(1)
            tmp.unlink(missing_ok=True)  # O(1)
        raise  # O(1)


def _fleets() -> Path:  # O(1)
    import state  # O(1)
    return state.home() / "fleets"  # O(1)


def _is_home(d: Path) -> bool:  # O(1)
    """Whether the resolved folder `d` is a session folder under `~/.superlite/fleets`."""
    return d.parent == _fleets().resolve()  # O(1)


def new_home(sid: str) -> Path:  # O(n) n = folders of the session
    """The session folder for a new fleet: `<sid>`, else `<sid>-2`, ... while the earlier one holds a fleet that is on."""
    n = 1  # O(1)
    while True:  # O(n) iterations
        d = _fleets() / (sid if n == 1 else f"{sid}-{n}")  # O(1)
        if not is_on(d):  # O(w)
            return d  # O(1)
        n += 1  # O(1)


def prune(keep: Iterable[str | Path] = ()) -> None:  # O(f) f = files under the fleet folders
    """Drop the session folders whose newest file is older than `state.PRUNE_S`, never one of `keep`."""
    import state  # O(1)
    import time  # O(1)
    now = time.time()  # O(1)
    held = {Path(k).resolve() for k in keep}  # O(k)
    try:  # O(1)
        folders = list(_fleets().iterdir())  # O(f)
    except OSError:  # O(1)
        return  # O(1)
    for d in folders:  # O(f)
        try:  # O(1)
            if not d.is_dir() or d.resolve() in held:  # O(1)
                continue  # O(1)
            newest = max(f.stat().st_mtime for f in (d, *d.rglob("*")))  # O(f)
            if now - newest > state.PRUNE_S:  # O(1)
                shutil.rmtree(d, ignore_errors=True)  # O(f)
        except OSError:  # O(1)
            continue  # O(1)


def load(sd: str | Path) -> dict[str, Any]:  # O(w)
    p = path(sd)  # O(1)
    if not p.exists():  # O(1)
        return default()  # O(1)
    try:  # O(1)
        data = json.loads(p.read_text(encoding="utf-8"))  # O(w)
    except (OSError, json.JSONDecodeError):  # O(1)
        return default()  # O(1)
    return {**default(), **data} if isinstance(data, dict) else default()  # O(w)


@contextlib.contextmanager  # O(1)
def locked(sd: str | Path) -> Generator[None]:  # O(1) plus wait for the lock
    """Lock the fleet file `path(sd)`; when the file became a link while waiting, lock the file it names (at most 5 tries)."""
    for i in range(5):  # O(1) iterations (5)
        p = path(sd)  # O(1)
        p.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        with open(p.with_name(p.name + ".lock"), "a") as lf:  # O(1)
            fcntl.flock(lf, fcntl.LOCK_EX)  # O(1) blocks until free
            if i == 4 or path(sd) == p:  # O(1)
                yield  # O(1)
                return  # O(1)


@contextlib.contextmanager  # O(1)
def claim(sid: str) -> Generator[bool]:  # O(1) plus wait for the lock
    """Hold the session's claim lock: one run at a time picks the session's folder and turns fleet on. Order: claim, then locked(sd).

    Yields False when the lock cannot be taken (a read-only home): the caller then moves no fleet into a session folder."""
    import state  # O(1)
    p = state.home() / "sessions" / f"{sid}.fleet.lock"  # O(1)
    lf = None  # O(1)
    try:  # O(1)
        p.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        lf = open(p, "a")  # O(1)
        os.utime(p)  # O(1)
        fcntl.flock(lf, fcntl.LOCK_EX)  # O(1) blocks until free
        held = True  # O(1)
    except OSError:  # O(1)
        held = False  # O(1)
    try:  # O(1)
        yield held  # O(1)
    finally:  # O(1)
        if lf is not None:  # O(1)
            lf.close()  # O(1) releases the lock


class Gone(KeyError):  # O(1)
    """A worker record that vanished from the fleet file."""

    def __init__(self, wid: str, file: str | Path) -> None:  # O(1)
        super().__init__(wid)  # O(1)
        self.wid = wid  # O(1)
        self.file = Path(file)  # O(1)

    def __str__(self) -> str:  # O(1)
        return f"{self.wid} has no record in {self.file} any more"  # O(1)


def save(sd: str | Path, data: dict[str, Any]) -> None:  # O(w), atomic
    p = path(sd)  # O(1)
    p.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=p.name + ".", suffix=".tmp")  # O(1) unique temp file
    try:  # O(1)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:  # O(1)
            fh.write(json.dumps(data, indent=2) + "\n")  # O(w)
        os.replace(tmp, p)  # O(1) atomic rename
    except BaseException:  # O(1)
        with contextlib.suppress(OSError):  # O(1)
            os.unlink(tmp)  # O(1)
        raise  # O(1)


def is_on(sd: str | Path) -> bool:  # O(w)
    return bool(load(sd).get("on"))  # O(w)


def owner() -> dict[str, Any]:  # O(1)
    """Who turns fleet on: this session's id and the Claude process id; a part that is unknown is left out."""
    import state  # O(1)
    out: dict[str, Any] = {}  # O(1)
    sid = state.session_id()  # O(1)
    if sid is not None:  # O(1)
        out["owner_session"] = sid  # O(1)
    pid = os.environ.get("CLAUDE_PID", "")  # O(1)
    if re.fullmatch(r"[0-9]+", pid):  # O(1)
        out["owner_pid"] = int(pid)  # O(1)
    return out  # O(1)


def pointer_path(sid: str) -> Path:  # O(1)
    import state  # O(1)
    return state.home() / "sessions" / f"{sid}.fleet"  # O(1)


def remember(sd: str | Path, sid: str | None = None) -> Path | None:  # O(1)
    """Record that the session's fleet lives in the folder holding `sd`'s fleet file; None without a session id or when the write fails."""
    if sid is None:  # O(1)
        import state  # O(1)
        sid = state.session_id()  # O(1)
    if sid is None:  # O(1)
        return None  # O(1)
    p = pointer_path(sid)  # O(1)
    try:  # O(1)
        p.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        p.write_text(str(path(sd).parent.resolve()) + "\n", encoding="utf-8")  # O(1)
    except OSError:  # O(1)
        return None  # O(1)
    return p  # O(1)


def _owned(d: str | Path, sid: str) -> bool:  # O(w)
    owned: bool = bool(d) and path(d).exists() and is_on(d) and load(d).get("owner_session") == sid  # O(w)
    return owned  # O(1)


def session_fleet(sid: str | None = None) -> Path | None:  # O(w)
    """The folder holding the session's fleet: the remembered one, when its fleet is on and the session owns it."""
    if sid is None:  # O(1)
        import state  # O(1)
        sid = state.session_id()  # O(1)
    if sid is None:  # O(1)
        return None  # O(1)
    try:  # O(1)
        d = Path(pointer_path(sid).read_text(encoding="utf-8").splitlines()[0])  # O(1)
        return d if _owned(d, sid) else None  # O(w)
    except (OSError, IndexError, UnicodeError):  # O(1)
        return None  # O(1)


def session_fleets(sid: str) -> list[Path]:  # O(n * w)
    """The session's fleets that are on and that it owns, lowest folder number first; [] when they cannot be listed."""
    name = re.compile(re.escape(sid) + r"(?:-(\d+))?")  # O(1)
    try:  # O(1)
        found = [(int(m.group(1) or 1), d) for d in _fleets().iterdir() if (m := name.fullmatch(d.name))]  # O(n)
        return [d for _, d in sorted(found) if _owned(d, sid)]  # O(n * w)
    except OSError:  # O(1)
        return []  # O(1)


def _point(sd: str | Path, sid: str) -> None:  # O(w)
    """Point the session at the fleet of `sd` unless the pointer names another fleet of the session that is on (#1464)."""
    first = session_fleet(sid)  # O(w)
    if first is None or path(first).parent.resolve() == path(sd).parent.resolve():  # O(1)
        remember(sd, sid)  # O(1)


def _hand_over(sid: str) -> None:  # O(n * w)
    """After an off: when the session's pointer names no fleet that is on, name its next one (lowest folder number); never raises."""
    try:  # O(1)
        with claim(sid):  # O(1)
            if session_fleet(sid) is not None:  # O(w)
                return  # O(1)
            for d in session_fleets(sid)[:1]:  # O(n * w)
                remember(d, sid)  # O(1)
    except OSError:  # O(1)
        return  # O(1)


def home(sd: str | Path) -> Path:  # O(w)
    """`sd`, or the folder its fleet moved to (at most 5 hops)."""
    d = Path(sd)  # O(1)
    for _ in range(5):  # O(1) iterations (5)
        data = load(d)  # O(w)
        nxt = data.get("moved_to")  # O(1)
        if data.get("on") or not nxt:  # O(1)
            break  # O(1)
        d = Path(nxt)  # O(1)
    return d  # O(1)


def _blocked(src: str | Path, sd: str | Path) -> bool:  # O(w)
    return any(w.get("role") == "lead" and w.get("state") != "stopped" for w in load(src)["workers"].values())  # O(w)


def _adopt(sd: str | Path, sid: str, check: Callable[[], object] | None = None, claimed: bool = False) -> Path | None:  # O(w)
    """Move the plain fleet file of the run `sd` into a new session folder and link the run to it; the folder, or None on a failure (the run keeps its file)."""
    with contextlib.nullcontext(True) if claimed else claim(sid) as held:  # O(1)
        return _adopt_held(sd, sid, check) if held else None  # O(w)


def _adopt_held(sd: str | Path, sid: str, check: Callable[[], object] | None) -> Path | None:  # O(w)
    h = new_home(sid).resolve()  # O(n)
    with locked(sd):  # O(1)
        if check is not None and not check():  # O(w)
            return None  # O(1)
        data = load(sd)  # O(w)
        for w in data["workers"].values():  # O(w)
            w.setdefault("state_dir", str(Path(sd).resolve()))  # O(1)
        try:  # O(1)
            save(h, data)  # O(w)
            link(sd, h)  # O(1)
        except OSError:  # O(1)
            with contextlib.suppress(OSError):  # O(1)
                (h / "fleet.json").unlink(missing_ok=True)  # O(1)
            return None  # O(1)
    return h  # O(1)


def follow(sd: str | Path, sid: str | None = None, fallback: str | Path | None = None, named: bool = False) -> dict[str, Any] | None:  # O(w)
    """Link the run `sd` to the session's fleet; {"from", "to", "home", "workers", "line"} when something changed, else None.

    A fleet still kept as a plain file in a run folder moves into the session folder first. A folder without run state is a target only when named (`fleet on`)."""
    if sid is None:  # O(1)
        import state  # O(1)
        sid = state.session_id()  # O(1)
    if sid is None:  # O(1)
        return None  # O(1)
    src = session_fleet(sid)  # O(w)
    if fallback is not None and (src is None or _blocked(src, sd)) and _owned(Path(fallback), sid):  # O(w)
        src = Path(fallback)  # O(1)
    target = Path(sd).resolve()  # O(1)
    if not named:  # O(1)
        import state  # O(1)
        if not state.holds_run_state(target):  # O(1)
            return None  # O(1)
    if src is None:  # O(1)
        return None  # O(1)
    run = path(src).parent.resolve()  # O(1) the folder holding the fleet file
    plain = not _is_home(run)  # O(1)
    if _blocked(src, sd) or (is_on(target) and not (plain and run == target)):  # O(w)
        return None  # O(w)
    held, origin, lines = run, str(run), []  # O(1)
    if plain:  # O(1)
        held = _adopt(run, sid, lambda: _owned(run, sid) and not _blocked(run, run) and not _is_home(path(run).parent.resolve()))  # O(w)
        if held is None:  # O(1)
            return None  # O(1)
        lines.append(f"fleet: this session's fleet moved from {run} to {held} ({_count(held)} workers)")  # O(w)
        _point(held, sid)  # O(w)
    if not (plain and run == target):  # O(1)
        first, second = sorted([target, held], key=str)  # O(1)
        try:  # O(1)
            with locked(first), (locked(second) if first != second else contextlib.nullcontext()):  # O(1)
                if is_on(target):  # O(w)
                    return _result(origin, target, held, lines) if lines else None  # O(w)
                link(target, held)  # O(1)
        except OSError:  # O(1)
            return _result(origin, target, held, lines) if lines else None  # O(w)
        lines.append(f"fleet: this session's fleet in {held} now also serves {target} ({_count(held)} workers)")  # O(w)
        _point(held, sid)  # O(w)
    return _result(origin, target, held, lines)  # O(w)


def _count(h: str | Path) -> int:  # O(w)
    return sum(1 for w in load(h)["workers"].values() if w.get("state") != "stopped")  # O(w)


def _result(origin: str, target: Path, held: Path, lines: list[str]) -> dict[str, Any]:  # O(w)
    return {"from": origin, "to": str(target), "home": str(held), "workers": _count(held), "line": "\n".join(lines)}  # O(w)


def set_on(sd: str | Path, label: str, accounts: Iterable[str], backend: str = "herdr") -> dict[str, Any]:  # O(w)
    import state  # O(1)
    sid = state.session_id()  # O(1)
    with claim(sid) if sid is not None else contextlib.nullcontext() as held:  # O(1)
        if held and not((Path(sd) / "fleet.json").is_symlink() and path(sd).exists()):  # O(1)
            assert sid is not None  # held is truthy only after claim(sid)  # O(1)
            _adopt(sd, sid, claimed=True)  # O(w) a run without a live linked fleet gets one in its session folder
        with locked(sd):  # O(1)
            data = load(sd)  # O(w)
            data.update({"on": True, "label": label, "accounts": list(accounts), "backend": backend})  # O(a)
            data.pop("owner_session", None)  # O(1)
            data.pop("owner_pid", None)  # O(1)
            data.pop("moved_to", None)  # O(1)
            data.update(owner())  # O(1)
            save(sd, data)  # O(w)
            if sid is not None:  # O(1)
                _point(sd, sid)  # O(w) still inside the claim: the first claim keeps the pointer
    prune((path(sd).parent,))  # O(f)
    return data  # O(1)


def set_off(sd: str | Path) -> None:  # O(n * w) n = session folders
    with locked(sd):  # O(1)
        who = load(sd).get("owner_session")  # O(w)
        path(sd).unlink(missing_ok=True)  # O(1)
        if (Path(sd) / "fleet.json").is_symlink():  # O(1)
            (Path(sd) / "fleet.json").unlink()  # O(1)
    if isinstance(who, str) and who:  # O(1)
        _hand_over(who)  # O(n * w)


def next_id(sd: str | Path) -> str:  # O(w)
    with locked(sd):  # O(1)
        data = load(sd)  # O(w)
        n = int(data.get("next") or 1)  # O(1)
        data["next"] = n + 1  # O(1)
        save(sd, data)  # O(w)
        return "W%d" % n  # O(1)


def run_names(root: str | Path) -> tuple[str, str]:  # O(depth + len of the .git file)
    """(repo, worktree) of the checkout holding `root`: read from the first `.git` above it; no `.git` -> (folder, "main")."""
    root = Path(root).resolve()  # O(depth)
    top = next((p for p in (root, *root.parents) if (p / ".git").exists()), None)  # O(depth)
    if top is None or (top / ".git").is_dir():  # O(1)
        return ((top or root).name, "main")  # O(1)
    try:  # O(1)
        text = (top / ".git").read_text(encoding="utf-8")  # O(len)
    except (OSError, UnicodeError):  # O(1)
        return (top.name, "main")  # O(1)
    m = re.match(r"gitdir:\s*(.+?)\s*$", text.strip())  # O(len)
    if not m:  # O(1)
        return (top.name, "main")  # O(1)
    gd = (top / m.group(1)).resolve()  # O(len); an absolute path wins over the join
    if gd.parent.name != "worktrees":  # O(1)
        return (top.name, "main")  # O(1)
    common = gd.parent.parent  # O(1)
    repo: str = common.parent.name if common.name == ".git" else common.name  # O(1)
    repo = repo[:-4] if repo.endswith(".git") and len(repo) > 4 else repo  # O(1)
    wt: str = top.name  # O(1)
    return (repo, wt[len(repo) + 1:] if wt.startswith(repo + "-") and len(wt) > len(repo) + 1 else wt)  # O(1)


def full_name(sd: str | Path, ident: str = "", root: str | Path | None = None) -> str:  # O(depth)
    """`sl:{repo}-{worktree}-{ident}` of the run at `root` (default: the folder holding `sd`)."""
    repo, wt = run_names(root or Path(sd).resolve().parent)  # O(depth)
    return "sl:%s-%s%s" % (repo, wt, "-" + ident if ident else "")  # O(1)


def slug(text: str, keep: str = "") -> str:  # O(len)
    """Herdr name of a full name: lowercase, odd characters to one dash, within `[a-z][a-z0-9_-]{0,31}`; `keep` (the id) is cut last."""
    s = re.sub(r"-+", "-", re.sub(r"[^a-z0-9_-]+", "-", text.lower())).strip("-_")  # O(len)
    if not s or not s[0].isalpha() or not s.isascii():  # O(1)
        s = ("sl-" + s).rstrip("-")  # O(1)
    if len(s) <= 32:  # O(1)
        return s  # O(1)
    k = re.sub(r"-+", "-", re.sub(r"[^a-z0-9_-]+", "-", keep.lower())).strip("-_")  # O(len)
    if k and len(k) > 28:  # O(1)
        return "sl-" + k[-28:]  # O(1)
    if k and s.endswith("-" + k):  # O(1)
        return s[:-(len(k) + 1)][:31 - len(k)].rstrip("-_") + "-" + k  # O(1)
    return s[:32].rstrip("-_")  # O(1)


def agent_name(sd: str | Path, wid: str, root: str | Path | None = None, ident: str | None = None, taken: Container[str] = frozenset()) -> str:  # O(depth)
    """Herdr agent name: slug of the full name; when that name is taken, the run hash (sha1 of the root path, 4 hex) joins the id."""
    i = ident or wid  # O(1)
    n = slug(full_name(sd, i, root), i)  # O(depth)
    if n not in taken:  # O(1)
        return n  # O(1)
    h = hashlib.sha1(str(Path(root or Path(sd).parent).resolve()).encode()).hexdigest()[:4]  # O(len path)
    return slug(full_name(sd, "%s-%s" % (h, i), root), "%s-%s" % (h, i))  # O(depth)


def name_of(sd: str | Path, wid: str, w: Mapping[str, Any]) -> str:  # O(1)
    """Herdr agent name of the worker record `w`; a record written by 1.5.0 has none stored."""
    name: str = w.get("name") or agent_name(sd, wid)  # O(1)
    return name  # O(1)


def worker_name(sd: str | Path, wid: str) -> str:  # O(w)
    """Herdr agent name of a worker; KeyError for an unknown worker."""
    return name_of(sd, wid, load(sd)["workers"][wid])  # O(w)


def add_worker(sd: str | Path, wid: str, pane_id: str | None, account: str | None, agent: str, tier: str | None) -> dict[str, Any]:  # O(w)
    with locked(sd):  # O(1)
        data = load(sd)  # O(w)
        w = {"name": agent_name(sd, wid), "pane_id": pane_id, "account": account, "agent": agent, "tier": tier, "state": "starting", "task": None, "state_dir": str(Path(sd).resolve())}  # O(1)
        data["workers"][wid] = w  # O(1)
        save(sd, data)  # O(w)
        return w  # O(1)


def set_state(sd: str | Path, wid: str, state: str, task: str | None = None) -> dict[str, Any]:  # O(w)
    with locked(sd):  # O(1)
        data = load(sd)  # O(w)
        if wid not in data["workers"]:  # O(1)
            raise Gone(wid, path(sd))  # O(1)
        w = data["workers"][wid]  # O(1)
        w["state"] = state  # O(1)
        w["task"] = task  # O(1)
        save(sd, data)  # O(w)
        return w  # O(1)


def set_workspace(sd: str | Path, workspace_id: str | None, root_pane: str | None) -> dict[str, Any]:  # O(w)
    with locked(sd):  # O(1)
        data = load(sd)  # O(w)
        data.update({"workspace_id": workspace_id, "root_pane": root_pane})  # O(1)
        save(sd, data)  # O(w)
        return data  # O(1)


def workers(sd: str | Path, state: str | None = None) -> dict[str, dict[str, Any]]:  # O(w)
    ws = load(sd)["workers"]  # O(w)
    return {k: v for k, v in ws.items() if state is None or v.get("state") == state}  # O(w)


def place(panes: Sequence[Mapping[str, Any]], max_panes: int = MAX_PANES, min_rows: int = MIN_ROWS) -> tuple[str, str | None]:  # O(p)
    """Where the next worker pane goes: (direction, pane to split), or ("tab", None) for a new tab.

    One pane splits right; otherwise the tallest pane (the first on a tie) splits down while both halves keep `min_rows`."""
    if not panes or len(panes) >= max_panes:  # O(1)
        return "tab", None  # O(1)
    if len(panes) == 1:  # O(1)
        only: str = panes[0]["pane_id"]  # O(1)
        return "right", only  # O(1)
    tallest = max(panes, key=lambda x: x["rows"])  # max returns the first of equal rows | O(p)
    if tallest["rows"] // 2 >= min_rows:  # O(1)
        down: str = tallest["pane_id"]  # O(1)
        return "down", down  # O(1)
    return "tab", None  # O(1)


def _registry() -> Path:  # O(1)
    return history.home() / "fleet" / "agents"  # O(1)


def register_agent(name: str, account: str) -> None:  # O(1), atomic; overwritten on reuse, never deleted
    """Record which account a worker agent runs on, where every superlite session on the machine can read it."""
    d = _registry()  # O(1)
    d.mkdir(parents=True, exist_ok=True)  # O(1)
    fd, tmp = tempfile.mkstemp(dir=str(d), prefix=name + ".", suffix=".tmp")  # O(1)
    try:  # O(1)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:  # O(1)
            fh.write(account + "\n")  # O(1)
        os.replace(tmp, d / name)  # O(1) atomic rename
    except BaseException:  # O(1)
        with contextlib.suppress(OSError):  # O(1)
            os.unlink(tmp)  # O(1)
        raise  # O(1)


def live_by_account(agents: Iterable[Mapping[str, Any]], own: Container[str]) -> dict[str, int]:  # O(a)
    """Live fleet workers per account over every session: account -> count.

    Counts the agents herdr lists whose name starts with `sl-`, is not in `own` and has a registered account other than `current`."""
    out: dict[str, int] = {}  # O(1)
    for a in agents:  # O(a)
        name = a.get("name") or ""  # O(1)
        if not name.startswith("sl-") or name in own:  # O(1)
            continue  # O(1)
        try:  # O(1)
            account = (_registry() / name).read_text(encoding="utf-8").strip()  # O(1)
        except OSError:  # O(1)
            continue  # O(1)
        if account and account != "current":  # O(1)
            out[account] = out.get(account, 0) + 1  # O(1)
    return out  # O(1)
