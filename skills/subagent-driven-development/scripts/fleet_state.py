#!/usr/bin/env python3
"""The run's fleet state: on/off, accounts, workspace and workers.

With a session id the fleet file lives in a session folder `~/.superlite/fleets/<name>/fleet.json` and each run it serves holds
`<run>/.superlite/fleet.json` as a symlink to it (#786); `path` returns the file the link names, so `load`, `save` and `locked` follow it.
`remember` stores per session, in `~/.superlite/sessions/<sid>.fleet`, the folder that holds the session's fleet; `session_fleet` reads it
back; `follow` links a further run to it (first moving a fleet kept as a plain file in a run into the session folder); `home` still
follows the `moved_to` an old run left; the pointer stays on the first fleet of the session that is on (#1464), `set_off` hands it on; each worker record keeps the `state_dir` its stop hook writes to."""

from __future__ import annotations
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import history
import jsonfile
import state

if TYPE_CHECKING:
    from collections.abc import Callable, Container, Generator, Iterable, Mapping, Sequence

MAX_PANES = 4  # a tab holds at most this many worker panes
MIN_ROWS = 20  # a pane never splits down below this many rows


def default() -> dict[str, Any]:
    return {"on": False, "workers": {}, "next": 1, "accounts": [], "workspace_id": None, "root_pane": None, "label": ""}


def path(sd: str | Path) -> Path:
    """The fleet file of the run `sd`: the file its `fleet.json` link names, else `sd/fleet.json`."""
    p = Path(sd) / "fleet.json"
    if p.is_symlink():
        with contextlib.suppress(OSError):
            t = Path(os.readlink(p))
            return t if t.is_absolute() else p.parent / t
    return p


def link(sd: str | Path, home: str | Path) -> None:
    """Make `sd/fleet.json` an absolute symlink to `home/fleet.json` (a temp link, then an atomic replace)."""
    d = Path(sd)
    tmp = d / f"fleet.json.{os.getpid()}.lnk"
    try:
        tmp.unlink(missing_ok=True)
        os.symlink(str(Path(home).resolve() / "fleet.json"), tmp)
        os.replace(tmp, d / "fleet.json")
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise


def _fleets() -> Path:
    import state
    return state.home() / "fleets"


def _is_home(d: Path) -> bool:
    """Whether the resolved folder `d` is a session folder under `~/.superlite/fleets`."""
    return d.parent == _fleets().resolve()


def new_home(sid: str) -> Path:  # n = folders of the session
    """The session folder for a new fleet: `<sid>`, else `<sid>-2`, ... while the earlier one holds a fleet that is on."""
    n = 1
    while True:
        d = _fleets() / (sid if n == 1 else f"{sid}-{n}")
        if not is_on(d):
            return d
        n += 1


def prune(keep: Iterable[str | Path] = ()) -> None:  # f = files under the fleet folders
    """Drop the session folders whose newest file is older than `state.PRUNE_S`, never one of `keep`."""
    import state
    import time
    now = time.time()
    held = {Path(k).resolve() for k in keep}
    try:
        folders = list(_fleets().iterdir())
    except OSError:
        return
    for d in folders:
        try:
            if not d.is_dir() or d.resolve() in held:
                continue
            newest = max(f.stat().st_mtime for f in (d, *d.rglob("*")))
            if now - newest > state.PRUNE_S:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue


def load(sd: str | Path) -> dict[str, Any]:
    p = path(sd)
    if not p.exists():
        return default()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default()
    return {**default(), **data} if isinstance(data, dict) else default()


@contextlib.contextmanager
def locked(sd: str | Path) -> Generator[None]:
    """Lock the fleet file `path(sd)`; when the file became a link while waiting, lock the file it names (at most 5 tries)."""
    for i in range(5):
        p = path(sd)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p.with_name(p.name + ".lock"), "a") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
            if i == 4 or path(sd) == p:
                yield
                return


@contextlib.contextmanager
def claim(sid: str) -> Generator[bool]:
    """Hold the session's claim lock: one run at a time picks the session's folder and turns fleet on. Order: claim, then locked(sd).

    Yields False when the lock cannot be taken (a read-only home): the caller then moves no fleet into a session folder."""
    import state
    p = state.home() / "sessions" / f"{sid}.fleet.lock"
    lf = None
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        lf = open(p, "a")
        os.utime(p)
        fcntl.flock(lf, fcntl.LOCK_EX)
        held = True
    except OSError:
        held = False
    try:
        yield held
    finally:
        if lf is not None:
            lf.close()  # releases the lock


class Gone(KeyError):
    """A worker record that vanished from the fleet file."""

    def __init__(self, wid: str, file: str | Path) -> None:
        super().__init__(wid)
        self.wid = wid
        self.file = Path(file)

    def __str__(self) -> str:
        return f"{self.wid} has no record in {self.file} any more"


def save(sd: str | Path, data: dict[str, Any]) -> None:
    p = path(sd)
    jsonfile.write_atomic(p, json.dumps(data, indent=2) + "\n", mode=0o600)  # unique temp file, atomic rename


def is_on(sd: str | Path) -> bool:
    return bool(load(sd).get("on"))


def owner() -> dict[str, Any]:
    """Who turns fleet on: this session's id and the Claude process id; a part that is unknown is left out."""
    import state
    out: dict[str, Any] = {}
    sid = state.session_id()
    if sid is not None:
        out["owner_session"] = sid
    pid = os.environ.get("CLAUDE_PID", "")
    if re.fullmatch(r"[0-9]+", pid):
        out["owner_pid"] = int(pid)
    return out


def pointer_path(sid: str) -> Path:
    import state
    return state.home() / "sessions" / f"{sid}.fleet"


def remember(sd: str | Path, sid: str | None = None) -> Path | None:
    """Record that the session's fleet lives in the folder holding `sd`'s fleet file; None without a session id or when the write fails."""
    if sid is None:
        import state
        sid = state.session_id()
    if sid is None:
        return None
    p = pointer_path(sid)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(str(path(sd).parent.resolve()) + "\n", encoding="utf-8")
    except OSError:
        return None
    return p


def _owned(d: str | Path, sid: str) -> bool:
    owned: bool = bool(d) and path(d).exists() and is_on(d) and load(d).get("owner_session") == sid
    return owned


def session_fleet(sid: str | None = None) -> Path | None:
    """The folder holding the session's fleet: the remembered one, when its fleet is on and the session owns it."""
    if sid is None:
        import state
        sid = state.session_id()
    if sid is None:
        return None
    try:
        d = Path(pointer_path(sid).read_text(encoding="utf-8").splitlines()[0])
        return d if _owned(d, sid) else None
    except (OSError, IndexError, UnicodeError):
        return None


def session_fleets(sid: str) -> list[Path]:
    """The session's fleets that are on and that it owns, lowest folder number first; [] when they cannot be listed."""
    name = re.compile(re.escape(sid) + r"(?:-(\d+))?")
    try:
        found = [(int(m.group(1) or 1), d) for d in _fleets().iterdir() if (m := name.fullmatch(d.name))]
        return [d for _, d in sorted(found) if _owned(d, sid)]
    except OSError:
        return []


def _point(sd: str | Path, sid: str) -> None:
    """Point the session at the fleet of `sd` unless the pointer names another fleet of the session that is on (#1464)."""
    first = session_fleet(sid)
    if first is None or path(first).parent.resolve() == path(sd).parent.resolve():
        remember(sd, sid)


def _hand_over(sid: str) -> None:
    """After an off: when the session's pointer names no fleet that is on, name its next one (lowest folder number); never raises."""
    try:
        with claim(sid):
            if session_fleet(sid) is not None:
                return
            for d in session_fleets(sid)[:1]:
                remember(d, sid)
    except OSError:
        return


def home(sd: str | Path) -> Path:
    """`sd`, or the folder its fleet moved to (at most 5 hops)."""
    d = Path(sd)
    for _ in range(5):
        data = load(d)
        nxt = data.get("moved_to")
        if data.get("on") or not nxt:
            break
        d = Path(nxt)
    return d


def _blocked(src: str | Path, sd: str | Path) -> bool:
    return any(w.get("role") == "lead" and w.get("state") != "stopped" for w in load(src)["workers"].values())


def _adopt(sd: str | Path, sid: str, check: Callable[[], object] | None = None, claimed: bool = False) -> Path | None:
    """Move the plain fleet file of the run `sd` into a new session folder and link the run to it; the folder, or None on a failure (the run keeps its file)."""
    with contextlib.nullcontext(True) if claimed else claim(sid) as held:
        return _adopt_held(sd, sid, check) if held else None


def _adopt_held(sd: str | Path, sid: str, check: Callable[[], object] | None) -> Path | None:
    h = new_home(sid).resolve()
    with locked(sd):
        if check is not None and not check():
            return None
        data = load(sd)
        for w in data["workers"].values():
            w.setdefault("state_dir", str(Path(sd).resolve()))
        try:
            save(h, data)
            link(sd, h)
        except OSError:
            with contextlib.suppress(OSError):
                (h / "fleet.json").unlink(missing_ok=True)
            return None
    return h


def follow(sd: str | Path, sid: str | None = None, fallback: str | Path | None = None, named: bool = False) -> dict[str, Any] | None:
    """Link the run `sd` to the session's fleet; {"from", "to", "home", "workers", "line"} when something changed, else None.

    A fleet still kept as a plain file in a run folder moves into the session folder first. A folder without run state is a target only when named (`fleet on`)."""
    if sid is None:
        import state
        sid = state.session_id()
    if sid is None:
        return None
    src = session_fleet(sid)
    if fallback is not None and (src is None or _blocked(src, sd)) and _owned(Path(fallback), sid):
        src = Path(fallback)
    target = Path(sd).resolve()
    if not named:
        import state
        if not state.holds_run_state(target):
            return None
    if src is None:
        return None
    run = path(src).parent.resolve()  # the folder holding the fleet file
    plain = not _is_home(run)
    if _blocked(src, sd) or (is_on(target) and not (plain and run == target)):
        return None
    held, origin, lines = run, str(run), []
    if plain:
        held = _adopt(run, sid, lambda: _owned(run, sid) and not _blocked(run, run) and not _is_home(path(run).parent.resolve()))
        if held is None:
            return None
        lines.append(f"fleet: this session's fleet moved from {run} to {held} ({_count(held)} workers)")
        _point(held, sid)
    if not (plain and run == target):
        first, second = sorted([target, held], key=str)
        try:
            with locked(first), (locked(second) if first != second else contextlib.nullcontext()):
                if is_on(target):
                    return _result(origin, target, held, lines) if lines else None
                link(target, held)
        except OSError:
            return _result(origin, target, held, lines) if lines else None
        lines.append(f"fleet: this session's fleet in {held} now also serves {target} ({_count(held)} workers)")
        _point(held, sid)
    return _result(origin, target, held, lines)


def _count(h: str | Path) -> int:
    return sum(1 for w in load(h)["workers"].values() if w.get("state") != "stopped")


def _result(origin: str, target: Path, held: Path, lines: list[str]) -> dict[str, Any]:
    return {"from": origin, "to": str(target), "home": str(held), "workers": _count(held), "line": "\n".join(lines)}


def set_on(sd: str | Path, label: str, accounts: Iterable[str], backend: str = "herdr") -> dict[str, Any]:
    import state
    sid = state.session_id()
    with claim(sid) if sid is not None else contextlib.nullcontext() as held:
        if held and not((Path(sd) / "fleet.json").is_symlink() and path(sd).exists()):
            assert sid is not None  # held is truthy only after claim(sid)
            _adopt(sd, sid, claimed=True)  # a run without a live linked fleet gets one in its session folder
        with locked(sd):
            data = load(sd)
            data.update({"on": True, "label": label, "accounts": list(accounts), "backend": backend})
            data.pop("owner_session", None)
            data.pop("owner_pid", None)
            data.pop("moved_to", None)
            data.update(owner())
            save(sd, data)
            if sid is not None:
                _point(sd, sid)  # still inside the claim: the first claim keeps the pointer
    prune((path(sd).parent,))
    return data


def set_off(sd: str | Path) -> None:  # n = session folders
    with locked(sd):
        who = load(sd).get("owner_session")
        path(sd).unlink(missing_ok=True)
        if (Path(sd) / "fleet.json").is_symlink():
            (Path(sd) / "fleet.json").unlink()
    if isinstance(who, str) and who:
        _hand_over(who)


def next_id(sd: str | Path) -> str:
    with locked(sd):
        data = load(sd)
        n = int(data.get("next") or 1)
        data["next"] = n + 1
        save(sd, data)
        return "W%d" % n


def run_names(root: str | Path) -> tuple[str, str]:
    """(repo, worktree) of the checkout holding `root`: read from the first `.git` above it; no `.git` -> (folder, "main")."""
    root = Path(root).resolve()
    top = next((p for p in (root, *root.parents) if (p / ".git").exists()), None)
    if top is None or (top / ".git").is_dir():
        return ((top or root).name, "main")
    try:
        text = (top / ".git").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return (top.name, "main")
    m = re.match(r"gitdir:\s*(.+?)\s*$", text.strip())
    if not m:
        return (top.name, "main")
    gd = (top / m.group(1)).resolve()  # an absolute path wins over the join
    if gd.parent.name != "worktrees":
        return (top.name, "main")
    common = gd.parent.parent
    repo: str = common.parent.name if common.name == ".git" else common.name
    repo = repo[:-4] if repo.endswith(".git") and len(repo) > 4 else repo
    wt: str = top.name
    return (repo, wt[len(repo) + 1:] if wt.startswith(repo + "-") and len(wt) > len(repo) + 1 else wt)


def full_name(sd: str | Path, ident: str = "", root: str | Path | None = None) -> str:
    """`sl:{repo}-{worktree}-{ident}` of the run at `root` (default: the folder holding `sd`)."""
    repo, wt = run_names(root or Path(sd).resolve().parent)
    return "sl:%s-%s%s" % (repo, wt, "-" + ident if ident else "")


def slug(text: str, keep: str = "") -> str:
    """Herdr name of a full name: lowercase, odd characters to one dash, within `[a-z][a-z0-9_-]{0,31}`; `keep` (the id) is cut last."""
    s = re.sub(r"-+", "-", re.sub(r"[^a-z0-9_-]+", "-", text.lower())).strip("-_")
    if not s or not s[0].isalpha() or not s.isascii():
        s = ("sl-" + s).rstrip("-")
    if len(s) <= 32:
        return s
    k = re.sub(r"-+", "-", re.sub(r"[^a-z0-9_-]+", "-", keep.lower())).strip("-_")
    if k and len(k) > 28:
        return "sl-" + k[-28:]
    if k and s.endswith("-" + k):
        return s[:-(len(k) + 1)][:31 - len(k)].rstrip("-_") + "-" + k
    return s[:32].rstrip("-_")


def agent_name(sd: str | Path, wid: str, root: str | Path | None = None, ident: str | None = None, taken: Container[str] = frozenset()) -> str:
    """Herdr agent name: slug of the full name; when that name is taken, the run hash (sha1 of the root path, 4 hex) joins the id."""
    i = ident or wid
    n = slug(full_name(sd, i, root), i)
    if n not in taken:
        return n
    h = hashlib.sha1(str(Path(root or Path(sd).parent).resolve()).encode()).hexdigest()[:4]
    return slug(full_name(sd, "%s-%s" % (h, i), root), "%s-%s" % (h, i))


def name_of(sd: str | Path, wid: str, w: Mapping[str, Any]) -> str:
    """Herdr agent name of the worker record `w`; a record written by 1.5.0 has none stored."""
    name: str = w.get("name") or agent_name(sd, wid)
    return name


def worker_name(sd: str | Path, wid: str) -> str:
    """Herdr agent name of a worker; KeyError for an unknown worker."""
    return name_of(sd, wid, load(sd)["workers"][wid])


def add_worker(sd: str | Path, wid: str, pane_id: str | None, account: str | None, agent: str, tier: str | None) -> dict[str, Any]:
    with locked(sd):
        data = load(sd)
        w = {"name": agent_name(sd, wid), "pane_id": pane_id, "account": account, "agent": agent, "tier": tier, "state": "starting", "task": None, "state_dir": str(Path(sd).resolve())}
        data["workers"][wid] = w
        save(sd, data)
        return w


def set_state(sd: str | Path, wid: str, state: str, task: str | None = None) -> dict[str, Any]:
    with locked(sd):
        data = load(sd)
        if wid not in data["workers"]:
            raise Gone(wid, path(sd))
        w = data["workers"][wid]
        w["state"] = state
        w["task"] = task
        save(sd, data)
        return w


def set_workspace(sd: str | Path, workspace_id: str | None, root_pane: str | None) -> dict[str, Any]:
    with locked(sd):
        data = load(sd)
        data.update({"workspace_id": workspace_id, "root_pane": root_pane})
        save(sd, data)
        return data


def workers(sd: str | Path, state: str | None = None) -> dict[str, dict[str, Any]]:
    ws = load(sd)["workers"]
    return {k: v for k, v in ws.items() if state is None or v.get("state") == state}


def place(panes: Sequence[Mapping[str, Any]], max_panes: int = MAX_PANES, min_rows: int = MIN_ROWS) -> tuple[str, str | None]:
    """Where the next worker pane goes: (direction, pane to split), or ("tab", None) for a new tab.

    One pane splits right; otherwise the tallest pane (the first on a tie) splits down while both halves keep `min_rows`."""
    if not panes or len(panes) >= max_panes:
        return "tab", None
    if len(panes) == 1:
        only: str = panes[0]["pane_id"]
        return "right", only
    tallest = max(panes, key=lambda x: x["rows"])  # max returns the first of equal rows
    if tallest["rows"] // 2 >= min_rows:
        down: str = tallest["pane_id"]
        return "down", down
    return "tab", None


def _registry() -> Path:
    return history.home() / "fleet" / "agents"


def register_agent(name: str, account: str) -> None:  # atomic; overwritten on reuse, never deleted
    """Record which account a worker agent runs on, where every superlite session on the machine can read it."""
    d = _registry()
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(d), prefix=name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(account + "\n")
        os.replace(tmp, d / name)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def live_by_account(agents: Iterable[Mapping[str, Any]], own: Container[str]) -> dict[str, int]:
    """Live fleet workers per account over every session: account -> count.

    Counts the agents herdr lists whose name starts with `sl-`, is not in `own` and has a registered account other than `current`."""
    out: dict[str, int] = {}
    for a in agents:
        name = a.get("name") or ""
        if not name.startswith("sl-") or name in own:
            continue
        try:
            account = (_registry() / name).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if account and account != "current":
            out[account] = out.get(account, 0) + 1
    return out


def _follow_bound(sd: Path, sid: str, old: Path) -> None:
    """state.bind's hook: a session that moved takes its fleet along (#580)."""
    r = follow(sd, sid, fallback=old)
    if r:
        print(r["line"], file=sys.stderr)


state.register_bind_hook(_follow_bound)
