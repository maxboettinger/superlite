#!/usr/bin/env python3
"""Which `.superlite` folder a session uses: one per session, so parallel sessions in worktrees never share a gate.

    state.py where [--plan P]        print the resolved .superlite folder and how it was found

Resolution, the same order as the hooks (hooks/superlite-state.sh), plus step 2 (#178):
  1. $SUPERLITE_STATE_DIR (a .superlite path), for hosts without session ids; it is ignored, with one stderr line, when
     the cwd's checkout belongs to another project than that folder (not at or below its git project, no shared git
     common dir), or the cwd lies outside git, is not the session's launch folder ($CLAUDE_PROJECT_DIR, else
     $SUPERLITE_PROJECT_DIR; unknown: kept) and holds a `.superlite` of its own other than that folder or the
     superlite home (a probe folder); a binding into another project is then skipped too (#1221);
  2. the run of the linked worktree the cwd is in: its `.superlite` when that holds a run marker (stable.json, prime.md or
     pool.json), so one coordinator working on several plans reaches each plan's run from that plan's worktree. A linked
     worktree is a `.git` file whose gitdir is `<common>/worktrees/<name>`; a submodule's `.git` file is not one (#225);
  3. the session's binding: $SUPERLITE_HOME/sessions/<session id> (default ~/.superlite/sessions/) holds the absolute
     path of the bound .superlite folder; used while that folder exists and no other session owns it. When the cwd is in
     a linked worktree and the bound folder lies outside it, `resolve()` prints one line and raises `Foreign` (exit 2):
     a writer never follows a binding into another worktree (#224). `resolve(strict=False)` and `where` still report it;
     $SUPERLITE_STATE_DIR, an explicit plan and the session's private folder pass;
  4. ./.superlite, unless another live session owns it; then the session's private folder
     $SUPERLITE_HOME/sessions/<session id>.d/.superlite (state set before any plan, moved to the plan's folder on the
     next bind; the hooks judge paths against the launch directory meanwhile).
A cwd inside the plugin's skills folder never yields `./.superlite` there (#1116): step 4 and a bare `--plan .superlite` use `<$CLAUDE_PROJECT_DIR or $SUPERLITE_PROJECT_DIR>/.superlite` (session-start exports the latter), else the private folder, else exit 2; an explicit plan, $SUPERLITE_STATE_DIR or bind target inside it exits 2 (`Refused`), and a binding into it is ignored.
A bind refuses a folder another live session owns, except that a session launched in the folder's own project (launch
directory = the .superlite's parent) takes it over when the owner's recorded launch directory (binding line 3) is
elsewhere; an owner launched in the same directory, or an old binding without line 3, still needs `force`.
The session id is $SUPERLITE_SESSION_ID (the SessionStart hook writes the hook's id there, so it follows /clear), else
CLAUDE_CODE_SESSION_ID. A plan (or review plan) given explicitly resolves to the .superlite next to its nearest `docs`
ancestor below the git toplevel, else at the toplevel, so docs/superpowers/plans/x.md in a worktree maps to
<worktree>/.superlite; outside git the old rule holds. `bind` writes the binding and `.superlite/session` (the owning
id), moves a pending gate (orchestrator.json, human-replies.jsonl) from the session's previous folder, and refuses a
folder another live session owns (`force` takes it over). An owner is live while its binding points at the folder.
Paths stay as given (absolute, symlinks not resolved, a relative path joined to $PWD), as the hooks see them. A
binding also records $CLAUDE_PID, so the SessionStart hook moves it to the new id after /clear (same process). Bindings
older than 14 days are pruned on each bind. Library: launch_dir, owner_launch_dir, own_project, git_root, common_dir, foreign_project, state_env, plan_dir, session_id, bound, linked_worktree, worktree_top, worktree_run, foreign_worktree, Foreign, for_plan, resolve, in_plugin, session_project, Refused, PLUGIN_SKILLS, pool_path, bind, unbind, owner, live_owner, ACTIVE_MARKERS, run_markers, holds_run_state. Stdlib only.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path
from collections.abc import Callable, Sequence
from typing import NoReturn

OWNER = "session"  # .superlite/session: the id of the session bound to this folder
GATE_FILES = ("orchestrator.json", "human-replies.jsonl")  # a pending gate follows its session to the plan's folder
RUN_MARKERS = ("stable.json", "prime.md", "pool.json")  # a .superlite holding one of these is a started run
ACTIVE_MARKERS = RUN_MARKERS + ("orchestrator.json", "inline-flow.json")  # files that show a run is active (#671)
RUN_STATE = ACTIVE_MARKERS + ("fleet.json", OWNER)  # a state folder holding one of these has run state (#707)
PLUGIN_SKILLS = Path(__file__).resolve().parents[3] / "skills"  # the plugin's skills folder: no state folder lives at or below it (#1116)
PRUNE_S = 14 * 24 * 3600
_SID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")  # a session id is also a file name
_ENV_SAID: set[tuple[str, Path]] = set()  # (value, cwd top) pairs whose "SUPERLITE_STATE_DIR ignored" line this process printed (#1221)
_BIND_HOOKS: list[Callable[[Path, str, Path], None]] = []  # called as hook(new folder, session id, previous folder) when a session moves


class Owned(Exception):
    """bind refused: another live session owns the folder."""


class Foreign(SystemExit):
    """resolve refused: the session binding names a folder outside the linked worktree the cwd is in (exit 2, `line` says why)."""

    def __init__(self, sd: str | Path, top: str | Path) -> None:
        super().__init__(2)
        self.line = (f"superlite: cwd is in worktree {top}, but the session binding names {sd}; not used. "
                     f"Pass --plan {top}/.superlite for this worktree's run, --plan {sd}, or set SUPERLITE_STATE_DIR")


class Refused(SystemExit):
    """A state folder inside the plugin's skills folder was asked for (exit 2, `line` says why)."""

    def __init__(self, sd: str | Path) -> None:
        super().__init__(2)
        self.line = (f"superlite: {sd} lies inside the superlite plugin ({PLUGIN_SKILLS}); no run state is created there. "
                     f"Run sl from your project folder, or pass --plan <project>/.superlite")


def home() -> Path:
    return Path(os.environ.get("SUPERLITE_HOME") or Path.home() / ".superlite")


def harness_key(thread_id: str) -> str:  # the T3 cache file name for a thread id
    raw = thread_id.encode("utf-8", "surrogateescape")  # the shell works per byte (LC_ALL=C), so do we
    return re.sub(rb"[^A-Za-z0-9_-]", b"_", raw)[:200].decode("ascii")


def harness_profile() -> str:  # which host runs this session: the profile table in the T3 harness plan
    env = os.environ
    if env.get("SUPERLITE_FLEET_WORKER"):
        return "fleet-lead" if env.get("SUPERLITE_FLEET_ROLE") == "lead" else "fleet-worker"
    forced = env.get("SUPERLITE_HARNESS", "")
    if forced:
        return forced if forced in ("t3", "t3-child", "t3-unknown") else "claude-code"
    if env.get("CLAUDE_CODE_ENTRYPOINT") != "t3-code":
        return "claude-code"
    key = harness_key(env.get("T3CODE_THREAD_ID", ""))
    if not key:
        return "t3-unknown"
    try:
        first = (home() / "harness" / key).read_text(encoding="utf-8").split("\n", 1)[0].replace("\r", "")
    except (OSError, ValueError):
        return "t3-unknown"
    return first if first in ("t3", "t3-child") else "t3-unknown"


def run_entry_refusal() -> str | None:  # the text a run start prints in a T3 child or unknown thread, else None
    profile = harness_profile()
    if profile == "t3-child":
        return ("superlite: this T3 thread is a delegated child; superlite runs start only in a top-level T3 thread. "
                "Do the brief yourself.")
    if profile == "t3-unknown":
        return ("superlite: this T3 thread's identity is unknown (the T3 check failed or has not run yet); "
                "send any message to retry it, or run /clear.")
    return None


def session_id() -> str | None:
    """The session id: $SUPERLITE_SESSION_ID (set by the SessionStart hook), else CLAUDE_CODE_SESSION_ID; else None."""
    for var in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID"):
        sid = os.environ.get(var, "")
        if _SID.match(sid):
            return sid
    return None


def _abs(path: str | Path) -> Path:
    """Absolute, `..` collapsed, symlinks kept: the form Claude Code and the hooks pass around. A relative path joins
    the logical $PWD (os.getcwd() is the physical one) while both name the same folder."""
    p = os.fspath(path)
    pwd = os.environ.get("PWD", "")
    if not os.path.isabs(p) and pwd and os.path.isabs(pwd):
        try:
            if os.path.samefile(pwd, os.getcwd()):
                return Path(os.path.normpath(os.path.join(pwd, p)))
        except OSError:
            pass
    return Path(os.path.abspath(p))


def in_plugin(sd: str | Path) -> bool:
    """True when sd is the plugin's skills folder or lies below it (compared logical, then resolved)."""
    p = _abs(sd)
    if p == PLUGIN_SKILLS or PLUGIN_SKILLS in p.parents:
        return True
    rp, rs = p.resolve(), PLUGIN_SKILLS.resolve()
    return rp == rs or rs in rp.parents


def _refuse(sd: str | Path) -> NoReturn:
    e = Refused(_abs(sd))
    print(e.line, file=sys.stderr)
    raise e


def session_project() -> Path | None:
    """The session's launch folder from $CLAUDE_PROJECT_DIR, else $SUPERLITE_PROJECT_DIR; empty, relative values and
    folders whose `.superlite` lies in the plugin are skipped; None when neither is usable."""
    for var in ("CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR"):
        v = os.environ.get(var, "")
        if v and os.path.isabs(v) and not in_plugin(_abs(v) / ".superlite"):
            return _abs(v)
    return None


def _outside_plugin(sid: str | None) -> Path:
    """The state folder for a cwd inside the plugin: the session project's, unless another live session owns it; then the
    private folder; without a session id Refused."""
    proj = session_project()
    if proj is not None:
        cand = proj / ".superlite"
        other = live_owner(cand, sid) if sid else None
        if not other or _hands_over(cand, other):
            return cand
    if sid:
        return private_dir(sid)
    _refuse(_abs(".superlite"))


def git_root(path: str | Path) -> Path | None:
    """The nearest folder at or above path holding `.git` (a directory, or a worktree's file), or None."""
    p = _abs(path)
    if not p.is_dir():
        p = p.parent
    for d in (p, *p.parents):
        if (d / ".git").exists():
            return d
    return None


def common_dir(top: str | Path) -> Path | None:
    """The git common dir of the checkout at top, read from `.git` without running git: the folder itself, or what a
    `gitdir:` file leads to (its `commondir`, else the folder above `worktrees/<name>`, else the gitdir); else None."""
    dot = Path(top) / ".git"
    if dot.is_dir():
        return dot.resolve()
    try:
        text = dot.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not text.startswith("gitdir:"):
        return None
    gd = Path(top) / text.partition(":")[2].strip()  # an absolute gitdir replaces top
    try:
        return (gd / (gd / "commondir").read_text(encoding="utf-8", errors="replace").strip()).resolve()
    except OSError:  # no commondir: a submodule, or a tree git has not written in full
        return (gd.parent.parent if gd.parent.name == "worktrees" else gd).resolve()


def foreign_project(sd: str | Path) -> Path | None:
    """The cwd's checkout top when it belongs to another project than the state folder sd, else None (#1221, #1229).
    A cwd outside git is another project when the session's launch folder is known (`session_project()`: $CLAUDE_PROJECT_DIR,
    else $SUPERLITE_PROJECT_DIR), the cwd is not that folder (logical, then resolved) and holds a `.superlite` folder of its
    own that is neither sd nor the superlite home (compared logical, then resolved: a symlink to sd is sd); the answer is
    then the cwd itself, so a probe folder keeps its own state. With no launch folder known, or the cwd being it, the
    variable and the binding are kept. Same project, so None: a cwd outside git otherwise (or a deleted cwd),
    a private folder, a top equal to sd's git top, a direct child of `<sd>/repos/` (an external-repo task tree), or a git
    common dir equal to sd's project's or below it (a linked worktree, a submodule under `<common>/modules`); an sd
    outside git has no project to compare, so a cwd inside git is the same project. Paths compare logical, then resolved.
    A repository nested below the project with its own `.git` folder, an old-layout submodule included, is another project."""
    try:
        cwd, top = _abs("."), git_root(".")
    except OSError:  # a deleted cwd lies in no checkout
        return None
    if private(sd):
        return None
    if top is None:
        own = cwd / ".superlite"
        if not own.is_dir() or own in (_abs(sd), _abs(home())):
            return None
        launch = session_project()
        if launch is None or cwd in (launch, launch.resolve()) or cwd.resolve() == launch.resolve():  # the launch folder itself, or unknown: keep
            return None
        return None if own.resolve() in (_abs(sd).resolve(), _abs(home()).resolve()) else cwd
    proj = git_root(sd)
    if proj is None:
        return None
    repos = _abs(sd) / "repos"
    for c, p, r in ((top, proj, repos), (top.resolve(), proj.resolve(), repos.resolve())):
        if c == p or c.parent == r:
            return None
    mine, theirs = common_dir(top), common_dir(proj)
    if mine is not None and theirs is not None and (mine == theirs or theirs in mine.parents):
        return None
    return top


def state_env() -> str:
    """$SUPERLITE_STATE_DIR as given while it is honoured; "" when unset, empty, or inherited into another project, which
    prints one stderr line per process for each (value, cwd top) pair (#1221)."""
    value = os.environ.get("SUPERLITE_STATE_DIR", "")
    if not value:
        return ""
    top = foreign_project(value)
    if top is None:
        return value
    if (value, top) not in _ENV_SAID:
        _ENV_SAID.add((value, top))
        sd = _abs(value)
        print(f"superlite: SUPERLITE_STATE_DIR {sd} belongs to {git_root(sd) or sd.parent}; the cwd is in another project ({top}), "
              f"so it is ignored. Pass --plan {sd} to use it (#1221)", file=sys.stderr)
    return ""


def plan_dir(plan_or_dir: str | Path) -> Path:
    """The .superlite folder for an explicit plan, review plan, project folder or .superlite folder; never one inside the plugin (#1116)."""
    if os.path.normpath(os.fspath(plan_or_dir)) == ".superlite" and in_plugin(_abs(plan_or_dir)):
        return _outside_plugin(session_id())
    r = _plan_dir(plan_or_dir)
    if in_plugin(r):
        _refuse(r)
    return r


def _plan_dir(plan_or_dir: str | Path) -> Path:
    bare = os.path.normpath(os.fspath(plan_or_dir)) == ".superlite"  # the bare value walks up to the nearest run (#707)
    p = _abs(plan_or_dir)
    if p.name == ".superlite":
        if bare:
            top = git_root(p.parent)
            for d in (p.parent, *p.parent.parents):
                if holds_run_state(d / ".superlite"):
                    return d / ".superlite"
                if d == top or top is None:  # never leaves the checkout's top; outside a checkout only the current folder
                    break
        return p
    if p.is_dir():
        return p / ".superlite"
    root = p.parent
    if root.name == ".superlite":
        return root
    top = git_root(root)
    if top is not None:
        for d in (root, *root.parents):  # nearest `docs` ancestor below the toplevel: a monorepo's app
            if d == top:
                break
            if d.name == "docs":
                return d.parent / ".superlite"
        return top / ".superlite"
    if root.name == "plans" and root.parent.name == "docs":
        return root.parent.parent / ".superlite"
    return root / ".superlite"


def holds_run_state(sd: str | Path) -> bool:
    """Whether the state folder sd holds a plan, pool, prime, orchestrator, inline-flow, fleet or session file."""
    return any((Path(sd) / m).is_file() for m in RUN_STATE)


def _binding(sid: str) -> Path:
    return home() / "sessions" / sid


def private_dir(sid: str) -> Path:
    """The session's own folder, for state set before any plan while ./.superlite belongs to another session."""
    return home() / "sessions" / f"{sid}.d" / ".superlite"


def private(sd: str | Path) -> bool:
    """True when sd lies at or under <superlite home>/sessions: a session's private state folder (#1088)."""
    p, base = _abs(sd), _abs(home() / "sessions")
    if p == base or base in p.parents:
        return True
    rp, rb = Path(sd).resolve(), base.resolve()
    return rp == rb or rb in rp.parents


def project(sd: str | Path) -> Path:
    """The project a run folder belongs to: a private folder takes the launch folder's git root (#1088), else sd's git root or its parent."""
    if private(sd):  # the private check comes first, so a home inside a checkout still gives the launch project
        launch = _abs(os.environ.get("CLAUDE_PROJECT_DIR") or ".")
        return git_root(launch) or launch
    return git_root(sd) or Path(sd).parent


def _target(sid: str) -> Path | None:
    try:
        lines = _binding(sid).read_text(encoding="utf-8").splitlines()
        target = Path(lines[0].strip()) if lines else Path()
    except OSError:
        return None
    return target if target.is_absolute() else None


def owner(sd: str | Path) -> str | None:
    """The session id recorded in sd/session, or None."""
    try:
        sid = (Path(sd) / OWNER).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return sid or None


def live_owner(sd: str | Path, sid: str | None = None) -> str | None:
    """Another session that owns sd and is still bound to it, or None (no owner, this session, or a stale owner)."""
    o = owner(sd)
    if not o or o == (sid or session_id()) or not _SID.match(o):
        return None
    t = _target(o)
    return o if t is not None and _abs(t) == _abs(sd) else None


def launch_dir() -> Path:
    """Where this session was launched: $CLAUDE_PROJECT_DIR, else the logical $PWD (a stale one gives the real cwd)."""
    env = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if env:
        return _abs(env)
    pwd = os.environ.get("PWD", "")
    if os.path.isabs(pwd):
        try:
            if os.path.samefile(pwd, os.getcwd()):
                return _abs(pwd)
        except OSError:
            return _abs(pwd)
    return _abs(os.getcwd())


def owner_launch_dir(sid: str) -> Path | None:
    """The launch directory recorded on line 3 of the session's binding, or None (old binding, unreadable)."""
    try:
        lines = _binding(sid).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    return Path(lines[2].strip()) if len(lines) > 2 and os.path.isabs(lines[2].strip()) else None


def own_project(sd: str | Path) -> bool:
    """True when this session was launched in sd's project (the folder's parent)."""
    return launch_dir() == _abs(sd).parent


def _hands_over(sd: str | Path, other: str) -> bool:
    """True when this session may take sd from its live owner without force: launched in sd's project, owner elsewhere."""
    if not own_project(sd):
        return False
    ol = owner_launch_dir(other)
    return ol is not None and _abs(ol) != _abs(sd).parent


def _raw_bound(sid: str) -> Path | None:
    t = _target(sid)
    if t is None or not t.is_dir() or owner(t) not in (None, sid):
        return None
    return t


def bound(sid: str | None = None) -> Path | None:
    """The .superlite folder bound to the session, while it exists, no other session took it over and it lies outside the plugin; else None."""
    sid = sid or session_id()
    if not sid:
        return None
    t = _raw_bound(sid)
    return None if t is None or in_plugin(t) else t


def has_run(sd: str | Path) -> bool:
    """True when the .superlite folder sd holds a run marker (stable.json, prime.md or pool.json)."""
    return any((Path(sd) / m).is_file() for m in RUN_MARKERS)


def run_markers(sd: str | Path) -> list[str]:
    """The names of ACTIVE_MARKERS that are files in sd, in ACTIVE_MARKERS order."""
    return [m for m in ACTIVE_MARKERS if (Path(sd) / m).is_file()]


def linked_worktree(top: str | Path) -> bool:
    """True when top/.git is a file whose gitdir is `<common>/worktrees/<name>`: a linked worktree. A submodule or a
    separate-git-dir checkout also has a `.git` file but points elsewhere (#225); a folder, garbage or no `.git` give False."""
    try:
        text = (Path(top) / ".git").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:  # a folder, or nothing
        return False
    gd = text.partition(":")[2].strip() if text.startswith("gitdir:") else ""
    return gd.replace(chr(92), "/").rstrip("/").rsplit("/", 2)[-2:-1] == ["worktrees"]


def worktree_top(path: str | Path = ".") -> Path | None:
    """The nearest `.git` holder at or above path when it is a linked worktree, else None."""
    top = git_root(path)
    return top if top is not None and linked_worktree(top) else None


def worktree_run() -> Path | None:
    """The `.superlite` of the linked worktree the cwd is in, while it holds a run marker; else None. A main checkout,
    a submodule, a folder outside git and a worktree with no run give None."""
    top = worktree_top(".")
    if top is None:
        return None
    sd = top / ".superlite"
    return sd if has_run(sd) else None


def foreign_worktree(sd: str | Path) -> Path | None:
    """The cwd's worktree top when the cwd is in a linked worktree and sd lies outside it, else None.
    The session's private folder always passes; paths compare logical, then resolved (symlinks)."""
    top = worktree_top(".")
    if top is None:
        return None
    s = _abs(sd)
    sid = session_id()
    if sid and s == _abs(private_dir(sid)):
        return None
    for c, p in ((s, top), (s.resolve(), top.resolve())):
        if c == p or p in c.parents:
            return None
    return top


def for_plan(plan: str | Path) -> Path:
    """The run folder of an explicit plan: its `.superlite` (`plan_dir`) once that holds a run marker, else what `resolve()`
    names, so a plan whose run has not started keeps the session's folder (#178), unless that is a binding into another
    worktree: then the plan's own folder (#224)."""
    sd = plan_dir(plan)
    if has_run(sd):
        return sd
    r = resolve(strict=False)
    if not state_env() and foreign_worktree(r) is not None:
        return sd
    return r


def default_dir() -> Path:
    """The state folder a bare `.superlite` default names (#1131): `resolve(strict=False)`, or the cwd's own folder where
    resolve() would raise Foreign (the #224 rule of `for_plan`)."""
    r = resolve(strict=False)
    if not state_env() and foreign_worktree(r) is not None:
        return plan_dir(".superlite")
    return r


def default_root() -> Path:
    """The project root a bare `.` default names (#1131): `.`, unless ./.superlite lies in the plugin; then the folder
    holding default_dir(), and a refusal when that is the session's private folder (no project is known)."""
    if not in_plugin(_abs(".superlite")):
        return Path(".")
    sd = default_dir()
    if private(sd):
        _refuse(_abs(".superlite"))
    return _abs(sd).parent


def resolve(plan_or_dir: str | Path | None = None, strict: bool = True) -> Path:
    """An explicit plan or folder wins; else $SUPERLITE_STATE_DIR, the cwd's worktree run, the session's binding,
    ./.superlite or the private folder. A binding outside the cwd's linked worktree raises Foreign after one stderr
    line; strict=False follows it (readers, `where`, the #199 check). A variable `state_env` ignores counts as unset,
    and a binding into another project than the cwd's is skipped, the variable set or not (#1221, #1229)."""
    if plan_or_dir is not None:
        return plan_dir(plan_or_dir)
    env = state_env()
    if env:
        if in_plugin(env):
            _refuse(env)
        return _abs(env)
    w = worktree_run()
    if w is not None:
        return w
    b = bound()
    if b is not None and foreign_project(b) is not None:  # a binding into another project, the variable set or not (#1229)
        b = None
    if b is not None:
        top = foreign_worktree(b) if strict else None
        if top is not None:
            e = Foreign(b, top)
            print(e.line, file=sys.stderr)
            raise e
        return b
    sid = session_id()
    if in_plugin(_abs(".superlite")):
        return _outside_plugin(sid)
    other = live_owner(".superlite", sid) if sid else None
    if sid and other and not _hands_over(".superlite", other):  # ./.superlite is another session's run
        return private_dir(sid)
    return Path(".superlite")


def pool_path() -> str:
    """Default pool file: pool.json in the folder `resolve` names, so a cwd reset to the launch folder keeps the run's pool."""
    return str(resolve() / "pool.json")


def ledger_path() -> str:
    """Default ledger: progress.md in the folder `resolve` names, as `pool_path` (#87)."""
    return str(resolve() / "progress.md")


def incident_log() -> str:
    """Default incident log: incidents.jsonl in the folder `resolve` names, as `pool_path` (#87)."""
    return str(resolve() / "incidents.jsonl")


def _prune(now: float) -> None:
    try:
        entries = list((home() / "sessions").iterdir())
    except OSError:
        return
    for f in entries:
        try:
            if f.is_file() and now - f.stat().st_mtime > PRUNE_S:
                f.unlink()
        except OSError:
            pass


def register_bind_hook(hook: Callable[[Path, str, Path], None]) -> None:
    """Have `bind` call hook(sd, sid, old) after a session moved from the folder old to sd. A layer above registers what
    follows its session there (the fleet does, #580); a hook that raises never fails the binding."""
    if hook not in _BIND_HOOKS:
        _BIND_HOOKS.append(hook)


def _move_gate(old: Path, new: Path) -> None:
    """A gate still pending in the session's previous folder moves to the new one (never over an existing gate)."""
    if (new / GATE_FILES[0]).exists() or not (old / GATE_FILES[0]).is_file():
        return
    for f in GATE_FILES:
        if (old / f).is_file():
            (old / f).replace(new / f)


def bind(sd: str | Path, sid: str | None = None, force: bool = False) -> str | None:
    """Bind the session to sd (its binding file and sd/session); returns the session id, or None without one or when
    the binding cannot be written (a warning on stderr). A session that moved runs the registered bind hooks. Raises Owned when another live session owns sd (unless force)."""
    sid = sid or session_id()
    if not sid:
        return None
    sd = _abs(sd)
    if in_plugin(sd):
        _refuse(sd)
    other = live_owner(sd, sid)
    if other and not force and _hands_over(sd, other):  # an owner launched elsewhere hands the folder to its own project
        other = None
    if other and not force:
        raise Owned(f"{sd} belongs to session {other}; pass --plan with your own worktree's plan, "
                    "or take it over with `sl orchestrator bind --force`")
    try:
        sd.mkdir(parents=True, exist_ok=True)
        old = _raw_bound(sid)
        if old is not None and _abs(old) != sd:  # the session moved: its pending gate comes along
            _move_gate(old, sd)
            if owner(old) == sid:
                (old / OWNER).unlink(missing_ok=True)
        (sd / OWNER).write_text(sid + "\n", encoding="utf-8")
        f = _binding(sid)
        f.parent.mkdir(parents=True, exist_ok=True)
        _prune(time.time())
        pid = os.environ.get("CLAUDE_PID", "")  # line 2: the Claude process, so /clear can hand the binding on
        f.write_text(sd.as_posix() + "\n" + (pid if pid.isdigit() else "") + "\n" + launch_dir().as_posix() + "\n", encoding="utf-8")  # line 3: launch dir; forward slashes for bash
    except OSError as e:  # a read-only home must not stop the run
        print(f"superlite: session binding not written ({e}); hooks fall back to the launch directory", file=sys.stderr)
        return None
    if old is not None and _abs(old) != sd:
        for hook in _BIND_HOOKS:
            try:
                hook(sd, sid, old)
            except Exception:  # noqa: BLE001 | what cannot follow must not fail the binding
                pass
    return sid


def unbind(sd: str | Path, sid: str | None = None) -> None:
    """Release sd: drop sd/session when this session (or nobody) owns it, and the session's binding when it points at sd."""
    sid = sid or session_id()
    sd = _abs(sd)
    if owner(sd) in (None, sid):  # never another session's folder
        (sd / OWNER).unlink(missing_ok=True)
    t = _target(sid) if sid else None
    if sid and t is not None and _abs(t) == sd:
        _binding(sid).unlink(missing_ok=True)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("where")
    w.add_argument("--plan")
    a = ap.parse_args(argv)
    sd = resolve(a.plan, strict=False)
    env = "" if a.plan else state_env()
    if a.plan:
        how = "plan"
    elif env:
        how = "SUPERLITE_STATE_DIR"
    elif worktree_run() is not None:
        how = "worktree run"
    else:
        b = bound()
        how = "session binding" if b is not None and _abs(b) == _abs(sd) else "current directory"
        if how == "current directory" and in_plugin(_abs(".superlite")):
            how = "cwd inside the plugin; " + ("private folder" if private(sd) else "session project")
        skipped = foreign_project(b) if b is not None and how != "session binding" else None
        if b is not None and skipped is not None:
            how += f"; session binding {_abs(b)} skipped: cwd is in another project {skipped}"
        top = foreign_worktree(sd) if how == "session binding" else None
        if top is not None:
            how += f"; foreign: cwd is in worktree {top}, writers refuse it"
    value = os.environ.get("SUPERLITE_STATE_DIR", "")
    if value and not a.plan and not env:
        how += f"; SUPERLITE_STATE_DIR ignored: cwd is in another project {foreign_project(value)}"
    print(f"{_abs(sd)} ({how})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
