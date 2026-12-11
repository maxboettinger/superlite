"""Which .superlite folder a hook call uses, judged from the hook input: the order of hooks/superlite-state.sh.

    1. $SUPERLITE_STATE_DIR, ignored while the cwd is in another project than that folder;
    2. the run of the linked worktree the cwd is in, while its .superlite holds a run marker;
    3. the session's binding (<home>/sessions/<session_id>), while that folder exists, names no other session and lies in
       this project;
    4. <CLAUDE_PROJECT_DIR, else the input's cwd, else $PWD>/.superlite; after step 1 or 3 rejected a folder (#1812) the
       input cwd's .superlite, or the session's launch folder's when the cwd lies in the plugin's skills; either way
       unless another live session owns it.

Another project for steps 1 and 3 (core.state.foreign_project): the cwd and the folder lie in two git checkouts, or
the cwd lies outside git as a probe folder with its own .superlite, away from the session's launch folder (#1812).

`resolve(raw)` gives (sd, proj, env) or None for a folder another session owns. Paths are compared as strings first and
resolved only when that does not settle it, as the shell version does.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from typing import NamedTuple

from superlite.core import state as core_state
from superlite.hooks.base import S, env, first_line, lower, pwd

MARKERS = ("stable.json", "prime.md", "pool.json")
RUN_FILES = ("orchestrator.json", "backlog.json", "stable.json", "prime.md", "pool.json", "inline-flow.json")
_CWD = re.compile('"cwd"' + S + "*:" + S + r'*"((?:[^"\\]|\\.)*)"')
_DRIVE = re.compile(r"^[A-Za-z]:/")


class State(NamedTuple):
    sd: str
    proj: str
    env: str


def home() -> str:
    return env("SUPERLITE_HOME") or env("HOME") + "/.superlite"


def trim(v: str) -> str:
    v = v.replace("\\", "/")
    while v.endswith("/") and v != "/":
        v = v[:-1]
    return v


def norm(p: str) -> str:
    """An absolute path with //, . and .. collapsed by string operations."""
    pre = ""
    p = p + "/"
    if re.match(r"^[A-Za-z]:/", p):
        pre, p = p[:2], p[2:]
    out = ""
    for seg in p.split("/")[:-1]:
        if seg in ("", "."):
            continue
        if seg == "..":
            out = out.rsplit("/", 1)[0] if "/" in out else out
        else:
            out += "/" + seg
    return pre + (out or "/")


def _input_cwd(raw: str) -> str:
    m = _CWD.search(raw)
    return str(m.group(1)).replace("\\\\", "/") if m else ""


def launch(raw: str) -> str:
    v = env("CLAUDE_PROJECT_DIR") or _input_cwd(raw) or pwd()
    return trim(v)


def call_cwd(raw: str) -> str:
    return trim(_input_cwd(raw) or env("CLAUDE_PROJECT_DIR") or pwd())


def top(p: str) -> str:
    """The nearest folder holding .git at or above P, else ""."""
    d = p
    if not os.path.isdir(d):
        d = d.rsplit("/", 1)[0] if "/" in d else d
    while True:
        if os.path.exists(d + "/.git"):
            return d or "/"
        if not d or ("/" not in d):
            return ""
        d = d.rsplit("/", 1)[0]


def common(t: str) -> tuple[str, str]:
    """(common dir, own git dir) of the checkout at T, read from .git as the shell does; ("", "") when unreadable."""
    t = t[:-1] if t.endswith("/") else t
    if os.path.isdir(t + "/.git"):
        return t + "/.git", t + "/.git"
    line = first_line(t + "/.git")
    if not line.startswith("gitdir:"):
        return "", ""
    gd = trim(line[len("gitdir:"):].strip(" \t\n\r\f\v"))
    if not (gd.startswith("/") or _DRIVE.match(gd)):
        gd = t + "/" + gd
    if os.path.isfile(gd + "/commondir"):
        c = trim(first_line(gd + "/commondir").rstrip(" \t\n\r\f\v"))
        return (c if c.startswith("/") or _DRIVE.match(c) else gd + "/" + c), gd
    up = gd.rsplit("/", 1)[0]
    return (up.rsplit("/", 1)[0] if up.rsplit("/", 1)[-1] == "worktrees" else gd), gd


def real(p: str) -> str:
    """P with symlinks resolved: the nearest existing folder's physical path plus the rest ("" when unreadable)."""
    if not p:
        return ""
    d, rest = p, ""
    while d and not os.path.isdir(d) and "/" in d:
        rest = "/" + d.rsplit("/", 1)[1] + rest
        d = d.rsplit("/", 1)[0]
    d = d or "/"
    if not os.path.isdir(d) or not os.access(d, os.X_OK):
        return ""
    return norm(os.path.realpath(d).rstrip("/") + rest)


def _same(t: str, proj: str, repos: str, mine: str, theirs: str, cwd: str) -> bool:
    nc = bool(_DRIVE.match(t) or _DRIVE.match(cwd))
    f: Callable[[str], str] = lower if nc else (lambda s: s)
    if f(t) == f(proj) or f(t.rsplit("/", 1)[0] if "/" in t else t) == f(repos):
        return True
    if mine and theirs:
        th = theirs[:-1] if theirs.endswith("/") else theirs
        return f(mine) == f(theirs) or f(mine).startswith(f(th) + "/")
    return False


def _eq(a: str, b: str) -> bool:
    """A == B; letter case is ignored when either is a drive-letter path."""
    return lower(a) == lower(b) if _DRIVE.match(a) or _DRIVE.match(b) else a == b


def _links(p: str, q: str) -> bool:
    """True when a folder of P below the part P shares with Q is a symlink."""
    while not (q + "/").startswith(p + "/"):
        if os.path.islink(p):
            return True
        if "/" not in p:
            return False
        p = p.rsplit("/", 1)[0]
    return False


def _apart(a: str, b: str) -> bool:
    """True when the normalized absolute paths A and B differ, logical and resolved (resolved only across a symlink)."""
    if _eq(a, b):
        return False
    if not (_links(a, b) or _links(b, a)):
        return True
    return not _eq(real(a), real(b))


def _session_project() -> str:
    """The session's launch folder as core.state.session_project gives it, "" when none is usable."""
    p = core_state.session_project()
    return "" if p is None else norm(trim(str(p)))


def _probe(cwd: str, sd: str, home_dir: str) -> bool:
    """True when CWD (outside git) is a probe folder: CWD/.superlite is a folder that is neither SD nor HOME_DIR, and the
    launch folder is known and is not CWD."""
    own = cwd + "/.superlite"
    if not os.path.isdir(own):
        return False
    launch_dir = _session_project()
    return bool(launch_dir) and _apart(cwd, launch_dir) and _apart(own, sd) and _apart(own, home_dir)


def foreign(raw: str, sd: str, sessions: str) -> str:
    """The cwd's checkout top when it is another project than the state folder SD, else ""."""
    cwd = call_cwd(raw)
    if not (cwd.startswith("/") or _DRIVE.match(cwd)):
        return ""
    cwd = norm(cwd)
    if not os.path.isdir(cwd):
        return ""
    sd, base = norm(trim(sd)), norm(sessions)
    if sd == base or sd.startswith(base + "/"):
        return ""
    t = top(cwd)
    if not t:  # outside git: a probe folder with its own .superlite, away from the launch folder (#1812)
        return cwd if _probe(cwd, sd, base.rsplit("/", 1)[0]) else ""
    proj = top(sd)
    if not proj or t == proj:
        return ""
    mine, _ = common(t)
    theirs, _ = common(proj)
    lmine, ltheirs = (norm(mine) if mine else ""), (norm(theirs) if theirs else "")
    if _same(t, proj, sd.rstrip("/") + "/repos", lmine, ltheirs, cwd):
        return ""
    rsd, rbase = real(sd), real(base)
    if rsd == rbase or rsd.startswith(rbase + "/"):
        return ""
    if _same(real(t), real(proj), real(sd + "/repos"), real(mine), real(theirs), cwd):
        return ""
    return t


def worktree_run(raw: str) -> str:
    d = call_cwd(raw)
    if not d.startswith("/"):
        return ""
    while True:
        if os.path.exists(d + "/.git"):
            if not os.path.isfile(d + "/.git"):
                return ""
            for m in MARKERS:
                if os.path.isfile(f"{d}/.superlite/{m}"):
                    return d + "/.superlite"
            return ""
        if not d or d == "/" or "/" not in d:
            return ""
        d = d.rsplit("/", 1)[0]


def _rejected_proj(raw: str) -> str:
    """The project after a rejection, as core.state.resolve picks it: the input's cwd, or the session's launch folder
    (else the launch directory) when the cwd lies in the plugin's skills folder (#1812)."""
    c = call_cwd(raw)
    if not (c.startswith("/") or _DRIVE.match(c)):
        return c
    c = norm(c)
    if not core_state.in_plugin(c):
        return c
    return _session_project() or launch(raw)


def resolve(raw: str) -> State | None:
    sessions = trim(home() + "/sessions")
    sd = sd_env = ""
    rejected = False  # step 1 or 3 named a folder of another project
    if env("SUPERLITE_STATE_DIR"):
        sd_env = trim(env("SUPERLITE_STATE_DIR"))
        if not (sd_env.startswith("/") or _DRIVE.match(sd_env)):
            sd_env = pwd() + "/" + sd_env
        if foreign(raw, sd_env, sessions):
            sd_env, rejected = "", True
    if sd_env:
        sd = sd_env
    else:
        m = re.search('"session_id"' + S + "*:" + S + r'*"([A-Za-z0-9_-]{1,128})"', raw)
        sid = m.group(1) if m else ""
        sd = worktree_run(raw)
        if not sd and sid:
            line = first_line(f"{sessions}/{sid}")
            if line and os.path.isdir(line):
                sd = line
                owner = first_line(sd + "/session")
                if owner and owner != sid:
                    sd = ""
                if sd and foreign(raw, sd, sessions):
                    sd, rejected = "", True
        if not sd:
            proj = _rejected_proj(raw) if rejected else launch(raw)
            sd = proj + "/.superlite"
            o = first_line(sd + "/session")
            if sid and o and o != sid and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", o):
                a = trim(first_line(f"{sessions}/{o}"))
                if (a.startswith("/") or _DRIVE.match(a)) and lower(norm(a)) == lower(norm(sd)):  # a live owner's binding names this folder
                    return None
            return State(sd, proj, "")
    sd = trim(sd)
    if sd.startswith(sessions + "/"):
        proj = launch(raw)
    else:
        proj = sd.rsplit("/", 1)[0] if "/" in sd else sd
        proj = proj or "/"
    return State(sd, proj, sd_env)


def has_run(sd: str) -> bool:
    return bool(sd) and os.path.isdir(sd) and any(os.path.isfile(f"{sd}/{m}") for m in RUN_FILES)


def active(sd: str) -> bool:
    return any(os.path.isfile(f"{sd}/{m}") for m in MARKERS)


def exclude(proj: str) -> None:
    """Keep PROJ/.superlite out of `git status` (info/exclude); silent on any failure."""
    try:
        x = subprocess.run(["git", "rev-parse", "--git-path", "info/exclude"], cwd=proj, capture_output=True, text=True,
                           check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return
    if not x:
        return
    if not (x.startswith("/") or re.match(r"^[A-Za-z]:", x)):
        x = proj + "/" + x
    try:
        if os.path.isfile(x):
            with open(x, encoding="utf-8", errors="replace") as f:
                if any(ln.rstrip("\r\n") in (".superlite", ".superlite/") for ln in f):
                    return
        os.makedirs(os.path.dirname(x), exist_ok=True)
        with open(x, "a", encoding="utf-8") as f:
            f.write(".superlite/\n")
    except OSError:
        pass


def harness() -> str:
    return core_state.harness_profile()


def harness_file() -> str:
    key = core_state.harness_key(env("T3CODE_THREAD_ID"))
    return f"{home()}/harness/{key}" if env("T3CODE_THREAD_ID") else ""


def t3_probe() -> tuple[str, str]:
    """Ask T3 who this thread is: (t3 | t3-child | t3-unknown, title)."""
    word, title, out = "t3-unknown", "", ""
    binary = env("SUPERLITE_T3_BIN") or env("T3CODE_CLI_PATH") or "t3"
    try:
        with tempfile.TemporaryFile(dir=os.environ.get("TMPDIR") or None) as f:
            try:
                subprocess.run(["perl", "-e", "alarm 2; exec @ARGV", binary, "thread", "show", env("T3CODE_THREAD_ID"), "--json",
                                "--messages", "0"], stdout=f, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass
            f.seek(0)
            out = f.read().decode("utf-8", "replace").split("\0", 1)[0]
    except OSError:
        return word, title
    if re.search('"relationshipToParent"' + S + "*:" + S + '*"subagent"', out):
        word = "t3-child"
    elif re.search('"threadId"' + S + "*:" + S + '*"', out):
        word = "t3"
    m = re.search('"title"' + S + "*:" + S + r'*"((?:[^"\\]|\\.)*)"', out)
    return word, (str(m.group(1)) if m else "")


def harness_write(word: str) -> None:
    f = harness_file()
    if not f:
        return
    tmp = f"{f}.{os.getpid()}"
    try:
        os.makedirs(os.path.dirname(f), exist_ok=True)
    except OSError:
        pass
    try:
        with open(tmp, "w", encoding="utf-8") as h:
            h.write(word + "\n")
        os.replace(tmp, f)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def harness_check() -> str:
    """harness(), after one T3 probe when the cache does not say t3 or t3-child yet."""
    if env("CLAUDE_CODE_ENTRYPOINT") == "t3-code" and not env("SUPERLITE_HARNESS") and not env("SUPERLITE_FLEET_WORKER"):
        f = harness_file()
        if f and first_line(f) not in ("t3", "t3-child"):
            harness_write(t3_probe()[0])
    return harness()
