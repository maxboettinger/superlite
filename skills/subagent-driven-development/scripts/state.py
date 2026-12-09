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
# Complexity notation:
#   d = depth of a path (parents walked), b = bindings in $SUPERLITE_HOME/sessions
from __future__ import annotations  # O(1)

import argparse  # O(1)
import os  # O(1)
import re  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import NoReturn, Sequence  # O(1)

OWNER = "session"  # .superlite/session: the id of the session bound to this folder | O(1)
GATE_FILES = ("orchestrator.json", "human-replies.jsonl")  # a pending gate follows its session to the plan's folder | O(1)
RUN_MARKERS = ("stable.json", "prime.md", "pool.json")  # a .superlite holding one of these is a started run | O(1)
ACTIVE_MARKERS = RUN_MARKERS + ("orchestrator.json", "inline-flow.json")  # files that show a run is active (#671) | O(1)
RUN_STATE = ACTIVE_MARKERS + ("fleet.json", OWNER)  # a state folder holding one of these has run state (#707) | O(1)
PLUGIN_SKILLS = Path(__file__).resolve().parents[2]  # the plugin's skills folder: no state folder lives at or below it (#1116) | O(1)
PRUNE_S = 14 * 24 * 3600  # O(1)
_SID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")  # a session id is also a file name | O(1)
_ENV_SAID: set[tuple[str, Path]] = set()  # (value, cwd top) pairs whose "SUPERLITE_STATE_DIR ignored" line this process printed (#1221) | O(1)


class Owned(Exception):  # O(1)
    """bind refused: another live session owns the folder."""


class Foreign(SystemExit):  # O(1)
    """resolve refused: the session binding names a folder outside the linked worktree the cwd is in (exit 2, `line` says why)."""

    def __init__(self, sd: str | Path, top: str | Path) -> None:  # O(1)
        super().__init__(2)  # O(1)
        self.line = (f"superlite: cwd is in worktree {top}, but the session binding names {sd}; not used. "  # O(1)
                     f"Pass --plan {top}/.superlite for this worktree's run, --plan {sd}, or set SUPERLITE_STATE_DIR")


class Refused(SystemExit):  # O(1)
    """A state folder inside the plugin's skills folder was asked for (exit 2, `line` says why)."""

    def __init__(self, sd: str | Path) -> None:  # O(1)
        super().__init__(2)  # O(1)
        self.line = (f"superlite: {sd} lies inside the superlite plugin ({PLUGIN_SKILLS}); no run state is created there. "  # O(1)
                     f"Run sl from your project folder, or pass --plan <project>/.superlite")


def home() -> Path:  # O(1)
    return Path(os.environ.get("SUPERLITE_HOME") or Path.home() / ".superlite")  # O(1)


def harness_key(thread_id: str) -> str:  # the T3 cache file name for a thread id | O(n)
    raw = thread_id.encode("utf-8", "surrogateescape")  # O(n): the shell works per byte (LC_ALL=C), so do we
    return re.sub(rb"[^A-Za-z0-9_-]", b"_", raw)[:200].decode("ascii")  # O(n)


def harness_profile() -> str:  # which host runs this session: the profile table in the T3 harness plan | O(1)
    env = os.environ  # O(1)
    if env.get("SUPERLITE_FLEET_WORKER"):  # O(1)
        return "fleet-lead" if env.get("SUPERLITE_FLEET_ROLE") == "lead" else "fleet-worker"  # O(1)
    forced = env.get("SUPERLITE_HARNESS", "")  # O(1)
    if forced:  # O(1)
        return forced if forced in ("t3", "t3-child", "t3-unknown") else "claude-code"  # O(1)
    if env.get("CLAUDE_CODE_ENTRYPOINT") != "t3-code":  # O(1)
        return "claude-code"  # O(1)
    key = harness_key(env.get("T3CODE_THREAD_ID", ""))  # O(1)
    if not key:  # O(1)
        return "t3-unknown"  # O(1)
    try:  # O(1)
        first = (home() / "harness" / key).read_text(encoding="utf-8").split("\n", 1)[0].replace("\r", "")  # O(1)
    except (OSError, ValueError):  # O(1)
        return "t3-unknown"  # O(1)
    return first if first in ("t3", "t3-child") else "t3-unknown"  # O(1)


def run_entry_refusal() -> str | None:  # the text a run start prints in a T3 child or unknown thread, else None | O(1)
    profile = harness_profile()  # O(1)
    if profile == "t3-child":  # O(1)
        return ("superlite: this T3 thread is a delegated child; superlite runs start only in a top-level T3 thread. "
                "Do the brief yourself.")  # O(1)
    if profile == "t3-unknown":  # O(1)
        return ("superlite: this T3 thread's identity is unknown (the T3 check failed or has not run yet); "
                "send any message to retry it, or run /clear.")  # O(1)
    return None  # O(1)


def session_id() -> str | None:  # O(1)
    """The session id: $SUPERLITE_SESSION_ID (set by the SessionStart hook), else CLAUDE_CODE_SESSION_ID; else None."""
    for var in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID"):  # O(1) iterations (2)
        sid = os.environ.get(var, "")  # O(1)
        if _SID.match(sid):  # O(1)
            return sid  # O(1)
    return None  # O(1)


def _abs(path: str | Path) -> Path:  # O(d)
    """Absolute, `..` collapsed, symlinks kept: the form Claude Code and the hooks pass around. A relative path joins
    the logical $PWD (os.getcwd() is the physical one) while both name the same folder."""
    p = os.fspath(path)  # O(1)
    pwd = os.environ.get("PWD", "")  # O(1)
    if not os.path.isabs(p) and pwd and os.path.isabs(pwd):  # O(1)
        try:  # O(1)
            if os.path.samefile(pwd, os.getcwd()):  # O(1)
                return Path(os.path.normpath(os.path.join(pwd, p)))  # O(d)
        except OSError:  # O(1)
            pass  # O(1)
    return Path(os.path.abspath(p))  # O(d)


def in_plugin(sd: str | Path) -> bool:  # O(d)
    """True when sd is the plugin's skills folder or lies below it (compared logical, then resolved)."""
    p = _abs(sd)  # O(d)
    if p == PLUGIN_SKILLS or PLUGIN_SKILLS in p.parents:  # O(d)
        return True  # O(1)
    rp, rs = p.resolve(), PLUGIN_SKILLS.resolve()  # O(d)
    return rp == rs or rs in rp.parents  # O(d)


def _refuse(sd: str | Path) -> NoReturn:  # O(d)
    e = Refused(_abs(sd))  # O(d)
    print(e.line, file=sys.stderr)  # O(1)
    raise e  # O(1)


def session_project() -> Path | None:  # O(d)
    """The session's launch folder from $CLAUDE_PROJECT_DIR, else $SUPERLITE_PROJECT_DIR; empty, relative values and
    folders whose `.superlite` lies in the plugin are skipped; None when neither is usable."""
    for var in ("CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR"):  # O(1) iterations (2)
        v = os.environ.get(var, "")  # O(1)
        if v and os.path.isabs(v) and not in_plugin(_abs(v) / ".superlite"):  # O(d)
            return _abs(v)  # O(d)
    return None  # O(1)


def _outside_plugin(sid: str | None) -> Path:  # O(d)
    """The state folder for a cwd inside the plugin: the session project's, unless another live session owns it; then the
    private folder; without a session id Refused."""
    proj = session_project()  # O(d)
    if proj is not None:  # O(1)
        cand = proj / ".superlite"  # O(1)
        other = live_owner(cand, sid) if sid else None  # O(d)
        if not other or _hands_over(cand, other):  # O(d)
            return cand  # O(1)
    if sid:  # O(1)
        return private_dir(sid)  # O(1)
    _refuse(_abs(".superlite"))  # O(d)


def git_root(path: str | Path) -> Path | None:  # O(d)
    """The nearest folder at or above path holding `.git` (a directory, or a worktree's file), or None."""
    p = _abs(path)  # O(d)
    if not p.is_dir():  # O(1)
        p = p.parent  # O(1)
    for d in (p, *p.parents):  # O(d) iterations
        if (d / ".git").exists():  # O(1)
            return d  # O(1)
    return None  # O(1)


def common_dir(top: str | Path) -> Path | None:  # O(d)
    """The git common dir of the checkout at top, read from `.git` without running git: the folder itself, or what a
    `gitdir:` file leads to (its `commondir`, else the folder above `worktrees/<name>`, else the gitdir); else None."""
    dot = Path(top) / ".git"  # O(1)
    if dot.is_dir():  # O(1)
        return dot.resolve()  # O(d)
    try:  # O(1)
        text = dot.read_text(encoding="utf-8", errors="replace").strip()  # O(1)
    except OSError:  # O(1)
        return None  # O(1)
    if not text.startswith("gitdir:"):  # O(1)
        return None  # O(1)
    gd = Path(top) / text.partition(":")[2].strip()  # an absolute gitdir replaces top | O(1)
    try:  # O(1)
        return (gd / (gd / "commondir").read_text(encoding="utf-8", errors="replace").strip()).resolve()  # O(d)
    except OSError:  # no commondir: a submodule, or a tree git has not written in full | O(1)
        return (gd.parent.parent if gd.parent.name == "worktrees" else gd).resolve()  # O(d)


def foreign_project(sd: str | Path) -> Path | None:  # O(d)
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
    try:  # O(1)
        cwd, top = _abs("."), git_root(".")  # O(d)
    except OSError:  # a deleted cwd lies in no checkout | O(1)
        return None  # O(1)
    if private(sd):  # O(d)
        return None  # O(1)
    if top is None:  # O(1)
        own = cwd / ".superlite"  # O(1)
        if not own.is_dir() or own in (_abs(sd), _abs(home())):  # O(d)
            return None  # O(1)
        launch = session_project()  # O(d)
        if launch is None or cwd in (launch, launch.resolve()) or cwd.resolve() == launch.resolve():  # the launch folder itself, or unknown: keep | O(d)
            return None  # O(1)
        return None if own.resolve() in (_abs(sd).resolve(), _abs(home()).resolve()) else cwd  # O(d)
    proj = git_root(sd)  # O(d)
    if proj is None:  # O(1)
        return None  # O(1)
    repos = _abs(sd) / "repos"  # O(d)
    for c, p, r in ((top, proj, repos), (top.resolve(), proj.resolve(), repos.resolve())):  # O(1) iterations (2)
        if c == p or c.parent == r:  # O(1)
            return None  # O(1)
    mine, theirs = common_dir(top), common_dir(proj)  # O(d)
    if mine is not None and theirs is not None and (mine == theirs or theirs in mine.parents):  # O(d)
        return None  # O(1)
    return top  # O(1)


def state_env() -> str:  # O(d)
    """$SUPERLITE_STATE_DIR as given while it is honoured; "" when unset, empty, or inherited into another project, which
    prints one stderr line per process for each (value, cwd top) pair (#1221)."""
    value = os.environ.get("SUPERLITE_STATE_DIR", "")  # O(1)
    if not value:  # O(1)
        return ""  # O(1)
    top = foreign_project(value)  # O(d)
    if top is None:  # O(1)
        return value  # O(1)
    if (value, top) not in _ENV_SAID:  # O(1)
        _ENV_SAID.add((value, top))  # O(1)
        sd = _abs(value)  # O(d)
        print(f"superlite: SUPERLITE_STATE_DIR {sd} belongs to {git_root(sd) or sd.parent}; the cwd is in another project ({top}), "  # O(d)
              f"so it is ignored. Pass --plan {sd} to use it (#1221)", file=sys.stderr)
    return ""  # O(1)


def plan_dir(plan_or_dir: str | Path) -> Path:  # O(d)
    """The .superlite folder for an explicit plan, review plan, project folder or .superlite folder; never one inside the plugin (#1116)."""
    if os.path.normpath(os.fspath(plan_or_dir)) == ".superlite" and in_plugin(_abs(plan_or_dir)):  # O(d)
        return _outside_plugin(session_id())  # O(d)
    r = _plan_dir(plan_or_dir)  # O(d)
    if in_plugin(r):  # O(d)
        _refuse(r)  # O(d)
    return r  # O(1)


def _plan_dir(plan_or_dir: str | Path) -> Path:  # O(d)
    bare = os.path.normpath(os.fspath(plan_or_dir)) == ".superlite"  # the bare value walks up to the nearest run (#707) | O(1)
    p = _abs(plan_or_dir)  # O(d)
    if p.name == ".superlite":  # O(1)
        if bare:  # O(1)
            top = git_root(p.parent)  # O(d)
            for d in (p.parent, *p.parent.parents):  # O(d) iterations
                if holds_run_state(d / ".superlite"):  # O(1)
                    return d / ".superlite"  # O(1)
                if d == top or top is None:  # never leaves the checkout's top; outside a checkout only the current folder | O(1)
                    break  # O(1)
        return p  # O(1)
    if p.is_dir():  # O(1)
        return p / ".superlite"  # O(1)
    root = p.parent  # O(1)
    if root.name == ".superlite":  # O(1)
        return root  # O(1)
    top = git_root(root)  # O(d)
    if top is not None:  # O(1)
        for d in (root, *root.parents):  # nearest `docs` ancestor below the toplevel: a monorepo's app | O(d)
            if d == top:  # O(1)
                break  # O(1)
            if d.name == "docs":  # O(1)
                return d.parent / ".superlite"  # O(1)
        return top / ".superlite"  # O(1)
    if root.name == "plans" and root.parent.name == "docs":  # O(1)
        return root.parent.parent / ".superlite"  # O(1)
    return root / ".superlite"  # O(1)


def holds_run_state(sd: str | Path) -> bool:  # O(1)
    """Whether the state folder sd holds a plan, pool, prime, orchestrator, inline-flow, fleet or session file."""
    return any((Path(sd) / m).is_file() for m in RUN_STATE)  # O(1) iterations (7)


def _binding(sid: str) -> Path:  # O(1)
    return home() / "sessions" / sid  # O(1)


def private_dir(sid: str) -> Path:  # O(1)
    """The session's own folder, for state set before any plan while ./.superlite belongs to another session."""
    return home() / "sessions" / f"{sid}.d" / ".superlite"  # O(1)


def private(sd: str | Path) -> bool:  # O(d)
    """True when sd lies at or under <superlite home>/sessions: a session's private state folder (#1088)."""
    p, base = _abs(sd), _abs(home() / "sessions")  # O(d)
    if p == base or base in p.parents:  # O(d)
        return True  # O(1)
    rp, rb = Path(sd).resolve(), base.resolve()  # O(d)
    return rp == rb or rb in rp.parents  # O(d)


def project(sd: str | Path) -> Path:  # O(d)
    """The project a run folder belongs to: a private folder takes the launch folder's git root (#1088), else sd's git root or its parent."""
    if private(sd):  # the private check comes first, so a home inside a checkout still gives the launch project | O(d)
        launch = _abs(os.environ.get("CLAUDE_PROJECT_DIR") or ".")  # O(d)
        return git_root(launch) or launch  # O(d)
    return git_root(sd) or Path(sd).parent  # O(d)


def _target(sid: str) -> Path | None:  # O(1)
    try:  # O(1)
        lines = _binding(sid).read_text(encoding="utf-8").splitlines()  # O(1)
        target = Path(lines[0].strip()) if lines else Path()  # O(1)
    except OSError:  # O(1)
        return None  # O(1)
    return target if target.is_absolute() else None  # O(1)


def owner(sd: str | Path) -> str | None:  # O(1)
    """The session id recorded in sd/session, or None."""
    try:  # O(1)
        sid = (Path(sd) / OWNER).read_text(encoding="utf-8").strip()  # O(1)
    except OSError:  # O(1)
        return None  # O(1)
    return sid or None  # O(1)


def live_owner(sd: str | Path, sid: str | None = None) -> str | None:  # O(d)
    """Another session that owns sd and is still bound to it, or None (no owner, this session, or a stale owner)."""
    o = owner(sd)  # O(1)
    if not o or o == (sid or session_id()) or not _SID.match(o):  # O(1)
        return None  # O(1)
    t = _target(o)  # O(1)
    return o if t is not None and _abs(t) == _abs(sd) else None  # O(d)


def launch_dir() -> Path:  # O(d)
    """Where this session was launched: $CLAUDE_PROJECT_DIR, else the logical $PWD (a stale one gives the real cwd)."""
    env = os.environ.get("CLAUDE_PROJECT_DIR", "")  # O(1)
    if env:  # O(1)
        return _abs(env)  # O(d)
    pwd = os.environ.get("PWD", "")  # O(1)
    if os.path.isabs(pwd):  # O(1)
        try:  # O(1)
            if os.path.samefile(pwd, os.getcwd()):  # O(1)
                return _abs(pwd)  # O(d)
        except OSError:  # O(1)
            return _abs(pwd)  # O(d)
    return _abs(os.getcwd())  # O(d)


def owner_launch_dir(sid: str) -> Path | None:  # O(1)
    """The launch directory recorded on line 3 of the session's binding, or None (old binding, unreadable)."""
    try:  # O(1)
        lines = _binding(sid).read_text(encoding="utf-8").splitlines()  # O(1)
    except OSError:  # O(1)
        return None  # O(1)
    return Path(lines[2].strip()) if len(lines) > 2 and os.path.isabs(lines[2].strip()) else None  # O(1)


def own_project(sd: str | Path) -> bool:  # O(d)
    """True when this session was launched in sd's project (the folder's parent)."""
    return launch_dir() == _abs(sd).parent  # O(d)


def _hands_over(sd: str | Path, other: str) -> bool:  # O(d)
    """True when this session may take sd from its live owner without force: launched in sd's project, owner elsewhere."""
    if not own_project(sd):  # O(d)
        return False  # O(1)
    ol = owner_launch_dir(other)  # O(1)
    return ol is not None and _abs(ol) != _abs(sd).parent  # O(d)


def _raw_bound(sid: str) -> Path | None:  # O(1)
    t = _target(sid)  # O(1)
    if t is None or not t.is_dir() or owner(t) not in (None, sid):  # O(1)
        return None  # O(1)
    return t  # O(1)


def bound(sid: str | None = None) -> Path | None:  # O(d)
    """The .superlite folder bound to the session, while it exists, no other session took it over and it lies outside the plugin; else None."""
    sid = sid or session_id()  # O(1)
    if not sid:  # O(1)
        return None  # O(1)
    t = _raw_bound(sid)  # O(1)
    return None if t is None or in_plugin(t) else t  # O(d)


def has_run(sd: str | Path) -> bool:  # O(1)
    """True when the .superlite folder sd holds a run marker (stable.json, prime.md or pool.json)."""
    return any((Path(sd) / m).is_file() for m in RUN_MARKERS)  # O(1) iterations (3)


def run_markers(sd: str | Path) -> list[str]:  # O(1)
    """The names of ACTIVE_MARKERS that are files in sd, in ACTIVE_MARKERS order."""
    return [m for m in ACTIVE_MARKERS if (Path(sd) / m).is_file()]  # O(1) iterations (5)


def linked_worktree(top: str | Path) -> bool:  # O(1)
    """True when top/.git is a file whose gitdir is `<common>/worktrees/<name>`: a linked worktree. A submodule or a
    separate-git-dir checkout also has a `.git` file but points elsewhere (#225); a folder, garbage or no `.git` give False."""
    try:  # O(1)
        text = (Path(top) / ".git").read_text(encoding="utf-8", errors="replace").strip()  # O(1)
    except OSError:  # a folder, or nothing | O(1)
        return False  # O(1)
    gd = text.partition(":")[2].strip() if text.startswith("gitdir:") else ""  # O(1)
    return gd.replace(chr(92), "/").rstrip("/").rsplit("/", 2)[-2:-1] == ["worktrees"]  # O(1)


def worktree_top(path: str | Path = ".") -> Path | None:  # O(d)
    """The nearest `.git` holder at or above path when it is a linked worktree, else None."""
    top = git_root(path)  # O(d)
    return top if top is not None and linked_worktree(top) else None  # O(d)


def worktree_run() -> Path | None:  # O(d)
    """The `.superlite` of the linked worktree the cwd is in, while it holds a run marker; else None. A main checkout,
    a submodule, a folder outside git and a worktree with no run give None."""
    top = worktree_top(".")  # O(d)
    if top is None:  # O(1)
        return None  # O(1)
    sd = top / ".superlite"  # O(1)
    return sd if has_run(sd) else None  # O(1)


def foreign_worktree(sd: str | Path) -> Path | None:  # O(d)
    """The cwd's worktree top when the cwd is in a linked worktree and sd lies outside it, else None.
    The session's private folder always passes; paths compare logical, then resolved (symlinks)."""
    top = worktree_top(".")  # O(d)
    if top is None:  # O(1)
        return None  # O(1)
    s = _abs(sd)  # O(d)
    sid = session_id()  # O(1)
    if sid and s == _abs(private_dir(sid)):  # O(d)
        return None  # O(1)
    for c, p in ((s, top), (s.resolve(), top.resolve())):  # O(1) iterations (2)
        if c == p or p in c.parents:  # O(d)
            return None  # O(1)
    return top  # O(1)


def for_plan(plan: str | Path) -> Path:  # O(d)
    """The run folder of an explicit plan: its `.superlite` (`plan_dir`) once that holds a run marker, else what `resolve()`
    names, so a plan whose run has not started keeps the session's folder (#178), unless that is a binding into another
    worktree: then the plan's own folder (#224)."""
    sd = plan_dir(plan)  # O(d)
    if has_run(sd):  # O(1)
        return sd  # O(1)
    r = resolve(strict=False)  # O(d)
    if not state_env() and foreign_worktree(r) is not None:  # O(d)
        return sd  # O(1)
    return r  # O(1)


def default_dir() -> Path:  # O(d)
    """The state folder a bare `.superlite` default names (#1131): `resolve(strict=False)`, or the cwd's own folder where
    resolve() would raise Foreign (the #224 rule of `for_plan`)."""
    r = resolve(strict=False)  # O(d)
    if not state_env() and foreign_worktree(r) is not None:  # O(d)
        return plan_dir(".superlite")  # O(d)
    return r  # O(1)


def default_root() -> Path:  # O(d)
    """The project root a bare `.` default names (#1131): `.`, unless ./.superlite lies in the plugin; then the folder
    holding default_dir(), and a refusal when that is the session's private folder (no project is known)."""
    if not in_plugin(_abs(".superlite")):  # O(d)
        return Path(".")  # O(1)
    sd = default_dir()  # O(d)
    if private(sd):  # O(d)
        _refuse(_abs(".superlite"))  # O(d)
    return _abs(sd).parent  # O(d)


def resolve(plan_or_dir: str | Path | None = None, strict: bool = True) -> Path:  # O(d)
    """An explicit plan or folder wins; else $SUPERLITE_STATE_DIR, the cwd's worktree run, the session's binding,
    ./.superlite or the private folder. A binding outside the cwd's linked worktree raises Foreign after one stderr
    line; strict=False follows it (readers, `where`, the #199 check). A variable `state_env` ignores counts as unset,
    and a binding into another project than the cwd's is skipped, the variable set or not (#1221, #1229)."""
    if plan_or_dir is not None:  # O(1)
        return plan_dir(plan_or_dir)  # O(d)
    env = state_env()  # O(d)
    if env:  # O(1)
        if in_plugin(env):  # O(d)
            _refuse(env)  # O(d)
        return _abs(env)  # O(d)
    w = worktree_run()  # O(d)
    if w is not None:  # O(1)
        return w  # O(1)
    b = bound()  # O(d)
    if b is not None and foreign_project(b) is not None:  # a binding into another project, the variable set or not (#1229) | O(d)
        b = None  # O(1)
    if b is not None:  # O(1)
        top = foreign_worktree(b) if strict else None  # O(d)
        if top is not None:  # O(1)
            e = Foreign(b, top)  # O(1)
            print(e.line, file=sys.stderr)  # O(1)
            raise e  # O(1)
        return b  # O(1)
    sid = session_id()  # O(1)
    if in_plugin(_abs(".superlite")):  # O(d)
        return _outside_plugin(sid)  # O(d)
    other = live_owner(".superlite", sid) if sid else None  # O(d)
    if sid and other and not _hands_over(".superlite", other):  # ./.superlite is another session's run | O(d)
        return private_dir(sid)  # O(1)
    return Path(".superlite")  # O(1)


def pool_path() -> str:  # O(d)
    """Default pool file: pool.json in the folder `resolve` names, so a cwd reset to the launch folder keeps the run's pool."""
    return str(resolve() / "pool.json")  # O(d)


def ledger_path() -> str:  # O(d)
    """Default ledger: progress.md in the folder `resolve` names, as `pool_path` (#87)."""
    return str(resolve() / "progress.md")  # O(d)


def incident_log() -> str:  # O(d)
    """Default incident log: incidents.jsonl in the folder `resolve` names, as `pool_path` (#87)."""
    return str(resolve() / "incidents.jsonl")  # O(d)


def _prune(now: float) -> None:  # O(b)
    try:  # O(1)
        entries = list((home() / "sessions").iterdir())  # O(b)
    except OSError:  # O(1)
        return  # O(1)
    for f in entries:  # O(b) iterations
        try:  # O(1)
            if f.is_file() and now - f.stat().st_mtime > PRUNE_S:  # O(1)
                f.unlink()  # O(1)
        except OSError:  # O(1)
            pass  # O(1)


def _move_gate(old: Path, new: Path) -> None:  # O(1)
    """A gate still pending in the session's previous folder moves to the new one (never over an existing gate)."""
    if (new / GATE_FILES[0]).exists() or not (old / GATE_FILES[0]).is_file():  # O(1)
        return  # O(1)
    for f in GATE_FILES:  # O(1) iterations (2)
        if (old / f).is_file():  # O(1)
            (old / f).replace(new / f)  # O(1)


def bind(sd: str | Path, sid: str | None = None, force: bool = False) -> str | None:  # O(b + d)
    """Bind the session to sd (its binding file and sd/session); returns the session id, or None without one or when
    the binding cannot be written (a warning on stderr). A session that moved takes its fleet along (#580). Raises Owned when another live session owns sd (unless force)."""
    sid = sid or session_id()  # O(1)
    if not sid:  # O(1)
        return None  # O(1)
    sd = _abs(sd)  # O(d)
    if in_plugin(sd):  # O(d)
        _refuse(sd)  # O(d)
    other = live_owner(sd, sid)  # O(d)
    if other and not force and _hands_over(sd, other):  # an owner launched elsewhere hands the folder to its own project | O(d)
        other = None  # O(1)
    if other and not force:  # O(1)
        raise Owned(f"{sd} belongs to session {other}; pass --plan with your own worktree's plan, "  # O(1)
                    "or take it over with `sl orchestrator bind --force`")
    try:  # O(1)
        sd.mkdir(parents=True, exist_ok=True)  # O(1)
        old = _raw_bound(sid)  # O(1)
        if old is not None and _abs(old) != sd:  # the session moved: its pending gate comes along | O(d)
            _move_gate(old, sd)  # O(1)
            if owner(old) == sid:  # O(1)
                (old / OWNER).unlink(missing_ok=True)  # O(1)
        (sd / OWNER).write_text(sid + "\n", encoding="utf-8")  # O(1)
        f = _binding(sid)  # O(1)
        f.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        _prune(time.time())  # O(b)
        pid = os.environ.get("CLAUDE_PID", "")  # line 2: the Claude process, so /clear can hand the binding on | O(1)
        f.write_text(sd.as_posix() + "\n" + (pid if pid.isdigit() else "") + "\n" + launch_dir().as_posix() + "\n", encoding="utf-8")  # line 3: launch dir; forward slashes for bash | O(d)
    except OSError as e:  # a read-only home must not stop the run | O(1)
        print(f"superlite: session binding not written ({e}); hooks fall back to the launch directory", file=sys.stderr)  # O(1)
        return None  # O(1)
    if old is not None and _abs(old) != sd:  # the session moved: its fleet follows (#580) | O(d)
        try:  # O(1)
            import fleet_state  # noqa: E402 | O(1) lazy
            r = fleet_state.follow(sd, sid, fallback=old)  # O(w)
            if r:  # O(1)
                print(r["line"], file=sys.stderr)  # O(1)
        except Exception:  # noqa: BLE001 | a fleet that cannot move must not fail the binding | O(1)
            pass  # O(1)
    return sid  # O(1)


def unbind(sd: str | Path, sid: str | None = None) -> None:  # O(d)
    """Release sd: drop sd/session when this session (or nobody) owns it, and the session's binding when it points at sd."""
    sid = sid or session_id()  # O(1)
    sd = _abs(sd)  # O(d)
    if owner(sd) in (None, sid):  # never another session's folder | O(1)
        (sd / OWNER).unlink(missing_ok=True)  # O(1)
    t = _target(sid) if sid else None  # O(1)
    if sid and t is not None and _abs(t) == sd:  # O(d)
        _binding(sid).unlink(missing_ok=True)  # O(1)


def main(argv: Sequence[str] | None = None) -> int:  # O(d)
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    w = sub.add_parser("where")  # O(1)
    w.add_argument("--plan")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    sd = resolve(a.plan, strict=False)  # O(d)
    env = "" if a.plan else state_env()  # O(d)
    if a.plan:  # O(1)
        how = "plan"  # O(1)
    elif env:  # O(1)
        how = "SUPERLITE_STATE_DIR"  # O(1)
    elif worktree_run() is not None:  # O(d)
        how = "worktree run"  # O(1)
    else:  # O(1)
        b = bound()  # O(d)
        how = "session binding" if b is not None and _abs(b) == _abs(sd) else "current directory"  # O(d)
        if how == "current directory" and in_plugin(_abs(".superlite")):  # O(d)
            how = "cwd inside the plugin; " + ("private folder" if private(sd) else "session project")  # O(d)
        skipped = foreign_project(b) if b is not None and how != "session binding" else None  # O(d)
        if b is not None and skipped is not None:  # O(1)
            how += f"; session binding {_abs(b)} skipped: cwd is in another project {skipped}"  # O(d)
        top = foreign_worktree(sd) if how == "session binding" else None  # O(d)
        if top is not None:  # O(1)
            how += f"; foreign: cwd is in worktree {top}, writers refuse it"  # O(1)
    value = os.environ.get("SUPERLITE_STATE_DIR", "")  # O(1)
    if value and not a.plan and not env:  # O(1)
        how += f"; SUPERLITE_STATE_DIR ignored: cwd is in another project {foreign_project(value)}"  # O(d)
    print(f"{_abs(sd)} ({how})")  # O(d)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
