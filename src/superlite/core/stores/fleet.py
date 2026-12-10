"""fleet.json: path, reader, lock and worker names; a stop record's owner (W2.0, from fleet_state and fleet_io, which re-export them)."""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Container, Generator, Mapping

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


def is_on(sd: str | Path) -> bool:
    return bool(load(sd).get("on"))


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


def workers(sd: str | Path, state: str | None = None) -> dict[str, dict[str, Any]]:
    ws = load(sd)["workers"]
    return {k: v for k, v in ws.items() if state is None or v.get("state") == state}


def project_dir(path: object) -> str:  # the folder name Claude Code gives a project path
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def own_stop(rec: dict[str, Any], worker: dict[str, Any] | None) -> bool:  # False for a stop record a child session of the worker's worktree wrote
    wt = (worker or {}).get("worktree")
    tr = rec.get("transcript")
    if not wt or not tr:
        return True
    folder = Path(str(tr)).parent.name
    for p in (str(wt), str(Path(wt).resolve())):
        d = project_dir(p)
        if folder == d or (len(d) > 200 and folder.startswith(d[:200])):
            return True
    return False
