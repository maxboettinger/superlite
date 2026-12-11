"""Coordinator guard judge: names the project files a Bash or PowerShell command writes and applies the path policy.

Library: judge(command, cwd, project, mode) -> Verdict | None (None: the command is allowed).
CLI: `python3 -I guard_judge.py --mode idle|active|human --project DIR --sd STATE_DIR` reads the hook JSON on stdin, prints
the block message on stderr and exits 2 on a block; every other outcome, an internal error included, exits 0 (fail open,
after a `guard-error` incident); a command it allows, and an internal error, also print
`guard: ok [$SUPERLITE_GUARD_NONCE]` on stdout, which the hook requires before it trusts an exit 0. A NUL in a path or a
spent step or time budget makes the command unknown. Stdlib only.

The walk: `guard_lex.split` gives one Segment per simple command. A directory state (a small set of the directories the
shell may sit in) follows `cd`, `pushd`, `popd`, `cd -` through `&&`/`||` chains; a subshell, a substitution, `bash -c`
and a pipeline get a copy, `eval` and `source /dev/stdin` the shell's own state. Wrappers (env, sudo, nice, timeout,
command, exec, nohup, time, xargs, find -exec) are unwrapped. Targets come from `guard_files` and `guard_tools` and are
resolved against each possible directory, then judged by the path policy.
A readable `for NAME in WORDS; do ...; done` is walked once per word with NAME bound to it; the variable of every other
`for` or `select` loop is unknown. A block on an unknown target names the word the guard could not resolve.
A block's or group's heredoc, here-string or pipe reaches every command inside it (`done <<EOF`, `{ ...; } <<EOF`).
A variable's value is used only when bash would not split it (default IFS or the IFS the command sets) and a value with a
glob is judged as a glob in every mode; `~+`, `~-` and `~` follow PWD, OLDPWD and HOME, `~user` is unknown, and PWD is the
directory the current command runs in.
`rm -r` and `rmdir` also pass a folder git tracks nothing in and no task owns, itself or below (a symlink or hard link below is removed, never followed; `_tree_why` names what still blocks); every block prints a `Refused command:` line naming the innermost command it came from.
`NAME=(words)` is an array assignment: its words run nothing, its substitutions and redirects are judged, NAME is unknown.
A loop is walked again while its variables change (still changing after MAX_DIRS rounds: those variables are unknown), and
a name first assigned in a block or after `&&`/`||` is one possible value, not the value, once that block or chain ends;
the other possible value is the value before the command (unset, so empty, unless the environment holds the name).
`$TMPDIR` reads the hook's environment.
From an unknown shell directory a relative path under `.superlite/` passes (not after an unknown `$VAR/`).
A function definition is the literal `function` command word or a one-word `NAME` segment the text defines with `NAME() {`, so prose in a heredoc body is none.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import stat
import sys
import time
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

if TYPE_CHECKING:  # names needed for types only
    import subprocess
    from collections.abc import Callable, Container, Iterable, Iterator, Mapping, Sequence

    from superlite.guard.types import Redirect, Segment

from superlite.guard import files as guard_files
from superlite.guard import lex as guard_lex
from superlite.guard import tools as guard_tools

PLUGIN_ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))  # the superlite plugin tree: no script of it is session-written
_HERE = os.path.join(PLUGIN_ROOT, "skills", "subagent-driven-development", "scripts")  # the scripts folder `sl` runs from

__all__ = ["Verdict", "inline_owns", "judge", "main"]


MAX_DEPTH = 8  # nested bodies judged before the rest counts as an unknown target
MAX_DIRS = 12  # directories tracked at once before the shell's directory counts as unknown
MAX_STEPS = 20000  # commands and bodies walked before the whole command counts as unknown (loop re-walks multiply)
MAX_SECONDS = 1.5  # wall-clock budget of one judge call, well inside the hook timeout; SUPERLITE_GUARD_SECONDS (0 < v <= 30) replaces it, the test suite's load guard (#739)


def _seconds() -> float:  # the wall-clock budget: SUPERLITE_GUARD_SECONDS when 0 < v <= 30 (nan, inf, junk and out of range fall back), else MAX_SECONDS read now
    try:
        v = float(os.environ.get("SUPERLITE_GUARD_SECONDS", ""))
    except ValueError:
        return MAX_SECONDS
    return v if 0 < v <= 30 else MAX_SECONDS
MAX_BRACE = 64  # words one brace expansion may give before it counts as unknown
PROTECTED = (".superlite/orchestrator.json", ".superlite/human-replies.jsonl", ".superlite/backlog.json", ".superlite/render-edits.json")
NAMES = ("orchestrator.json", "human-replies.jsonl", "backlog.json", "render-edits.json")
ACTIVE_OK = ("docs/plans/*", "docs/*/plans/*", "docs/*.md", "SPEC*.md", "*/SPEC*.md", "docs.md", "*/docs.md",
             "docs/*.png", "docs/*.jpg", "docs/*.jpeg", "docs/*.gif", "docs/*.svg", "docs/*.webp",
             ".superlite/*", ".git/info/exclude")
HUMAN_OK = ("docs/plans/*.review.md", "docs/*/plans/*.review.md", ".superlite/*", ".git/info/exclude")
SHELLS = frozenset({"sh", "bash", "zsh", "ksh", "dash"})
REMOVE = frozenset({"rm", "rmdir", "unlink", "shred"})  # commands whose operand is the path itself, not a directory to fill
LEAD_KW = frozenset({"if", "then", "else", "elif", "while", "until", "do", "!"})  # a command follows
NO_CMD_KW = frozenset({"fi", "done", "esac", "for", "case", "select", "function", "in", "}", "{"})  # no command in the segment
OPEN_KW = frozenset({"if", "while", "until", "for", "case", "select"})
CLOSE_KW = frozenset({"fi", "done", "esac"})
BODY_KW = frozenset({"if", "while", "until", "for", "select"})  # blocks whose body runs only where their header ran
DECLARE = frozenset({"export", "declare", "typeset", "readonly", "local"})
POISON = frozenset({"alias", "unalias", "enable", "trap"})  # commands that can redefine cd or run it unseen
DISTURB = frozenset({"rm", "rmdir", "mv", "unlink", "shred", "chmod", "chown", "chgrp", "rsync", "find", "git", "tar",
                     "unzip", "7z", "cpio", "patch", "xargs", "eval", "source", ".", "trap", "alias", "unalias", "enable"})
WRITE_REDIRECTS = frozenset({">", ">>", ">|", "&>", "&>>", "<>", ">&"})
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
DEFAULT_IFS = " \t\n"  # the characters bash splits an unquoted expansion on unless IFS is set
PERL_ALARM = re.compile(r"\s*alarm\s+(\d+|shift)\s*;\s*exec\s*\(?\s*@ARGV\s*\)?\s*;?\s*")  # perl's timeout idiom
TILDE_FORM = {"HOME": "~", "PWD": "~+", "OLDPWD": "~-"}  # variable -> the tilde that reads it
KNOWN = frozenset({"PWD", "CLAUDE_PROJECT_DIR", "HOME", "IFS", "TMPDIR"})  # names whose value before the command the guard reads itself
PREFIXED = KNOWN | {"PATH"}  # a per-command NAME=value of these is unknown in the command's bodies (PATH: another mktemp, #1217)
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
PID_PLACEHOLDER = "00"  # what `$$` and `$?` read as: digits with a leading zero, so no real PID, only the literal folder is judged
VAR = re.compile(r"\$(?:[$?]|\{([A-Za-z_][A-Za-z0-9_]*)(:\?[^{}$`\"'\\]*)?\}|([A-Za-z_][A-Za-z0-9_]*))")  # `$$`, `$?`, `$NAME`, `${NAME}`, `${NAME:?message}` with a plain message (#1469)
EXCLUDE_SUB = re.compile(r"^(?:\$\(\s*git\s+rev-parse\s+--git-path\s+info/exclude\s*\)|`\s*git\s+rev-parse\s+--git-path\s+info/exclude\s*`|\$\(\s*git\s+rev-parse\s+--git-common-dir\s*\)/info/exclude|`\s*git\s+rev-parse\s+--git-common-dir\s*`/info/exclude)$")  # git's own answer for the local exclude file
SHADOW = re.compile(r"\bgit\s*\(\)|\bfunction\s+git\b|\balias\s+git\b|\bPATH\+?=|\bGIT_")  # a command that may redirect or replace git itself
STAYS = (".superlite/*",)  # folders a write may name from an unknown directory: it sits at the root or not at all
REFUSED = "Refused command: {} (none of this Bash call ran; run its other commands again without it)"
MAX_TREE = 2000  # entries a folder may hold for rm -r to pass as housekeeping
UNRESOLVED_HINT = ("The guard cannot resolve this target: name the path literally in the command, or write the file (a findings report, "
                   "a plan edit, a fixer brief, a wait file under .superlite/ or a plans folder) with the Write or Edit tool.")
SOURCE_HINT = ("The guard cannot read a program given as `<(...)`: `source <(...)` passes only as a print-only `sed -n`, `cat`, "
               "`head` or `tail` of git-tracked files. Else write the lines to {scratch}/defs.sh in one call, then run "
               "`. {scratch}/defs.sh` in the next; a script there is judged by its text.")
EVAL_ALSO = "For several paths, write one `--also PATH` per path in the command."  # EVAL_HINT's last sentence, kept after a capture hint (#1503)
EVAL_HINT = ("eval runs text the guard cannot read (a captured `wait:` line, a variable): print the text in one call, then run "
             "the printed command literally in the next. " + EVAL_ALSO)
SUBPROCESS_HINT = ("The guard reads a subprocess call when it can resolve the program and every argument that names code or a write "
                   "target: write the program as a string literal (`['sl', 'fleet', 'spawn', '--brief', p]`; a list name bound once "
                   "to a literal list counts too), and no `+` tail or `*` splat of a list built at run time. Or run one literal "
                   "`sl ...` Bash call per brief.")
SUBPROCESS_WORD = re.compile(r"^\? \(from [^:()]+: subprocess (?:program|argument \d+) is not a string literal\)$")  # the unresolved word of a subprocess call the guard cannot read (#1503)
SCRIPT_HINT = ("The guard cannot resolve a path that the script line named below writes: build the path from string literals. "
               "In Python, sys.argv[N] of an argument the command gives literally counts as a literal, and a write below "
               ".superlite/scratch/ or .superlite/briefs/ may leave only the file name unknown. A path that a function "
               "returns stays unknown.")
SCRIPT_WORD = re.compile(r"^\? \(from [^:()]+: script line \d+: .+\)$")  # the unresolved word that names the script line behind a `?` (#1503)
NODE_CHECK = frozenset({"--check", "-c"})  # the only node options beside which a check stays a read (#1504)
NAME_PART = re.compile(r"\$(?:\{\w+\}|\w+)")  # a plain `$NAME` or `${NAME}` in a file name
CHANGED = ": this call changed the script"  # ends the unresolved word of a script this call wrote by a route whose text is not recorded (#1469)
CHANGED_HINT = ("This call changed the script, so its text is unknown to the guard: change the script in one Bash call and run it "
                "in the next Bash call, where it is judged by its text.")
MANY_HINT = ("A variable has more values than the guard follows (a list built in a loop): write the words literally in the "
             "command; `sl commit_task Tn --also A B C` takes several paths after one --also.")
WRAP = {  # wrapper: (short options that take a value, long options that take a value)
    "env": ("CuaPS", ("chdir", "unset", "argv0", "split-string", "block-signal", "default-signal", "ignore-signal")),
    "sudo": ("CDghprtTUu", ("chdir", "user", "group", "host", "prompt", "role", "type", "close-from", "other-user",
                            "command-timeout", "chroot")),
    "nice": ("n", ("adjustment",)), "timeout": ("sk", ("signal", "kill-after")), "exec": ("a", ()), "command": ("", ()),
    "builtin": ("", ()), "nohup": ("", ()), "time": ("fo", ("format", "output")), "setsid": ("", ()),
    "xargs": ("InPsLdEa", ("max-args", "max-procs", "max-lines", "max-chars", "delimiter", "eof", "arg-file", "process-slot-var")),
}
UV_VAL = ("--with", "--python", "--project", "--directory", "--env-file", "--with-requirements", "-p", "-w")
FIND_VARIANTS = ("?", "orchestrator.json", "human-replies.jsonl", ".superlite/orchestrator.json",
                 ".superlite/human-replies.jsonl")  # names a find may reach below a start path
STDIN_READ = re.compile(r"/dev/stdin|/dev/fd/0|\$\(\s*cat\s*\)|`\s*cat\s*`|"  # a -c body that runs its stdin
                        r"(^|[;&|(]\s*)(bash|sh|zsh|ksh|dash)((\s+[-+]\S*)*)\s*($|[;&|)])")
ACTIVATE = re.compile(r"(^|/)bin/activate(\.\w+)?$")  # a virtualenv's activate script: it does not cd
INTERP = re.compile(r"^(python[0-9.]*|pypy[0-9.]*|node|nodejs|bun|perl|ruby|php)$")


@dataclass
class Verdict:
    rel: str  # project-relative path, "." for the whole tree, "?" for an unknown target
    abs: str  # absolute path, same exceptions
    kind: str  # "protected" | "human" | "code"
    word: str = field(default="", compare=False)  # for an unknown target: the word the guard could not resolve
    cmd: str = field(default="", compare=False)  # the command (segment text) the verdict came from
    why: str = field(default="", compare=False)  # why the target is no housekeeping, when that was asked
    also: tuple[Verdict, ...] = field(default=(), compare=False)  # the verdicts for the other places the same target names (#1262): housekeeping must pass each
    tag: str = field(default="", compare=False)  # "harness" for the T3 identity cache folder: a protected verdict with its own rule and message
    site: str = field(default="", compare=False)  # `<script>:<N>: <line>` or `line <N>: <line>` of the subprocess call the word's cause comes from (#1811)


def _harness(path: str, ctx: _Ctx) -> Verdict | None:  # a protected verdict when path is the T3 identity cache folder or lies below it
    low = path.lower().rstrip("/")
    if any(low == d or low.startswith(d + "/") for d in ctx.harness_dirs):
        return Verdict(path, path, "protected", tag="harness")
    return None


def _both(vs: Iterable[Verdict | None]) -> Verdict | None:  # one verdict for a target judged at several places: protected wins, else the first; the rest go to `also`
    vs = [v for v in vs if v is not None]
    if not vs:
        return None
    first = next((v for v in vs if v.kind == "protected"), vs[0])
    for v in vs:
        for x in (v, *v.also):
            if x != first and x not in first.also:
                first.also += (x,)
    return first


def inline_owns(sd: str) -> tuple[str, list[str]] | None:  # (realpath of the plan's root, Owns) when the run's plan holds exactly one local task, else None
    try:
        with open(os.path.join(sd, "stable.json"), encoding="utf-8") as f:  # no stable.json: no import
            plan = json.load(f)["plan"]
        from superlite.core import plan as core_plan  # lazy: only an inline build's write reads the plan
        tasks = core_plan.Plan.load(plan).tasks
        if len(tasks) != 1 or tasks[0].repo:
            return None
        owns: list[str] = [o for o in tasks[0].owns if isinstance(o, str) and o]
        return (os.path.realpath(core_plan.stable_root(plan)), owns) if owns else None
    except Exception:  # noqa: BLE001  any doubt: no inline Owns
        return None


def _inline_for(sd: str | None) -> tuple[str, list[str]] | tuple[()]:  # (plan root, Owns) of the run's inline build, wherever the run lives (a linked worktree of the project too), else none
    got = inline_owns(sd) if sd else None
    return got or ()


class _Ctx:
    @property
    def inline(self) -> tuple[str, list[str]] | tuple[()]:  # Owns of the one task of an inline build; loaded at most once, only when a verdict needs it
        if self._inline is None:
            self._inline = _inline_for(self.sd) if self.mode == "active" else ()
        return self._inline

    def __init__(self, command: str, project: str, mode: str, sds: Sequence[str] = ()) -> None:
        self.mode = mode
        self.gitwhy = ""  # git's reason for a target it cannot name, for the command being judged
        self.toolwhy = ""  # why a script's subprocess call is unknown (guard_tools.unresolved, #705), for the command being judged
        self.toolsite = ""  # where the call behind toolwhy stands (guard_tools.call_site, #1811), "" when toolwhy comes from no call
        self.sd = next((d for d in sds if isinstance(d, str) and d), None)  # first state folder
        self.sds = tuple(d for d in sds if isinstance(d, str) and d and "\0" not in d)  # every state folder of the run
        self.enforce = mode in ("active", "human")
        self.projn = _clean(_winpath(project))
        self.projreal = os.path.realpath(self.projn)
        self.text = command
        self.memo: dict[str, bool] = {}  # whole-text searches asked per segment, answered once per call (#1234)
        low = command.lower()
        self.mentions = any(x in low for x in NAMES)  # a protected name in the text
        self.kind = "human" if mode == "human" else "code"
        self.home = os.environ.get("HOME") or os.path.expanduser("~")
        tmp = os.environ.get("TMPDIR") or ""
        self.tmpdir = _winpath(tmp) if tmp.startswith("/") and "\0" not in tmp else None  # only an absolute folder is a place
        self.cdpath = bool(os.environ.get("CDPATH")) or "cdpath" in low  # CDPATH may send a relative cd elsewhere
        self.steps = 0
        self.ifs = re.search(r"\bIFS\b", command) is not None  # IFS (case-sensitive) may split a loop list's expanded words
        self.rolled = 0  # for loops the walk met that it did not unroll (their body runs again from the state it left)
        self.replay: set[int] = set()  # id of the loop headers whose body _walk replays right now: their own walk does not replay them again
        self.wide = 0  # rolled loops the walk could not replay from their own header (piped, chained, fed by a block): the whole text runs again from the folders they leave (#1776)
        self.arrays: dict[int, tuple[str, str, Segment]] = {}  # id(segment) -> ("head"|"body", NAME, segment) of the array assignments `NAME=(words)`
        self.vglob: set[str] = set()  # texts a variable's value gave that hold a glob: judged as globs, also when quoted
        self.fresh: set[str] = set()  # the `<root>/?` values of $(mktemp) assignments: a fresh name, not a glob (#1217)
        self.tmpset = False  # some judged text names TMPDIR other than as a read: a mktemp value is unknown (#1217)
        self.shadow = False  # some judged text may replace mktemp (function, alias, hash -p): a mktemp value is unknown (#1217)
        self.nofolder = False  # a resolved mktemp value may name a file, or nothing: no cd at or below one is sure (#1217)
        self.site: tuple[Segment, int] | None = None
        self.sites: dict[tuple[int, int | None], tuple[Segment, int] | None] = {}  # (segment, assignment index) of the value being read; every site a mktemp value came from (#1217)
        self.repeats = False  # some judged text holds mktemp in a loop or function body: one site may make two folders
        self.code_links: list[tuple[str, str, bool]] = []  # (source, destination, symbolic) links the last targets() calls read from code
        self.code_copies: list[tuple[str, str, bool]] = []  # (source, destination, into) Python moves and link-keeping copies the last targets() calls read from code (#1278)
        self.aliases: dict[str, str | None] = {}  # case-folded link destination (and its real path) -> source path, None when unknown: links made in this call (#1242)
        self.alias_n = 0  # how often the map changed: a loop body that added one walks again
        self.own: set[str] = set()  # the destination keys of the link-making command being judged: judged as written
        self.hops = 0  # rewrites of the path being judged through the aliases
        self.made_link = False  # the last targets() call read code or shell text that makes a link
        self.cmd: str | None = None  # base name of the command being judged, for the word of a "?" target
        self.deadline = time.monotonic() + _seconds()
        self.tracked: dict[tuple[str, str], bool | None] = {}  # (work tree folder, .gitignore source) -> is it tracked? git's answer, kept for the call
        self.wts: list[str] | None = None  # the linked worktrees of the project, listed once
        self.transcript: str | None = None  # the hook JSON's transcript_path, for the session start
        self._start: float | Literal[False] | None = False  # the session start (epoch seconds or None), read on first use
        self.disk: dict[str, tuple[str | None, str | None, bool]] = {}  # real path of a script file -> (text, why, session-written?) read this call
        cache = os.environ.get("SUPERLITE_CACHE_DIR") or os.path.join(
            os.environ.get("XDG_CACHE_HOME") or os.path.join(self.home, ".cache"), "superlite")
        dirs = {cache, os.path.join(self.home, ".cache", "superlite")}  # the folder of the Python cache the hook trusts
        dirs = {_clean(_winpath(d)) for d in dirs if "\0" not in d}
        self.cache_dirs = {x.lower() for d in dirs for x in (d, os.path.realpath(d))}  # as written and resolved
        self.caches = {d.rstrip("/") + "/python" for d in self.cache_dirs}  # protected in every mode
        hd = _clean(_winpath(os.path.join(os.environ.get("SUPERLITE_HOME") or os.path.join(self.home, ".superlite"), "harness")))  # the T3 thread identity cache
        self.harness_dirs = {x.lower() for x in (hd, os.path.realpath(hd))}  # as written and resolved; the folder and all below it are protected in every mode
        folders = [_clean(_winpath(d)) for d in sds if isinstance(d, str) and d and "\0" not in d]
        self.render = _render_files(self.sd) if mode == "active" else frozenset()  # files `sl render_edit start` recorded
        self._inline: tuple[str, list[str]] | tuple[()] | None = None  # the inline Owns, loaded on first use
        self.prot_abs = {x.lower() for d in folders for n in NAMES for x in (d.rstrip("/") + "/" + n, os.path.realpath(d).rstrip("/") + "/" + n)}  # run files of state folders, by absolute path


def _render_files(sd: str | None) -> frozenset[str]:  # the root-relative files of <sd>/render-edits.json; any doubt is none
    if sd is None:  # no state folder: no render edits
        return frozenset()
    try:
        with open(os.path.join(sd, "render-edits.json"), encoding="utf-8") as f:
            files = json.load(f).get("files")
        return frozenset(k for k in files if isinstance(k, str)) if isinstance(files, dict) else frozenset()
    except (OSError, ValueError, AttributeError, TypeError):
        return frozenset()


class _Unknown(Exception):
    """The command cannot be judged (a NUL in a path, a `..` after an unreadable folder, the step or time budget spent): the whole command is unknown."""


def _tick(ctx: _Ctx) -> None:  # one step of the walk; past the budget the whole command is unknown
    ctx.steps += 1
    if ctx.steps > MAX_STEPS or time.monotonic() > ctx.deadline:
        raise _Unknown("budget")


def _real(p: str) -> str:  # os.path.realpath; a path the OS cannot take (a NUL in it) makes the command unknown
    try:
        return os.path.realpath(p)
    except ValueError:
        raise _Unknown("path") from None


def _land(p: str) -> str:  # where the kernel lands: each existing link before a `..` is followed first (#1262); a folder before the last `..` that cannot be read makes the command unknown
    parts = p.split("/")
    if ".." in parts:
        last = max(i for i, x in enumerate(parts) if x == "..")
        try:
            os.stat("/".join(parts[:last]) or "/")
        except (FileNotFoundError, NotADirectoryError):  # nothing there to follow: the `..` folds as written
            pass
        except OSError:  # no search right, a link loop
            raise _Unknown("unread") from None
        except ValueError:
            raise _Unknown("path") from None
    return _real(p)


def _lands(p: str) -> tuple[str, ...]:  # the real paths a write to p is judged at: the kernel's place, and where `..` folds lexically (#1262)
    return tuple(dict.fromkeys((_land(p), _real(_clean(p)))))


def _kplace(raw: str) -> str:  # the key a script text is recorded under: the kernel's place when `..` is a part of raw and lands elsewhere than it folds lexically (#1277)
    lex = _clean(raw)
    parts = raw.split("/")
    if ".." not in parts or "?" in parts or "\0" in raw:
        return lex
    kernel = _land(raw)
    return kernel if kernel != _real(lex) else lex


def _places(t: str, base: str | None) -> tuple[str, ...]:  # the paths the operand t names from base, its last component not followed: lexical, and after a `..` where the kernel lands too (#1262); () when base is needed and unknown
    if base is None and not t.startswith("/"):
        return ()
    raw = _winpath(t) if t.startswith("/") else (base or "") + "/" + t
    lex = _clean(raw)
    parts = raw.rstrip("/").split("/")
    if ".." not in parts or "?" in parts or "\0" in raw:
        return (lex,)
    kernel = _land(raw) if parts[-1] == ".." else _land("/".join(parts[:-1]) or "/").rstrip("/") + "/" + parts[-1]
    return tuple(dict.fromkeys((lex, kernel)))


class _State:
    """The shell: possible directories, previous directories, pushd stack, variables, dirs made by `mkdir -p`."""
    def __init__(self, dirs: Iterable[str | None]) -> None:
        self.dirs, self.old = tuple(dirs), tuple(dirs)
        self.stack: list[tuple[str | None, ...]] = []
        self.vars: dict[str, str | None] = {}
        self.made: set[str] = set()
        self.shared: dict[str, Any] = {"disturbed": False, "written": set(), "wrote": set(), "scripts": {}, "copied": [], "redir": set(), "other": set(), "reused": {}}  # paths written so far; scripts made by heredoc
        self.cond = False
        self.forced: set[str] = set()  # names made unknown by fork_for; not copied back
        self.nested = False  # a shell's -c body: its cd lands where the guard cannot follow (the old guard's rule)
        self.multi: dict[str, list[str]] = {}  # variable -> its earlier values in this command (each is judged too)
        self.here = tuple(dirs)  # the directories the current command runs in (PWD, ~+)
        self.stdin: list[str] = []  # what every command of this walk reads: a block's heredocs and here-strings
        self.pipe = False  # ... or a pipe

    def fork(self, dirs: Iterable[str | None]) -> _State:
        s = _State(dirs)
        s.old, s.stack, s.vars, s.made = self.old, list(self.stack), dict(self.vars), set(self.made)
        s.multi = {k: list(v) for k, v in self.multi.items()}
        s.shared, s.cond, s.nested = self.shared, self.cond, self.nested
        s.stdin, s.pipe = list(self.stdin), self.pipe
        return s

    def fork_for(self, c: _Cmd) -> _State:  # the shell a command's -c, eval, source or stdin body runs in: its own per-command KNOWN variables are unknown there
        s = self.fork(c.inn)
        s.forced = set()
        for name in c.cmdenv:
            s.vars[name] = None
            s.multi.pop(name, None)
            s.forced.add(name)
        return s


class _Cmd:
    """One simple command as walked: its segment, the directories it runs in, and the directories it leaves."""
    def __init__(self, seg: Segment, inn: tuple[str | None, ...], persist: bool, piped: bool, docs: list[str], cond: bool) -> None:
        self.seg, self.inn, self.persist, self.piped, self.docs, self.cond = seg, inn, persist, piped, docs, cond
        self.chained = False  # after && or ||: the command may not run
        self.stdin: list[str] = []  # what the blocks around the command feed it (already part of docs / piped)
        self.pipe = False
        self.ok = self.fail = inn  # directories after the command succeeds / fails
        self.cmdenv: set[str] = set()  # KNOWN names set only for this command (NAME=value prefix, env NAME=value): unknown in its nested bodies


def _winpath(p: str) -> str:
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", p)
    out: str = "/" + m.group(1).lower() + "/" + m.group(2).replace("\\", "/") if m else p
    return out


def _clean(p: str) -> str:  # lexically normalised, one leading slash
    n = os.path.normpath(p)
    return "/" + n.lstrip("/") if n.startswith("/") else n


def _union(*sets: Iterable[str | None]) -> tuple[str | None, ...]:  # ordered union, (None,) when too many
    out = []
    for s in sets:
        for d in s:
            if d not in out:
                out.append(d)
    return tuple(out) if len(out) <= MAX_DIRS else (None,)


def _base(w: str) -> str:  # command name: no folder, no .exe
    b = w.replace("\\", "/").rsplit("/", 1)[-1]
    return b[:-4] if b.lower().endswith(".exe") else b


def _unknown(ctx: _Ctx, word: str) -> Verdict | None:  # verdict for a target the guard cannot name; next to a protected name it may be that file
    if ctx.mentions:
        return Verdict("?", "?", "protected", word)
    return Verdict("?", "?", ctx.kind, word) if ctx.enforce else None


def _allowed(rel: str, mode: str) -> bool:  # may the coordinator write the project-relative path?
    return any(fnmatchcase(rel, pat) for pat in (HUMAN_OK if mode == "human" else ACTIVE_OK))


def _wt_rel(rel: str, projreal: str) -> str | None:  # the path below the deepest linked worktree root it lies in, or None
    r, pre, wrel = rel, "", None
    while "/" in r:
        head, r = r.split("/", 1)
        pre = pre + "/" + head if pre else head
        gitf = os.path.join(projreal, pre, ".git")
        if not os.path.isfile(gitf):
            continue
        try:
            with open(gitf, encoding="utf-8", errors="replace") as f:
                line = f.readline()
        except OSError:
            continue
        if re.match(r"^gitdir:.*/worktrees/[^/]+$", line.strip().replace("\\", "/").rstrip("/")):  # a submodule's points into modules/
            wrel = r
    return wrel


def _rel(real: str, projreal: str) -> str | None:  # project-relative (case-insensitive prefix), "" for the root, None outside
    a, b = real.lower(), projreal.lower()
    if a == b:
        return ""
    return real[len(projreal) + 1:] if a.startswith(b.rstrip("/") + "/") else None


def _holds(real: str, projreal: str) -> bool:  # is the project the folder or below it?
    return (projreal.lower() + "/").startswith(real.lower().rstrip("/") + "/")


def _apart(real: str, projreal: str) -> bool:  # the folder lies outside the project, and its parent neither lies inside nor holds it
    up = os.path.dirname(real)
    return _rel(real, projreal) is None and _rel(up, projreal) is None and not _holds(up, projreal)


def _isdir(p: str, base: str | None) -> bool:  # is p an existing folder from base?
    try:
        full = p if p.startswith("/") else (base + "/" + p if base else None)
        return full is not None and os.path.isdir(full)
    except (OSError, ValueError):
        return False


def _hardlinked(real: str) -> bool:  # an existing regular file with more than one name
    try:
        st = os.stat(real)
    except (OSError, ValueError):
        return False
    return stat.S_ISREG(st.st_mode) and st.st_nlink > 1


def _owned(real: str, ctx: _Ctx) -> bool:  # does the inline task own the real path, taken relative to the plan's root?
    inline = ctx.inline
    assert inline  # every caller asks for an inline build first
    rel = _rel(real, inline[0])  # never "" and never outside the root
    if not rel:
        return False
    from superlite.core.git import owns_match  # lazy
    return owns_match(rel, inline[1])


def _judge_path(path: str, base: str | None, ctx: _Ctx, name: str | None = None, stays: bool = True) -> Verdict | None:  # the policy's verdict for one path from directory base; a path below a link this call made is judged at its source too
    v = _judge_path0(path, base, ctx, name, stays)
    if not ctx.aliases or (v is not None and (v.kind == "protected" or ".." not in path.split("/"))):
        return v
    return _both((v, _via_alias(path, base, ctx, name, stays)))  # after a `..` a blocked disk place does not stand for the place through a link (#1262)


def _via_alias(path: str, base: str | None, ctx: _Ctx, name: str | None, stays: bool) -> Verdict | None:  # the verdict for the path rewritten from a link's destination to its source (#1242), one `..` at a time (#1262)
    p = _winpath(path)
    if p == "" or p.startswith("/dev/") or "\0" in p:
        return None
    if not p.startswith("/"):
        if base is None:
            return None
        p = base + "/" + p
    parts = [x for x in p.split("/") if x not in ("", ".")]
    climbed = ".." in parts
    found = []  # a path with a `..` is judged at every place it names (#1262)
    while True:  # one round per `..`
        up = parts.index("..") if ".." in parts else len(parts)
        head = "/" + "/".join(parts[:up])
        v = _alias_hit(path, p, (head, _real(head)), parts[up:], ctx, name, stays)
        if v is not False:
            if not climbed:
                return v
            found.append(v)
        if up == len(parts):
            break
        parts = [x for x in _real(head).split("/") if x][:-1] + parts[up + 1:]  # the `..` climbs from where the head really is
    if climbed:  # and where `..` folds lexically
        v = _alias_hit(path, p, (_clean(p), _real(_clean(p))), [], ctx, name, stays)
        if v is not False:
            found.append(v)
    return _both(found)


def _alias_hit(path: str, p: str, forms: Iterable[str], tail: list[str], ctx: _Ctx, name: str | None, stays: bool) -> Verdict | None | Literal[False]:  # the verdict through the longest link destination that leads a form, tail appended; False when none does; at most 8 rewrites, then unknown
    for form in forms:
        fp = form.split("/")
        for k in range(len(fp), 0, -1):  # the longest link destination first
            key = ("/".join(fp[:k]) or "/").lower()
            if key not in ctx.aliases:
                continue
            rest = "/".join([x for x in fp[k:] if x] + tail)
            if not rest and not p.endswith(("/", "/.")) and (key in ctx.own or ctx.cmd in ("rm", "unlink", "rmdir")):  # the link-making command's own name, or its removal; a trailing slash follows the link into its source
                continue
            src = ctx.aliases[key]
            if src is None or ctx.hops >= 8:  # an unknown source, or a chain too long
                return _unknown(ctx, path)
            _tick(ctx)  # chains whose paths climb branch at every `..`: the budget bounds them
            ctx.hops += 1
            try:
                tail_ = "/" + rest if rest else ""
                # a source with a `..` is read as written and folded: whether it is a folder, so `name` lands inside it, may differ (#1262)
                return _both([_judge_path(s + tail_, None, ctx, name, stays) for s in dict.fromkeys((src, _clean(src)))])
            finally:
                ctx.hops -= 1
    return False


def _judge_path0(path: str, base: str | None, ctx: _Ctx, name: str | None = None, stays: bool = True) -> Verdict | None:  # the policy's verdict for one path from directory base
    p = _winpath(path)
    if p == "" or p.startswith("/dev/"):
        return None
    if base is not None and not p.startswith("/") and "?" in base.split("/"):  # a relative path from a mktemp folder: kept whole, so a `..` through its `?` is seen (#1217)
        p = base + "/" + p
    parts = p.replace("\\", "/").split("/")
    if "?" in parts:  # a path with an unknown part ("/tmp/s/?" for f"/tmp/s/{x}.json")
        k = parts.index("?")
        prefix = "/".join(parts[:k]) or ("/" if p.startswith("/") else "")
        if not prefix or (base is None and not prefix.startswith("/")) or ".." in parts[k:] or ("/".join(parts[:k + 1]) in ctx.fresh and _may_climb("/".join(parts[k + 1:]))):
            return _unknown(ctx, path)
        through = False  # does a form lie inside the project, below its whole tree?
        for real in _lands(prefix if prefix.startswith("/") else (base or "") + "/" + prefix):
            rel = _rel(real, ctx.projreal)
            if real.lower() in ctx.cache_dirs:  # an unknown name in the Python cache folder may be the cache
                return Verdict(real, real, "protected")
            hv = _harness(real, ctx)  # an unknown name in the T3 identity cache folder
            if hv is not None:
                return hv
            if rel is None:  # outside: allowed unless the folder holds the project, where the unknown part may lead in
                if _holds(real, ctx.projreal):
                    return _unknown(ctx, path)
                continue
            if ctx.mentions:  # the unknown part may be a protected name
                return _unknown(ctx, path)
            if rel == "" and k == len(parts) - 1:  # the project's whole tree
                if ctx.enforce:
                    return Verdict(".", ctx.projn, ctx.kind)
                continue
            through = True
        if not through:
            return None
    if name is not None and p not in (".", "./") and (p.endswith("/") or _isdir(p, base)):  # a folder: the file lands inside
        if name == "?" and ctx.mode == "human":  # an unknown file in the run folder (rsync dir/, tar -C, unzip -d) may be the human gate
            folder = p.rstrip("/") or "/"
            if base is not None or folder.startswith("/"):
                frs = [_rel(r, ctx.projreal) for r in _lands(folder if folder.startswith("/") else (base or "") + "/" + folder)]
            else:
                frs = [_clean(folder).lstrip("/")]
            for fr in frs:
                if fr is not None and fr.lower().rstrip("/") == ".superlite":
                    return Verdict(fr + "/?", ctx.projn + "/" + fr + "/?", "protected")
        p = p.rstrip("/") + "/" + name
    elif p.endswith("/") and len(p) > 1:
        p = p.rstrip("/")
    if base is None and not p.startswith("/"):  # the shell's directory is unknown: judged from the project root, strictly
        if p.replace("\\", "/").rsplit("/", 1)[-1].lower() in NAMES:
            return Verdict(p, ctx.projn + "/" + p, "protected")
        if not ctx.enforce:
            return None
        parts = p.split("/")
        sure = _allowed("x/" + p, ctx.mode) or (stays and any(fnmatchcase(p, g) for g in STAYS))  # a file under .superlite/ stays there from any directory, unless an unknown $VAR/ led to it
        if ".." in parts or not (_allowed(p, ctx.mode) and sure):  # allowed only by its prefix: not sure
            return Verdict(p, ctx.projn + "/" + p, ctx.kind)
        if not _allowed("x/" + p, ctx.mode):  # passed on the STAYS exception alone: judge it from the project root (links, protected names, hard links)
            return _judge_path(p, ctx.projn, ctx, name, stays)
        return None
    raw = p if p.startswith("/") else (base or "") + "/" + p
    full = _clean(raw)
    return _both([_judge_real(full, real, ctx) for real in _lands(raw)])


def _judge_real(full: str, real: str, ctx: _Ctx) -> Verdict | None:  # the policy's verdict for one real path a write to the cleaned path full may reach
    if real.lower() in ctx.prot_abs or full.lower() in ctx.prot_abs:  # a run file of a state folder, even outside the project
        return Verdict(real, real, "protected")
    if real.lower() in ctx.caches:  # the Python cache the hook trusts: a fake interpreter there would pass everything
        return Verdict(real, real, "protected")
    hv = _harness(real, ctx) or _harness(full, ctx)  # the T3 identity cache: a rewritten word would change the thread's profile
    if hv is not None:
        return hv
    rel = _rel(real, ctx.projreal)
    if rel is None:  # outside the project
        return None
    absolute = ctx.projn + "/" + rel if rel else ctx.projn
    if rel == "":  # the project root itself: a rewrite of the whole tree
        return Verdict(".", absolute, ctx.kind) if ctx.enforce else None
    if rel.lower() in PROTECTED:
        return Verdict(rel, absolute, "protected")
    if ctx.enforce and _hardlinked(real):  # a second name for a file that may be code: a write here writes there, a recorded render edit too
        return Verdict(rel, absolute, ctx.kind)
    if rel in ctx.render:  # a throwaway render edit recorded by `sl render_edit start`
        return None
    wt = _wt_rel(rel, ctx.projreal) if (ctx.enforce or rel.lower().endswith(NAMES)) else None
    if wt is not None and wt.lower() in PROTECTED:  # also inside a linked worktree
        return Verdict(rel, absolute, "protected")
    if not ctx.enforce or _allowed(rel, ctx.mode):
        return None
    if wt is not None and _allowed(wt, ctx.mode):  # judged from the worktree's root
        return None
    if ctx.inline and _owned(real, ctx):  # the one task of an inline build: its Owns, loaded only now
        return None
    return Verdict(rel, absolute, ctx.kind)


def _ifs(st: _State) -> str | None:  # the characters an unquoted expansion splits on; None when IFS may be unknown
    vals = [st.vars.get("IFS", DEFAULT_IFS)] + list(st.multi.get("IFS", []))
    if any(x is None for x in vals):
        return None
    out: str = ""
    for x in (v for v in vals if v is not None):
        out += "".join(ch for ch in x if ch not in out)
    return out


MKTEMP_FALLBACK = "/tmp"  # the system default temp folder, when the hook's TMPDIR is unset or empty (#1217)
MKTEMP_PREFIX = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._-]*")
MKTEMP_SUBST = re.compile(r"\$\(([^$`;&|<>()\n]*)\)|`([^$`;&|<>()\n]*)`")
TMPDIR_READ = re.compile(r"\$TMPDIR\b|\$\{TMPDIR(?=\})|\$\{TMPDIR:?[-+?]")  # a read of TMPDIR: `$TMPDIR`, `${TMPDIR}`, `${TMPDIR:-x}` and the like
MKTEMP_SHADOW = re.compile(r"(?<![\w.$/-])mktemp[ \t]*\([ \t]*\)|\bfunction\s+mktemp\b|\balias\s[^\n;&|]*\bmktemp=|\bhash\s+(?:-\w+\s+)*-p\b[^\n;&|]*\bmktemp\b")  # a text that may replace mktemp itself; a changed PATH is read from the variables
MKTEMP_FUNC = re.compile(r"\(\s*\)|\bfunction\s+[\w.:-]+")  # a function header
MKTEMP_FUNC_OPEN = re.compile(r"(?:\s*\(\s*\))?\s*\{")  # what follows a header up to its body's brace
MKTEMP_DO = re.compile(r"(?:^|[;\n&|])[ \t]*do\s")  # a loop body starts


def _repeats(text: str) -> bool:  # may the last mktemp in the text run twice: it sits after a `do`, or inside a function body (#1217)
    last = text.rfind("mktemp")
    d = MKTEMP_DO.search(text)
    if d is not None and d.start() < last:
        return True
    pos = 0
    for m in MKTEMP_FUNC.finditer(text):  # each body is scanned once: the next header is looked at after its end
        if m.start() < pos or m.start() > last:
            continue
        o = MKTEMP_FUNC_OPEN.match(text, m.end())
        if o is None:
            continue
        depth, q, j, n = 0, "", o.end() - 1, len(text)
        while j < n:  # a quote-aware brace count
            ch = text[j]
            if ch == "\\" and q != "'":
                j += 1
            elif q:
                q = "" if ch == q else q
            elif ch in "'\"":
                q = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if text.find("mktemp", m.start(), j) != -1:  # a mktemp anywhere in the body, not only the last one
            return True
        pos = j
    return False


def _may_climb(rest: str) -> bool:  # may a brace word or a dot glob below a mktemp folder expand to `..`?
    alts = _braces(rest)
    if alts is None:  # a brace the guard cannot expand
        return True
    return any(x == ".." or (x.startswith(".") and _is_glob(x) and fnmatchcase("..", x)) for a in alts for x in a.split("/"))


def _in_fresh(d: str, ctx: _Ctx) -> bool:  # a path that is, or lies below, a mktemp value
    return any(d == f or d.startswith(f + "/") for f in ctx.fresh)


def _twin(path: str, st: _State) -> bool:  # may two mktemp folders of this call both read as this path? (each reads `<root>/?`)
    return bool(st.shared.get("twin", False)) and "?" in path.split("/")


def _made(d: str, st: _State, ctx: _Ctx) -> bool:  # a folder this call surely made: by `mkdir -p`, or a mktemp folder itself (#1217)
    if not _in_fresh(d, ctx):
        return d in st.made
    if ctx.nofolder:  # the value may be a file or empty: mkdir and cd at or below it may fail
        return False
    return d in ctx.fresh or (d in st.made and not _twin(d, st))  # below it: made in this folder, not its twin


def _mktemp_root(ctx: _Ctx) -> str | None:  # the folder mktemp makes its names in: an existing absolute folder without a glob character, else None
    env = os.environ.get("TMPDIR") or ""
    root = MKTEMP_FALLBACK if not env else ctx.tmpdir
    if not root:
        return None
    if len(root) > 1:
        root = root.rstrip("/") or "/"
    if any(ch in root for ch in "*?[") or not os.path.isdir(root):
        return None
    return root


def _mktemp_value(val: str, st: _State, ctx: _Ctx) -> str | None:  # `<root>/?` for a value that is one `$(mktemp [-d] [-q] [-t PREFIX])`, else None (#1217)
    site = (id(ctx.site and ctx.site[0]), ctx.site and ctx.site[1])
    path = ("PATH" in st.vars or st.shared.get("path")) and (ctx.repeats or site not in ctx.sites)  # a changed PATH may find another mktemp; a re-walk of a site that runs once ran before it
    if ctx.tmpset or ctx.shadow or "TMPDIR" in st.vars or path:
        return None
    if len(val) > 1 and val[0] == val[-1] == '"':
        val = val[1:-1]
    m = MKTEMP_SUBST.fullmatch(val)
    if m is None:
        return None
    try:
        w = shlex.split(m.group(1) if m.group(1) is not None else m.group(2))
    except ValueError:
        return None
    if not w or w[0] != "mktemp":
        return None
    i, folder, short = 1, False, False  # -d given; a -t prefix without the X's GNU mktemp needs
    while i < len(w):
        f = w[i]
        if not re.fullmatch(r"-[dqt]+", f) or "t" in f[:-1]:  # a cluster of the ruled flags; t takes the prefix
            return None
        folder = folder or "d" in f
        if f.endswith("t"):
            if i + 1 >= len(w) or not MKTEMP_PREFIX.fullmatch(w[i + 1]):
                return None
            i += 1
            short = short or "XXX" not in w[i]
        i += 1
    root = _mktemp_root(ctx)
    if root is None:
        return None
    out = root.rstrip("/") + "/?"
    ctx.fresh.add(out)
    ctx.nofolder = ctx.nofolder or not folder or (short and sys.platform != "darwin")  # a file; or GNU mktemp fails, the value is empty and `cd ""` stays
    ctx.sites[site] = ctx.site  # a re-walk of one site is no second folder; the kept segment keeps its id from being reused
    st.shared["twin"] = ctx.repeats or len(ctx.sites) > 1
    for k in [k for k in st.shared["scripts"] if _twin(k, st)]:  # an earlier folder's text must not stand for the same path in this one
        st.shared["scripts"].pop(k, None)
    return out


def _is_glob_of(val: str, ctx: _Ctx) -> bool:  # a value that is a glob once the fresh `<root>/?` parts are taken out
    for f in ctx.fresh:
        val = re.sub(re.escape(f) + r"(?=/|$)", "", val)
    return _is_glob(val)


def _expand(text: str, st: _State, ctx: _Ctx, split: bool = True, quoted: bool = False) -> str:  # ~ and the variables the guard knows; unknown ones, and values bash would split (outside double quotes), stay as written
    if text[:1] == "~":
        if text == "~+" or text.startswith("~+/"):
            text = "$PWD" + text[2:]
        elif text == "~-" or text.startswith("~-/"):
            text = "$OLDPWD" + text[2:]
        elif text == "~" or text.startswith("~/"):
            text = ("$HOME" if "HOME" in st.vars else ctx.home) + text[1:]
    if "$" not in text:
        return text
    ifs = _ifs(st) if split else DEFAULT_IFS
    cut = split and not quoted  # a quoted expansion is one word whatever its value holds
    globbed = []

    def sub(m: re.Match[str]) -> str:
        if m.group(0) in ("$$", "$?"):  # the shell's PID or last status: digits, never a path part
            return PID_PLACEHOLDER
        name = m.group(1) or m.group(3)
        if name in st.vars:
            val = st.vars[name]
            if val is None or (val == "" and m.group(2)):  # `${NAME:?}` of an empty value stops the shell (#1469)
                return m.group(0)
            if cut and ((val != "") if ifs is None else any(ch in val for ch in ifs)):  # bash would split it: the word is unknown
                return m.group(0)
            if split and _is_glob_of(val, ctx):
                globbed.append(val)
            return val
        val = ctx.projn if name == "CLAUDE_PROJECT_DIR" else st.here[0] if (name == "PWD" and len(st.here) == 1 and st.here[0]) else ctx.tmpdir if name == "TMPDIR" else _home_env() if name == "HOME" else None
        if val is None:
            return m.group(0)
        if cut and (ifs is None or any(ch in val for ch in ifs)):  # an unquoted $HOME, $PWD, $TMPDIR, $CLAUDE_PROJECT_DIR splits like any value, the default IFS included
            return m.group(0)
        return val
    out = VAR.sub(sub, text)
    if globbed:  # the whole word is a pattern: judged as a glob even when the word is quoted
        ctx.vglob.add(out)
    return out


def _home_env() -> str | None:  # the hook's own HOME when it is an absolute path without a NUL, else None (the word stays as written)
    h = os.environ.get("HOME") or ""
    return h if os.path.isabs(h) and "\0" not in h else None


def _tilde_user(t: str) -> bool:  # `~name/...`: a home folder the guard cannot name
    return t.startswith("~") and not (t in ("~", "~+", "~-") or t.startswith(("~/", "~+/", "~-/")))


def _is_glob(w: str) -> bool:  # does the text hold a glob: `*`, `?` or `[...]`
    return "*" in w or "?" in w or ("[" in w and "]" in w[w.index("[") + 1:])


def _braces(w: str, depth: int = 0) -> list[str] | None:  # bash brace expansion of w; None for a sequence {a..b}, too many words or groups
    if depth > MAX_BRACE:
        return None
    i = w.find("{")
    while i >= 0:
        lvl, j, commas = 0, i, []
        while j < len(w):  # the matching `}` and the commas at the group's own level
            if w[j] == "{":
                lvl += 1
            elif w[j] == "}":
                lvl -= 1
                if lvl == 0:
                    break
            elif w[j] == "," and lvl == 1:
                commas.append(j)
            j += 1
        if j < len(w) and commas:
            out = []
            for a, b in zip([i] + commas, commas + [j]):  # each alternative, with the rest of the word expanded too
                sub = _braces(w[:i] + w[a + 1:b] + w[j + 1:], depth + 1)
                if sub is None:
                    return None
                out.extend(x for x in sub if x not in out)
                if len(out) > MAX_BRACE:
                    return None
            return out
        if j < len(w) and ".." in w[i + 1:j]:  # a sequence {1..9}: words the guard does not build
            return None
        i = w.find("{", i + 1)  # a group without a comma is literal
    return [w]


def _loose(w: str) -> list[str]:  # every word a brace word may reach, a comma-less `{x}` read as `x` too
    s = w
    while True:
        s2 = re.sub(r"\{([^{},]*)\}", r"\1", s)
        if s2 == s:
            break
        s = s2
    out = []
    for x in (w, s):
        for a in (_braces(x) or [x.replace("{", "").replace("}", "")]):
            if a not in out:
                out.append(a)
    return out


def _flags(seg: Segment, ctx: _Ctx) -> dict[str, str]:  # word -> its glob/brace flag ("g", "b", "u"), for the flagged words of the segment and the glob values
    fl = {w: f for w, f in zip(seg.words, seg.globs) if f}
    for x in ctx.vglob:
        fl.setdefault(x, "g")
    return fl


def _flag_of(t: str, fl: Mapping[str, str]) -> str:  # the flag of the word a target came from ("" for a literal)
    if not fl or not any(ch in t for ch in "*?[{"):
        return ""
    if t in fl:
        return fl[t]
    return next((f for w, f in fl.items() if t in w or w in t), "")  # a target cut from a word (of=, --out=)


def _glob_check(t: str, inn: tuple[str | None, ...], st: _State, ctx: _Ctx, name: str | None = None, protect_only: bool = False) -> Verdict | None:  # a glob target, from every directory
    """Protected when the glob may match a protected file (also `orch*` from inside .superlite), in every mode; else the
    glob's part of the path is unknown ("?"): `docs/plans/*` stays in docs/plans, `*/x` may be anywhere."""
    m = re.match(r"^\$(?:\{\w+\}|\w+)/+(.+)$", t)  # `$VAR/rest`: rest judged from an unknown directory
    cut = bool(m) and "$" not in m.group(1) and "`" not in m.group(1)
    if cut:
        t, inn = m.group(1), (None,)
    p = _winpath(t).replace("\\", "/")
    parts = p.split("/")
    k = next((i for i, x in enumerate(parts) if _is_glob(x)), None)
    found = None
    for base in inn:
        full = p if p.startswith("/") else (base + "/" + p if base else p)
        full = _clean(full) if full.startswith("/") else full
        comps = [x for x in full.lower().split("/") if x not in ("", ".")]
        fpat, dpat = (comps[-1] if comps else ""), (comps[-2] if len(comps) > 1 else None)
        near = dpat is None or dpat == ".." or "$" in dpat or (dpat.startswith(".") and fnmatchcase(".superlite", dpat))
        if near and any(fnmatchcase(nm, fpat) for nm in NAMES):
            return Verdict(t, full, "protected")
        if full.startswith("/") and any(fnmatchcase(cf, full.lower()) for cf in ctx.caches):
            return Verdict(t, full, "protected")
        if full.startswith("/") and any(fnmatchcase(hd, full.lower()) or fnmatchcase(hd + "/x", full.lower()) for hd in ctx.harness_dirs):  # a glob onto the T3 identity cache
            return Verdict(t, full, "protected", tag="harness")
        if protect_only:
            continue
        if k is not None:  # a part at or after the first glob that may be `..`: the path may climb out of where the glob points (#1230)
            up = [i for i in range(k, len(parts)) if parts[i] == ".." or (parts[i].startswith(".") and _is_glob(parts[i]) and fnmatchcase("..", parts[i]))]
            if up and not (up == [k] == [len(parts) - 1] and parts[k] != ".." and (base is not None or p.startswith("/")) and all(_apart(r, ctx.projreal) for r in _lands(("/".join(parts[:k]) or ".") if p.startswith("/") else (base or "") + "/" + "/".join(parts[:k])))):  # a lone last dot glob stays outside when its folder is outside the project and the folder's parent (`..`) is apart from it
                v = _unknown(ctx, t)
                if v is not None and (found is None or v.kind == "protected"):
                    found = v
                continue
        ext = GLOB_EXT.fullmatch(parts[k]) if k is not None and k == len(parts) - 1 and name and name != "?" else None  # a cp/mv glob `*.md` keeps its extension
        q = "/".join(parts[:k] + ["?" + (ext.group(1) if ext else "")] + parts[k + 1:]) if k is not None else p
        v = _judge_path(q, base, ctx, name, stays=False)
        if v is not None and (found is None or v.kind == "protected"):
            found = v
    return found


def _check_flagged(t: str, inn: tuple[str | None, ...], st: _State, ctx: _Ctx, name: str | None, flag: str) -> Verdict | None:  # a glob or brace target
    for a in _loose(t):  # a protected file reached through a glob or brace (orch*, {orchestrator.json}): every mode
        v = _glob_check(a, inn, st, ctx, name, True) if _is_glob(a) else _check(a, inn, st, ctx, name)
        if v is not None and v.kind == "protected":
            return v
    alts = [t] if flag == "g" else _braces(t) if flag == "b" else None
    if alts is None:  # a brace the guard cannot expand ({1..9}, a quoted part, too many words): unknown
        return _unknown(ctx, t)
    found = None
    for a in alts:  # a literal brace word: each word it expands to
        v = _glob_check(a, inn, st, ctx, name) if _is_glob(a) else _check(a, inn, st, ctx, name)
        if v is not None and (found is None or v.kind == "protected"):
            found = v
    return found


def _exclude_sub_ok(text: str) -> bool:  # True when the text has no `$(` or backtick inside single quotes (there it is a literal file name) and nothing that may redirect or replace git
    if SHADOW.search(text):
        return False
    q = ""  # the open quote
    i = 0
    while i < len(text):
        c = text[i]
        if q == "'" and c in "$`":  # a substitution sign inside single quotes: a literal name
            return False
        if c == "\\" and q != "'":  # an escaped character
            i += 1
        elif q == c:  # the quote closes
            q = ""
        elif not q and c in "'\"":  # a quote opens
            q = c
        i += 1
    return True


def _brief_name(t: str, inn: tuple[str | None, ...], ctx: _Ctx) -> bool:  # #1503: is t `<dir>/<name>` with plain $NAME parts only in the name, and dir <sd>/briefs or <sd>/scratch (or below) from every directory, with no `..`?
    if ctx.mentions or "/" not in t or "`" in t:  # a protected name in the command wins: the target stays unknown, so the block names it
        return False
    d, last = t.rsplit("/", 1)
    if not d or "$" in d or "?" in d or _is_glob(d) or ".." in d.split("/") or "$" not in last or "$" in NAME_PART.sub("", last) or not last.strip("."):
        return False
    roots = [r for sd in ctx.sds for x in (_clean(_winpath(sd)), os.path.realpath(sd)) for r in (x.rstrip("/") + "/briefs", x.rstrip("/") + "/scratch")]
    for base in inn:
        if not d.startswith("/") and not base:  # an unknown directory
            return False
        full = _clean(_winpath(d)) if d.startswith("/") else _clean((base or "") + "/" + d)
        if not any(x == r or x.startswith(r + "/") for x in (full, os.path.realpath(full)) for r in roots):
            return False
    return bool(inn)


def _check(t: str, inn: tuple[str | None, ...], st: _State, ctx: _Ctx, name: str | None = None, flag: str = "", quoted: bool = False, redir: bool = False) -> Verdict | None:  # verdict for one target from every possible directory
    if _tilde_user(t):  # `~name/x`: a folder the guard cannot name
        return _unknown(ctx, t)
    if EXCLUDE_SUB.match(t) and _exclude_sub_ok(ctx.text):  # git's own answer for the local exclude file (#599), unless GIT_* may redirect it
        return None
    t = _expand(t, st, ctx, True, quoted)
    if not flag and ctx.vglob:  # a glob a variable's value gave
        flag = _flag_of(t, {w: "g" for w in ctx.vglob})
    if flag:  # a glob or brace word: its text is a pattern, not the file
        return _check_flagged(t, inn, st, ctx, name, flag)
    why = ctx.gitwhy if ctx.cmd == "git" else ctx.toolwhy  # git's reason, else a script's subprocess call's (#705)
    word = t if t != "?" else "? (from " + (ctx.cmd or "the command") + (": " + why if why else "") + ")"  # the target as read, before the $VAR/ cut
    m = re.match(r"^\$(?:\{\w+\}|\w+)/+(.+)$", t)  # `$VAR/rest`: rest judged from an unknown directory
    cut = bool(m) and "$" not in m.group(1) and "`" not in m.group(1)
    if cut:
        t, inn = m.group(1), (None,)
    named = redir and not cut and _brief_name(t, inn, ctx)  # a redirect into the briefs or scratch folder whose file name only holds $NAME (#1503)
    if named:
        t = t.rsplit("/", 1)[0] + "/?"  # judged as an unknown file in that folder
    if t == "?" or "$" in t or "`" in t:  # not a literal: unknown
        v = _unknown(ctx, word)
        if v is not None and t == "?" and ctx.cmd != "git":  # the word's cause is toolwhy
            v.site = ctx.toolsite
        return v
    found = None
    for base in inn:
        for w in _places(t, base):  # after a `..`, the kernel's place is written too (#1262); a later mkdir or cd into this path is not sure
            st.shared["written"].add(w)
            if ctx.cmd != "mkdir":  # a mkdir folder is real, not a link
                st.shared["wrote"].update((w, _clean(os.path.realpath(w))) if "\0" not in w else (w,))
                if redir or ctx.cmd not in ("rm", "rmdir", "unlink"):  # where the key came from: a redirect, or any other writer but a remover (#1161)
                    st.shared["redir" if redir else "other"].update((w, _clean(os.path.realpath(w))) if "\0" not in w else (w,))
                low = {k.lower() for k in ((w, _clean(os.path.realpath(w))) if "\0" not in w else (w,))}  # keys compare case-folded: the file system may (#780)
                for k in [k for k in st.shared["scripts"] if k.lower() in low]:  # a later write may change a heredoc script's text: it is unknown from here
                    st.shared["scripts"].pop(k, None)
                if "\0" not in w:  # a key whose real path is the written real path or below it, or whose folder was written here, is unknown (#780)
                    wr, wl = _clean(os.path.realpath(w)).lower(), w.lower()
                    for k in [k for k in st.shared["scripts"] if "\0" not in k and (_clean(os.path.realpath(k)).lower() == wr or _clean(os.path.realpath(k)).lower().startswith(wr.rstrip("/") + "/") or k.lower().startswith(wl.rstrip("/") + "/"))]:
                        st.shared["scripts"].pop(k, None)
                pre = w.split("?", 1)[0] if "?" in w else (w.rstrip("/") + "/" if name else "")  # a folder target or a path with an unknown part: everything below it may change (#780)
                if pre:
                    for k in [k for k in st.shared["scripts"] if k.lower().startswith(pre.lower())]:
                        st.shared["scripts"].pop(k, None)
                if name and name != "?" and "?" not in w and (t.endswith("/") or os.path.isdir(w) or w in st.made):  # the file a cp/mv/ln/install gives inside a folder
                    inner = _clean(w + "/" + name)
                    st.shared["wrote"].update((inner, _clean(os.path.realpath(inner))) if "\0" not in inner else (inner,))
                    if ctx.cmd not in ("rm", "rmdir", "unlink"):
                        st.shared["other"].update((inner, _clean(os.path.realpath(inner))) if "\0" not in inner else (inner,))
        v = _judge_path(t, base, ctx, name, stays=not cut)
        if v is not None and (found is None or v.kind == "protected"):  # protected wins
            found = v
    if (cut or named) and found is not None:  # blocked only because $VAR was unknown: the verdict names that word too
        found.word = word
    return found


def _cd_to(dirs: tuple[str | None, ...], target: str | None, cdpath: bool = False) -> tuple[str | None, ...]:  # each directory after `cd target`; None when unreadable
    if target is None or "$" in target or "`" in target:
        return tuple(None for _ in dirs[:1]) or (None,)
    out = []
    for d in dirs:
        up = target if target.startswith("/") else (d or "") + "/" + target
        if "?" in up.split("/") and ".." in up.split("/")[up.split("/").index("?"):]:  # a `..` through a mktemp folder's `?` (#1217)
            n = None
        elif target.startswith("/"):
            n = _clean(_winpath(target))
        elif d is None or (cdpath and not target.startswith(("./", "../"))):  # CDPATH: unknown
            n = None
        else:
            n = _clean(d + "/" + target)
        if n not in out:
            out.append(n)
    return tuple(out)


def _skip_opts(words: list[str], i: int, short_vals: str, long_vals: Sequence[str]) -> tuple[int, dict[str, str]]:  # index after the options of a wrapper, and the values found
    found: dict[str, str] = {}
    n = len(words)
    while i < n:
        x = words[i]
        if x == "--":
            return i + 1, found
        if x.startswith("--"):
            if "=" in x:
                found[x[2:].split("=", 1)[0]] = x.split("=", 1)[1]
            elif x[2:] in long_vals and i + 1 < n:
                found[x[2:]] = words[i + 1]
                i += 1
        elif x.startswith("-") and len(x) > 1:
            for j in range(1, len(x)):  # a cluster: a value option takes the rest, or the next word
                if x[j] in short_vals:
                    if x[j + 1:]:
                        found[x[j]] = x[j + 1:]
                    elif i + 1 < n:
                        found[x[j]] = words[i + 1]
                        i += 1
                    break
                found.setdefault(x[j], "")  # a flag
        elif ASSIGN.match(x) and short_vals == WRAP["env"][0]:  # env NAME=value
            pass
        else:
            break
        i += 1
    return i, found


def _unwrap(words: list[str], dyn: list[bool], c: _Cmd, st: _State, ctx: _Ctx, bare: list[bool]) -> tuple[list[str], list[bool], tuple[str | None, ...], bool, bool, list[bool]]:  # (command words, dyn, directories, xargs?, shell-on-stdin?, bare)
    inn, xargs, sh = c.inn, False, False
    while words:
        base = _base(words[0])
        pm = PERL_ALARM.fullmatch(words[2]) if base == "perl" and len(words) > 2 and words[1] in ("-e", "-E") and not dyn[2] else None  # `perl -e 'alarm N; exec @ARGV' CMD`: a timeout around CMD
        if pm is not None:
            i = 4 if pm.group(1) == "shift" else 3  # shift takes the duration from the next word
            if words[i:i + 1] == ["--"]:  # perl drops one `--` after the code: the next word is the command
                i += 1
            if words[i:i + 1] and words[i].startswith("-"):  # perl reads it as a switch: the perl-code reading stays
                break
            words, dyn, bare = words[i:], dyn[i:], bare[i:]
            if len(words) == 1:  # one word left: perl's exec hands it to `sh -c`
                words, dyn, bare = ["sh", "-c", words[0]], [False, False, dyn[0]], [True, True, bare[0]]
            continue
        if base in ("uv", "poetry", "pipenv") and words[1:2] == ["run"]:
            i = 2
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in UV_VAL else 1
            if base == "uv" and i < len(words) and (words[i].endswith(".py") or "--script" in words[2:i]):  # a Python script file: `_uv` judges it as `python3 X`
                break
            words, dyn, bare = words[i:], dyn[i:], bare[i:]
            continue
        if base not in WRAP:
            break
        shorts, longs = WRAP[base]
        i, got = _skip_opts(words, 1, shorts, longs)
        if base == "env":  # env NAME=value: set for the command only
            c.cmdenv.update(w.split("=", 1)[0].rstrip("+") for w in words[1:i] if ASSIGN.match(w) and w.split("=", 1)[0].rstrip("+") in PREFIXED)
        if base == "command" and ("v" in got or "V" in got):  # a lookup, not a run
            return [], [], inn, xargs, sh, []
        if base == "timeout" and i < len(words):  # the DURATION
            i += 1
        if base in ("sudo", "env") and ("s" in got or "i" in got or "shell" in got or "login" in got) and base == "sudo":
            sh = i >= len(words)  # sudo -s / -i with no command runs a shell on stdin
        chdir = got.get("C") if base == "env" else got.get("D")
        chdir = got.get("chdir", chdir)
        if chdir is not None:  # env -C and sudo -D change the directory of the command
            inn = _cd_to(inn, _expand(chdir, st, ctx))
        split = got.get("S", got.get("split-string"))  # env -S STRING is a command line
        rest: list[str] = words[i:]
        rdyn: list[bool] = dyn[i:]
        rbare: list[bool] = bare[i:]
        if split is not None:
            segs = guard_lex.split(split)
            if segs:
                sw: list[str] = list(segs[0].words)
                sd: list[bool] = list(segs[0].dyn)
                sb: list[bool] = _bare(segs[0])
                n = 0
                while n < len(sw) and ASSIGN.match(sw[n]):  # leading NAME=value words are env's own: skipped
                    nm = sw[n].split("=", 1)[0].rstrip("+")
                    if nm in PREFIXED:
                        c.cmdenv.add(nm)
                    n += 1
                rest, rdyn, rbare = sw[n:] + rest, sd[n:] + rdyn, sb[n:] + rbare
        xargs = xargs or base == "xargs"
        words, dyn, bare = rest, rdyn, rbare
    if sh and not words:
        words, dyn, bare = ["sh"], [False], [True]
    left: tuple[list[str], list[bool], tuple[str | None, ...], bool, bool, list[bool]] = (words, dyn, inn, xargs, sh, bare)
    return left


def _bare(seg: Segment) -> list[bool]:  # per word: does an expansion sit outside double quotes (a missing entry counts as True)
    return [seg.bare[k] if k < len(seg.bare) else True for k in range(len(seg.words))]


def _defines_function(text: str, segs: list[Segment]) -> bool:  # does the command define a function (its body runs later)? the literal `function` command word, or a one-word `NAME` segment that `NAME() {` in the text defines
    seen = set()  # one-word names whose `NAME() {` search came back empty
    for seg in segs:
        k = _lead(seg)
        if not _lit(seg, k):
            continue
        if seg.words[k] == "function":
            return True
        if len(seg.words) == k + 1 and seg.sep == ";" and seg.words[k] not in seen:
            seen.add(seg.words[k])
            if re.search(r"(^|[;&|{}\s])" + re.escape(seg.words[k]) + r"\s*\(\s*\)\s*\{", text):
                return True
    return False


def _walk_text(text: str, st: _State, ctx: _Ctx, depth: int, force_cond: bool = False) -> Verdict | None:  # verdict for a command line of its own
    if depth > MAX_DEPTH:
        return _unknown(ctx, f"nesting deeper than {MAX_DEPTH}")
    _tick(ctx)
    if "TMPDIR" in text and re.search(r"\bTMPDIR\b", TMPDIR_READ.sub("", text)):  # TMPDIR named other than as a read
        ctx.tmpset = True
    if "mktemp" in text:
        ctx.shadow = ctx.shadow or MKTEMP_SHADOW.search(text) is not None
        ctx.repeats = ctx.repeats or _repeats(text)  # a loop or function body holds the last mktemp: conservative, no brace-matching regex
    segs = guard_lex.split(text)
    ctx.arrays.update(_arrays(text, segs))  # the stored segment keeps its id from being reused
    for seg in segs:  # a heredoc whose delimiter line is missing: its body is judged as commands too
        for r in seg.redirects:
            if r.op in ("<<", "<<-") and not re.search(r"(?m)^\t*" + re.escape(r.target) + r"[ \t]*\r?$", text):
                v = _walk_docs(seg.heredocs, _Cmd(seg, st.dirs, False, False, [], False), st, ctx, depth)
                if v is not None:
                    return v
    func = _defines_function(text, segs)
    loop = func or any(_loopy(s) for s in segs)
    wloop, rolled = func or any(_loopy(s, False) for s in segs), ctx.rolled  # a for loop the walk unrolls runs its copies in order: the variables need no second walk
    # `{ ...; } && cd x`: the lexer flattens the group and drops its `&&`, so every cd may not run
    cond = force_cond or func or re.search(r"\}\s*(&&|\|\|)", text) is not None
    start, before, an, wide = st.dirs, _snap(st), ctx.alias_n, ctx.wide
    v = _walk(segs, st, ctx, depth, cond)
    after, changed = _snap(st), False
    for _ in range(MAX_DIRS):  # a loop or a function runs its body again from where the last run left the shell and the variables
        dirs = _union(start, st.dirs)
        wloop = wloop or ctx.rolled != rolled
        widen = func or ctx.wide != wide  # _walk replays a loop from its own header; a function body, or a loop it could not replay, runs again from the folders the text left (#1776)
        changed = (widen and dirs != start) or (wloop and after != before) or ctx.alias_n != an  # a link added by the last walk may sit before a write of the next one
        if v is not None or not (loop and wloop) or not changed:  # a for loop the walk unrolled ran each copy already
            break
        st.dirs = start = dirs if widen else start
        before, an = after, ctx.alias_n
        v = _walk(segs, st, ctx, depth, cond)
        after = _snap(st)
    else:  # the state still changes after the last round: what changed is unknown
        wloop = wloop or ctx.rolled != rolled
        widen = func or ctx.wide != wide
        changed = (widen and _union(start, st.dirs) != start) or (wloop and after != before)
    if v is None and loop and changed and wloop:
        st.dirs = st.dirs if widen else start  # a loop _walk replayed itself: the text runs again from its own start
        bv, av, bm, am = dict(before[0]), dict(after[0]), dict(before[1]), dict(after[1])
        for name in set(bv) | set(av) | set(bm) | set(am):
            if bv.get(name, _MISSING) != av.get(name, _MISSING) or bm.get(name) != am.get(name):
                st.vars[name] = None
                st.multi.pop(name, None)
        v = _walk(segs, st, ctx, depth, cond)
    return v


def _copy_back(st: _State, st2: _State) -> None:  # take a nested shell's variables back; changed ones keep their earlier value, and its extra values stay possible
    for name, val in st2.vars.items():
        if val is None and name in st2.forced:  # a per-command value is no change of the outer shell
            continue
        if name in st.vars and st.vars[name] != val:
            _assign(st, name, val)
        else:
            st.vars[name] = val
    for name, vals in st2.multi.items():
        have = st.multi.setdefault(name, [])
        for x in vals:
            if x not in have and x != st.vars.get(name):
                have.append(x)
        if not have:
            del st.multi[name]


def _walk_docs(docs: list[str], c: _Cmd, st: _State, ctx: _Ctx, depth: int, shared: bool = False) -> Verdict | None:  # judge heredoc programs as shell text
    for doc in docs:
        st2 = st.fork_for(c)
        v = _walk_text(doc, st2, ctx, depth + 1)
        if v is not None:
            return v
        if shared:  # the shell's own state keeps the program's cd
            c.ok = c.fail = st2.dirs
            _copy_back(st, st2)
    return None


def _is_sl(words: list[str]) -> bool:  # an sl call: `$SL`, or a script that really lies in this scripts folder (a name alone proves nothing)
    def slish(w: str) -> bool:
        if w in ("$SL", "${SL}"):
            return True
        if not w.startswith("/"):  # a relative path depends on the shell's directory: not trusted
            return False
        try:
            real = os.path.realpath(w)
        except ValueError:
            return False
        return real.startswith(os.path.realpath(_HERE).rstrip("/") + "/")
    if not words:
        return False
    if slish(words[0]):
        return True
    if _base(words[0]) in SHELLS:  # the script operand
        for w in words[1:]:
            if not w.startswith("-"):
                return slish(w)
    return False


def _session_start(ctx: _Ctx) -> float | None:  # the session start in epoch seconds from the transcript, read once; None when unknown
    if ctx._start is False:
        ctx._start = guard_files.session_start(ctx.transcript)
    start: float | None = ctx._start
    return start


def _session_written(real: str, ctx: _Ctx) -> bool:  # is the script file (real path) one this session wrote? its scratch folder, else untracked, outside the plugin (unless in the project) and changed since the session start
    low = real.lower()
    for sd in ctx.sds:
        if low.startswith(os.path.join(os.path.realpath(sd), "scratch").lower().rstrip("/") + "/"):
            return True
    if _rel(real, ctx.projreal) is None and (low + "/").startswith(PLUGIN_ROOT.lower().rstrip("/") + "/"):
        return False
    start = _session_start(ctx)
    try:
        if start is not None and os.stat(real).st_mtime < start:
            return False
    except OSError:
        return False
    rc = _git_rc(["ls-files", "--error-unmatch", "--", os.path.basename(real)], os.path.dirname(real), ctx)
    return rc != 0  # tracked only on a clean yes; a git error counts as untracked


def _disk_script(full: str, operand: str, lang: str | None, argv: list[str], c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # verdict for a script file an earlier call of this session wrote; None when the file is no such script
    real = _real(full)
    if real not in ctx.disk:  # each file is read once per call
        text, why, mine = None, None, False
        if os.path.isfile(real):
            mine = _session_written(real, ctx)
            if mine:
                text, why = guard_files.script_text(real)
        ctx.disk[real] = (text, why, mine)
    text, why, mine = ctx.disk[real]
    if not mine or why == "binary":
        return None
    if why:
        return _unknown(ctx, f"{operand}: a script this session wrote, {why}")
    assert text is not None  # script_text gives a text or a why
    name = lang
    if lang is None:
        lang, name = guard_files.script_lang(text)
        if lang is None:
            return _unknown(ctx, f"{operand}: a script this session wrote for {name}, a language the guard cannot judge")
    if lang == "sh":
        st2 = st.fork_for(c)
        st2.nested = True
        return _walk_text(text, st2, ctx, depth + 1)
    return _code_run(lang, text, argv, full, c, st, ctx)


CODE = {"py": ("python3", "-c"), "js": ("node", "-e"), "pl": ("perl", "-e"), "rb": ("ruby", "-e"), "php": ("php", "-r")}  # language -> interpreter and its inline-code flag

def _code_run(lang: str, text: str, argv: list[str], full: str, c: _Cmd, st: _State, ctx: _Ctx) -> Verdict | None:  # verdict for the code of a script file (heredoc-written or on disk) of a non-shell language: its targets judged like inline code, housekeeping included
    interp, flag = CODE[lang]
    w = _argv_sub([interp, flag, text] + list(argv))
    pairs = [(t, "?") for t in _tool_targets(ctx, w, text=ctx.text, file=full, orig=text)]
    if guard_tools.makes_link():  # the script made a second name for a file: every recorded text is stale (#780)
        st.shared["linked"] = True
        st.shared["scripts"].clear()
    v = _code_links(c, st, ctx)
    if v is not None:
        return v
    v = _code_copy_alias(c, st, ctx)
    if v is not None:
        return v
    v = _judge_pairs(pairs, interp, True, text, c, st, ctx)
    ctx.own = set()
    return v


def _lang_of(base: str) -> str:  # the language an interpreter command runs
    return "py" if base.startswith(("python", "pypy")) else {"node": "js", "nodejs": "js", "bun": "js", "perl": "pl", "ruby": "rb", "php": "php"}[base]


class _JsArgs(NamedTuple):  # what a node or bun command line holds
    preloads: list[str]  # the modules its preload options name, in order
    script: int | None  # index of the script file, None for code, a module or stdin
    code: bool  # inline code (-e, -p, --eval, --print) before the script


JS_PRELOAD = frozenset({"-r", "--require", "--import", "--loader", "--experimental-loader", "--preload"})  # node and bun options whose value is a module run before the script
JS_VAL = frozenset({"--input-type", "-C", "--conditions", "--env-file", "--env-file-if-exists", "--title"})  # the other node options that take the next word as a value
JS_CODE = frozenset({"-e", "-p", "--eval", "--print", "-pe", "-ep"})  # node's inline-code options, each followed by the code
BUN_CMDS = frozenset("run test check fmt x repl exec install i add a remove rm update audit dedupe prune outdated link unlink publish patch pm info why build init create c upgrade".split())  # bun's command words: as its first operand they name no script (#1777)


def _js_args(w: list[str]) -> _JsArgs:  # one scan of node's own options: preload modules, script index, inline-code flag; words after the script are its arguments
    pre: list[str] = []
    code = False
    ran = False  # `bun run`: the next operand is the script, whatever its name
    i, n = 1, len(w)
    while i < n:
        x = w[i]
        if x == "--":
            return _JsArgs(pre, i + 1 if i + 1 < n and not code else None, code)
        if x == "-":  # stdin
            return _JsArgs(pre, None, code)
        if x in JS_PRELOAD:
            if i + 1 < n:
                pre.append(w[i + 1])
            i += 2
        elif x in JS_CODE:
            code = True
            i += 2
        elif x in JS_VAL:
            i += 2
        elif w[0] == "bun" and x.startswith("-r") and len(x) > 2:  # bun's attached `-rVALUE`; node rejects that form (#1777)
            pre.append(x[2:])
            i += 1
        elif x.startswith("-"):
            m = re.match(r"--(require|import|loader|experimental-loader|preload)=(.*)", x, re.S)
            if m:
                pre.append(m.group(2))
            elif re.match(r"--(eval|print)=", x):
                code = True
            i += 1
        elif w[0] == "bun" and not ran and not code and x in BUN_CMDS:  # `bun test`, `bun add x`: no script; `bun run X` names one
            if x != "run":
                return _JsArgs(pre, None, code)
            ran = True
            i += 1
        else:  # the script file; with inline code it is an argument
            return _JsArgs(pre, None if code else i, code)
    return _JsArgs(pre, None, code)


def _preloads(mods: list[str], c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # the first verdict among node's preload modules: a local file judged like the script it runs before, a URL the guard cannot read unknown, a bare package or node: builtin passes
    for mod in mods:
        url = re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", mod) is not None
        if mod.startswith("node:") or not (url or mod in (".", "..") or mod.startswith(("./", "../", "/"))):  # a package name or builtin resolves from node_modules, not from a file here
            continue
        v = _unknown(ctx, mod) if url else _run_script(mod, "js", [], c, st, ctx, depth, _node_find)
        if v is not None:
            return v
    return None


NODE_EXT = (".js", ".json", ".node")  # the extensions node adds to a module path, in its order; no .mjs or .cjs
NODE_INFO = frozenset({"-v", "--version", "-h", "--help"})  # as the only argument, node prints and loads no preload
NODE_REF = re.compile(r"\$NODE_OPTIONS(?![A-Za-z0-9_])|\$\{NODE_OPTIONS\}")  # the value's own earlier text, dropped from a NODE_OPTIONS value
NODE_ALT = re.compile(r"\$\{NODE_OPTIONS(:?)([-+])((?:[^{}]|\$\{NODE_OPTIONS\})*)\}")  # `${NODE_OPTIONS:-word}`, `${NODE_OPTIONS:+word}` and the colonless forms


def _node_self(val: str, unset: bool) -> str:  # a NODE_OPTIONS value with the forms that read NODE_OPTIONS itself resolved: unset, its own text adds nothing (#1777)
    def alt(m: re.Match[str]) -> str:
        word: str = m.group(3)  # group 3 always matches when group 2 does
        if m.group(2) == "+":
            return "" if unset else word
        if unset:
            return word
        return m.group(0) if m.group(3) else "${NODE_OPTIONS}"  # a set but empty value may take the default: left unknown

    val = NODE_ALT.sub(alt, val)
    return NODE_REF.sub("", val) if unset else val


def _joined(operand: str, d: str | None) -> str | None:  # the path an operand names from the folder d, None when d is unknown and the operand relative
    return _winpath(operand) if operand.startswith("/") else (d + "/" + operand if d else None)


def _there(path: str, st: _State) -> bool:  # may path be a file when the command runs: on disk, or written or copied by this call
    if os.path.isfile(path):
        return True
    full = _clean(path)
    names = {full.lower(), (_real(full) if "\0" not in full else full).lower()}
    return any(k.lower() in names for k in (*st.shared["scripts"], *st.shared["wrote"])) or _copied(full, st)


def _unread(path: str, st: _State) -> bool:  # did this call write path with a text the guard did not record?
    full = _clean(path)
    return full not in st.shared["scripts"] and full.lower() in {k.lower() for k in st.shared["wrote"]}


def _package_main(folder: str, st: _State) -> str | None:  # the `main` of the folder's package.json (its text from this call, else from disk), None when there is none to read; one past the read limit or unreadable is recorded in st.shared["badpkg"] (its main is unknown, #1777)
    path = folder + "/package.json"
    text = st.shared["scripts"].get(_clean(path))
    try:
        if text is None and os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read((1 << 20) + 1)  # one character past the limit tells a cut text from a whole one
            if len(text) > 1 << 20:  # the `main` may lie in the part not read
                st.shared.setdefault("badpkg", set()).add(_clean(path))
                return None
        data = json.loads(text) if text is not None else None
    except OSError:  # an unreadable manifest has a `main` the guard cannot name
        st.shared.setdefault("badpkg", set()).add(_clean(path))
        return None
    except (ValueError, RecursionError):
        return None
    main_ = data.get("main") if isinstance(data, dict) else None
    return main_ if isinstance(main_, str) and main_ and "\0" not in main_ else None


def _node_candidates(raw: str, st: _State) -> Iterator[str]:  # node's CommonJS order for a path: the file, then the folder's package.json main (as a file, then a folder index), then the folder's index
    if raw.rsplit("/", 1)[-1] not in ("", ".", ".."):  # these name a folder only
        yield raw
        yield from (raw + e for e in NODE_EXT)
    folder = raw.rstrip("/")
    if _unread(folder + "/package.json", st):  # its `main` may name any file: the package.json itself stands for it, a run of which is unknown
        yield folder + "/package.json"
        return
    main_ = _package_main(folder, st)
    if _clean(folder + "/package.json") in st.shared.get("badpkg", ()):  # too big or unreadable: its `main` may name any file, the package.json stands for it
        yield folder + "/package.json"
        return
    if main_ is not None:
        m = _winpath(main_) if main_.startswith("/") else folder + "/" + main_
        yield m
        yield from (m + e for e in NODE_EXT)
        yield from (m + "/index" + e for e in NODE_EXT)
    yield from (folder + "/index" + e for e in NODE_EXT)


def _node_main(operand: str, d: str | None, st: _State) -> str | None:  # the file node runs for its main script operand: the operand resolved to an absolute path first, so `pkg/` is `pkg` and tries pkg.js before pkg/index.js (a preload keeps its trailing slash, #1777)
    return _node_find(operand, d, st, True)


def _node_find(operand: str, d: str | None, st: _State, main: bool = False) -> str | None:  # the file node loads for a path from the folder d: the first candidate there is, else the path as written; None for data or a binary addon
    raw = _joined(operand, d)
    if raw is None:
        return None
    if main:
        raw = _clean(raw)
    hit = next((p for p in _node_candidates(raw, st) if _there(p, st)), raw)
    return None if hit.endswith((".json", ".node")) and not (hit.endswith("/package.json") and (_unread(hit, st) or _clean(hit) in st.shared.get("badpkg", ()))) else hit


def _node_options(base: str, c: _Cmd, st: _State, ctx: _Ctx, depth: int, own_only: bool = False) -> Verdict | None:  # the preloads NODE_OPTIONS gives this node: from the command's own assignment word, else the call's shell variable; an unreadable value is unknown (own_only: a command that is no node, only its own word, #1777)
    own = None  # the last NODE_OPTIONS= word before the command, prefix or env
    for x, d in zip(c.seg.words, c.seg.dyn):
        if x.startswith(("NODE_OPTIONS=", "NODE_OPTIONS+=")):
            own = (x, d)
        elif _base(x) == base and not ASSIGN.match(x):
            break
    if own is None and own_only:
        return None
    vals: list[str | None] = ([] if own_only else [*([st.vars["NODE_OPTIONS"]] if "NODE_OPTIONS" in st.vars else []), *st.multi.get("NODE_OPTIONS", [])])  # earlier values count too, set or not (#1777)
    if own is not None:
        name, val = own[0].split("=", 1)
        val = _node_self(val, "NODE_OPTIONS" not in st.vars)
        if own[1]:
            val = _expand(val, st, ctx, False)
        new = None if own[1] and ("$" in val or "`" in val) else val
        if name.endswith("+") and vals:
            vals = [None if new is None or old is None else old + new for old in vals]
        else:
            vals = [new]
    for val in vals:
        v = _node_value(val, c, st, ctx, depth)
        if v is not None:
            return v
    return None


def _node_value(val: str | None, c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # the first verdict among the preload modules one NODE_OPTIONS value names, from the command's folders; None (unreadable) is unknown
    try:
        words = None if val is None else shlex.split(val)
    except ValueError:
        words = None
    if words is None:
        return _unknown(ctx, "$NODE_OPTIONS")
    mods = []
    for i, x in enumerate(words):
        m = re.match(r"--(require|import|loader|experimental-loader|preload)=(.*)", x, re.S)
        if m:
            mods.append(m.group(2))
        elif x in JS_PRELOAD and i + 1 < len(words):
            mods.append(words[i + 1])
    return _preloads(mods, c, st, ctx, depth)


def _perl_mod(val: str, mods: list[str]) -> None:  # add the module file a perl -M or -m value names: `X`, `-X`, `X=args`, `X qw(...)`
    name = re.split(r"[= ]", val.removeprefix("-"), maxsplit=1)[0]
    if re.fullmatch(r"[A-Za-z_]\w*(?:(?:::|')\w+)*", name):
        mods.append(name.replace("::", "/").replace("'", "/") + ".pm")


def _lib_args(lang: str, w: list[str]) -> tuple[list[str], list[str]]:  # (-I folders, preloaded modules) among ruby's or perl's own options, before the script or `--`
    dirs: list[str] = []
    mods: list[str] = []
    vals = "rI" if lang == "rb" else "MmI"  # the cluster letters that take the rest of the word as a value
    stop = "eEiFKxCW" if lang == "rb" else "eEiFxCdDV"  # those whose rest of the word is their own text, never an option letter
    code = r"-[acdhlnpswvyWT0-9]*e" if lang == "rb" else r"-[acfnpsStTuUwWXlg0-7]*[eE]"  # a cluster ending in the code flag takes the next word
    i, n = 1, len(w)
    while i < n:
        x = w[i]
        if x in ("-", "--") or not x.startswith("-"):
            break
        if x == "-I" or (lang == "rb" and x == "-r"):
            if i + 1 < n:
                (dirs if x == "-I" else mods).append(w[i + 1])
            i += 2
            continue
        if x.startswith("-I"):
            dirs.append(x[2:])
        elif lang == "rb" and x.startswith("-r"):
            mods.append(x[2:])
        elif lang == "pl" and x[:2] in ("-M", "-m"):  # attached only; `-M-X`, `-MX=args`, `-M'X qw(...)'`
            _perl_mod(x[2:], mods)
        elif re.fullmatch(code, x) or (lang == "rb" and x in ("-E", "-C")):
            i += 1
        elif not x.startswith("--"):  # a cluster (`-wr./x`, `-wMx`, `-wI dir`): its first value letter takes the rest of the word, the rest of the cluster is its value (#1777)
            for ch in x[2:]:
                if ch in vals:
                    rest = x[x.index(ch, 2) + 1:]
                    if ch == "I" or lang == "rb":  # a ruby -r or any -I takes the next word when nothing follows
                        if not rest and i + 1 < n:
                            rest, i = w[i + 1], i + 1
                        (dirs if ch == "I" else mods).append(rest)
                    else:
                        _perl_mod(rest, mods)
                    break
                if ch in stop:  # an option that takes the rest of the word as its own text
                    break
        i += 1
    return dirs, mods


def _lib_preloads(lang: str, w: list[str], c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # the first verdict among ruby's -r and perl's -M modules found as files: a ruby path from the shell folder, a bare name through the -I folders only; one found nowhere is a gem or core module
    dirs, mods = _lib_args(lang, w)
    dirs = [_expand(x, st, ctx) for x in dirs]
    for mod in mods:
        path = lang == "rb" and mod.startswith(("/", "./", "../"))
        name = mod + ".rb" if lang == "rb" and not mod.endswith(".rb") else mod

        def find(op: str, d: str | None, st: _State, path: bool = path) -> str | None:  # the module's file from the shell folder d
            if path:
                return _joined(op, d)
            for lib in dirs:
                raw = _joined(lib.rstrip("/") + "/" + op, d) if lib and "$" not in lib and "`" not in lib else None
                if raw is not None and _there(raw, st):
                    return raw
            return None

        v = _run_script(name, lang, [], c, st, ctx, depth, find)
        if v is not None:
            return v
    return None


def _operand(base: str, w: list[str]) -> int | None:  # index of the script file an interpreter runs, None for code, a module or stdin
    i, n, lang = 1, len(w), _lang_of(base)
    if lang == "js":
        return _js_args(w).script
    while i < n:
        x = w[i]
        if x == "-" or x in ("-m", "-c", "-e", "-E", "-p", "-r", "--eval", "--print") and not (x == "-r" and lang in ("js", "rb")) and not (x == "-E" and lang != "pl") and not (x == "-p" and lang != "js"):  # -E is a Python flag, -p a Perl one
            return None
        if x in ("-W", "-X") or (lang == "js" and x in ("-r", "--require")) or (lang == "rb" and x == "-r") or (lang in ("pl", "rb") and x == "-I") or (lang == "php" and x == "-f"):  # an option with a value; php -f names the file
            if lang == "php" and x == "-f":
                return i + 1 if i + 1 < n else None
            i += 2
        elif x.startswith("-") and x != "--":
            i += 1
        else:
            return i + (x == "--") if i + (x == "--") < n else None
    return None


def _uv(words: list[str], c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # `uv run [options] X.py` and `uv run --script X` as `python3 X`
    i, n = 2, len(words)
    while i < n:
        x = words[i]
        if x == "--":
            i += 1
            break
        if x in UV_VAL:
            i += 1
        elif not x.startswith("-"):
            break
        i += 1
    if i >= n:
        return None
    return _run_script(words[i], "py", words[i + 1:], c, st, ctx, depth)


def _run_script(operand: str, lang: str | None, argv: list[str], c: _Cmd, st: _State, ctx: _Ctx, depth: int, find: Callable[[str, str | None, _State], str | None] | None = None) -> Verdict | None:  # verdict for a script file (find: the file an interpreter loads for the operand from a folder, None for nothing to judge): its text from a heredoc of this call (judged like a -c body), any other write of it is unknown, else a file an earlier call of this session wrote, judged by its text
    operand = _expand(operand, st, ctx)
    if "$" in operand or "`" in operand:
        return None
    seen = set()
    vs = []
    for d in c.inn:
        raw = _joined(operand, d) if find is None else find(operand, d, st)
        if raw is None:
            continue
        places = [(_clean(raw), False)]
        if ".." in raw.split("/") and "?" not in raw.split("/") and "\0" not in raw:
            if _after_alias(raw, ctx):  # a `..` after a link this call made: the kernel's place is unknown (#1277)
                u = _unknown(ctx, operand)
                if u is not None:
                    vs.append(u)
            else:
                kernel = _land(raw)
                if kernel != _real(places[0][0]):
                    places.append((kernel, True))
        for full, kern in places:
            if full in seen:
                continue
            seen.add(full)
            v = _run_place(full, kern, operand, lang, argv, c, st, ctx, depth)
            if v is not None:
                vs.append(v)
        if len(vs) == 1 and len(places) == 1:
            return vs[0]
    return _both(vs)


def _after_alias(raw: str, ctx: _Ctx) -> bool:  # does a prefix of raw before a `..` lie at or below a link this call made? (#1277)
    parts = raw.split("/")
    for j, x in enumerate(parts):
        if x == ".." and j:
            pre = "/".join(parts[:j]) or "/"
            for f in {_clean(pre).lower(), _real(pre).lower()}:
                if any(f == k or f.startswith(k.rstrip("/") + "/") for k in ctx.aliases):
                    return True
    return False


def _run_place(full: str, kern: bool, operand: str, lang: str | None, argv: list[str], c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # the verdict for a script run at one place: recorded text, an unknown write, a copy, or the file on disk
    scripts = st.shared["scripts"]
    real = _real(full) if "\0" not in full else full
    key = next((k for k in (full, real) if k in scripts), None)  # a text recorded at the file's real path is its text, however the run spells it
    if key is None and kern:
        key = next((k for k in scripts if "\0" not in k and _real(k) == real), None)
    if key is not None:
        if lang is None and guard_files.script_lang(scripts[key])[0] in CODE:  # run by its path: the shebang names the language
            return _code_run(guard_files.script_lang(scripts[key])[0] or "", scripts[key], argv, full, c, st, ctx)
        if lang in CODE:
            return _code_run(lang, scripts[key], argv, full, c, st, ctx)
        st2 = st.fork_for(c)
        st2.nested = True
        return _walk_text(scripts[key], st2, ctx, depth + 1)
    if {full.lower(), real.lower()} & {k.lower() for k in st.shared["wrote"]}:
        return _unknown(ctx, operand + CHANGED)
    if any(k.endswith("/?") and x.startswith(k[:-1].lower()) for k in st.shared["wrote"] for x in (full.lower(), real.lower())):  # a folder this call wrote a file of unknown name into (#1503): the script may be that file
        return _unknown(ctx, operand + CHANGED)
    if _copied(full, st):
        return _unknown(ctx, f"{operand}: a copy in this call may have written it; copy it by its literal name to have its text judged")
    if _clean(full) in st.shared.get("badpkg", ()):  # a package.json too big or unreadable to name its `main` (#1777)
        return _unknown(ctx, f"{operand}: its package.json is too big or unreadable to name its main file")
    return _disk_script(full, operand, lang, argv, c, st, ctx, depth)


def _shell(words: list[str], dyn: list[bool], c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # a shell's -c body, stdin program or process substitution
    i, n, body, bi, has_s = 1, len(words), None, -1, False
    while i < n:
        x = words[i]
        if x == "--":
            i += 1
            break
        if x in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
            i += 2
        elif x.startswith(("-", "+")) and not x.startswith("--") and len(x) > 1:
            has_s = has_s or "s" in x[1:]
            if "c" in x[1:] and x[0] == "-" and i + 1 < n:
                body, bi = words[i + 1], i + 1
                i += 1
            elif ("o" in x[1:] or "O" in x[1:]) and i + 1 < n:  # `-euo pipefail`: the option name is no script
                i += 1
            i += 1
        elif x.startswith("--"):
            i += 1
        else:
            break
    if body is not None:
        text = _expand(body, st, ctx, False) if dyn[bi] else body
        st2 = st.fork_for(c)
        st2.nested = True
        v = _walk_text(text, st2, ctx, depth + 1)
        if v is None and (dyn[bi] or STDIN_READ.search(text)):  # a body that runs its stdin takes the heredocs
            v = _walk_docs(c.docs, c, st, ctx, depth)
        return v
    script = words[i] if i < n else None
    if script is not None and (script.startswith(("<(", ">("))):  # process substitution: a program the guard cannot read
        return _unknown(ctx, script)
    if script is not None and not has_s and script not in ("/dev/stdin", "/dev/fd/0", "-"):  # a script file
        return _run_script(script, "sh", words[i + 1:], c, st, ctx, depth)
    if c.docs:
        return _walk_docs(c.docs, c, st, ctx, depth)
    if has_s or script is None or script in ("/dev/stdin", "/dev/fd/0", "-"):  # `sh < x.sh`, `sh -s < x.sh`, `sh - < x.sh`: the file on stdin is the program
        for r in c.seg.redirects:
            if r.op == "<" and r.target and not r.target.startswith(("<(", ">(", "&")):
                return _run_script(r.target, "sh", [], c, st, ctx, depth)
    return _unknown(ctx, f"program piped into {words[0]}") if c.piped else None  # a program piped in: unknown


EVAL_SUBST = re.compile(r"\$\(([^()$`]*)\)|`([^`$()]*)`")  # a command substitution without a nested $ or backtick
EVAL_UNSAFE = re.compile(r"[$`*?\[<>|&;(){}\n]")  # a character that makes a substitution not plainly literal


def _printf_text(words: list[str]) -> str | None:  # the output of printf F W... for %s, %%, \n, \t, \\; None for anything else
    fmt, args, i = words[0], words[1:], 0
    out: list[str] = []
    while True:  # the format is reused while words remain
        j, used = 0, False
        while j < len(fmt):
            ch = fmt[j]
            if ch == "%" and fmt[j + 1:j + 2] == "s":
                out.append(args[i] if i < len(args) else "")
                i, used, j = i + 1, True, j + 2
            elif ch == "%" and fmt[j + 1:j + 2] == "%":
                out.append("%")
                j += 2
            elif ch == "\\" and fmt[j + 1:j + 2] in ("n", "t", "\\"):
                out.append({"n": "\n", "t": "\t", "\\": "\\"}[fmt[j + 1]])
                j += 2
            elif ch in "%\\":
                return None
            else:
                out.append(ch)
                j += 1
        if not used or i >= len(args):
            return "".join(out)


def _subst_output(inner: str) -> str | None:  # the text of `echo W...` or `printf F W...` with literal words, else None
    if EVAL_UNSAFE.search(inner):  # a variable, glob, redirect or control operator: not plainly literal
        return None
    try:
        w = shlex.split(inner)
    except ValueError:
        return None
    if not w:
        return None
    if w[0] == "echo":
        a = w[1:]
        if a[:1] == ["-n"]:
            a = a[1:]
        if a and re.fullmatch(r"-[A-Za-z]+", a[0]):  # any other option: not resolvable
            return None
        return " ".join(a)
    if w[0] == "printf" and len(w) > 1:
        return _printf_text(w[1:])
    return None


def _eval_resolve(part: str) -> str:  # the part with each resolvable echo/printf substitution replaced by its output
    def sub(m: re.Match[str]) -> str:
        out = _subst_output(m.group(1) if m.group(1) is not None else m.group(2))
        return m.group(0) if out is None else out.rstrip("\n")  # a substitution cuts trailing newlines
    return EVAL_SUBST.sub(sub, part)


SED_SCRIPT = re.compile(r"(?:(?:\d+|\$|/[^/\\]*/)(?:,(?:\d+|\$|/[^/\\]*/))?)?p")  # a print-only sed script
SHADOWED = re.compile(r"\bPATH\+?=|\b(?:alias|unalias|builtin|command|enable|hash)\b")  # a command that may swap the program


def _written_below(keys: Iterable[str], st: _State, only: Iterable[str] | None = None) -> bool:  # does a path in keys equal a key this call wrote, lie below one, or match one holding an unknown part (`?`, `$`) whose literal prefix leads it? (#780)
    for k in (*st.shared["wrote"], *st.shared["scripts"]) if only is None else only:
        k = k.lower()
        pre = re.split(r"[?$]", k, maxsplit=1)[0]
        for x in (y.lower() for y in keys):
            if x == k or x.startswith(k.rstrip("/") + "/") or (pre != k and x.startswith(pre)):
                return True
    return False


def _print_only(body: str, c: _Cmd, st: _State, ctx: _Ctx, earlier: bool = False) -> bool:  # is the body one `cat`/`head`/`tail`/`sed -n 'Np'` of literal git-tracked files (not scratch, not written by this call)? (#781)
    if st.shared.get("linked"):  # a link made in this call: a read may see a write through its other name (#780)
        return False
    segs = guard_lex.split(body)
    if len(segs) != 1:
        return False
    sg = segs[0]
    w = sg.words
    if (not w or sg.redirects or sg.heredocs or sg.bodies or sg.subshell is not None or sg.sep or sg.arith is not None
            or any(sg.dyn) or any(sg.globs) or any(not x for x in w) or "PATH" in c.cmdenv):
        return False
    name = w[0]
    if earlier or name not in ("cat", "head", "tail", "sed") or SHADOWED.search(ctx.text) or re.search(
            r"(?:\b" + name + r"\s*\(\s*\)|\bfunction\s+" + name + r"\b)", ctx.text):  # a function of that name
        return False
    rest, files = w[1:], []
    if name in ("head", "tail"):
        if len(rest) >= 2 and rest[0] == "-n" and re.fullmatch(r"\d+", rest[1]):
            rest = rest[2:]
        elif rest and re.fullmatch(r"-n\d+", rest[0]):
            rest = rest[1:]
        files = rest
    elif name == "cat":
        files = rest
    else:  # sed -n with -e scripts, or one script word
        if not rest or rest[0] != "-n":
            return False
        rest, scripts = rest[1:], []
        while len(rest) >= 2 and rest[0] == "-e":
            scripts.append(rest[1])
            rest = rest[2:]
        if not scripts:
            if not rest:
                return False
            scripts, rest = [rest[0]], rest[1:]
        if any(not SED_SCRIPT.fullmatch(x) for x in scripts):
            return False
        files = rest
    if not files or any(x.startswith(("-", "~")) or "\0" in x or re.search(r"[$`*?\[{]", x) for x in files):
        return False
    scr = [os.path.join(os.path.realpath(d), "scratch").lower().rstrip("/") + "/" for d in ctx.sds]
    for d in c.inn:
        if d is None:
            return False
        for x in files:
            full = _clean(_winpath(x) if x.startswith("/") else d + "/" + x)
            real = _real(full)
            if _written_below((full, real), st) or any(real.lower().startswith(q) for q in scr):
                return False
            if not os.path.isfile(real) or _git_rc(["ls-files", "--error-unmatch", "--", os.path.basename(real)], os.path.dirname(real), ctx) != 0:
                return False
    return True


def _source_or_eval(base: str, words: list[str], dyn: list[bool], c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # eval and source/. run in the shell's own state
    earlier = st.shared.get("sourced", False)  # a source, . or eval ran before in this call: it may have defined cat, sed, head or tail (#781)
    st.shared["sourced"] = True
    if base == "eval":
        parts = [_expand(w, st, ctx, False) if d else w for w, d in zip(words[1:], dyn[1:])]
        parts = [_eval_resolve(p) if ("$(" in p or "`" in p) else p for p in parts]
        st2 = st.fork_for(c)
        v = _walk_text(" ".join(parts), st2, ctx, depth + 1)
        if v is not None:
            return v
        c.ok = c.fail = st2.dirs
        if c.persist:
            _copy_back(st, st2)
        dynamic = [p for p in parts if "$" in p or "`" in p]
        if dynamic:  # a body the guard cannot read: it may cd, and may read the heredocs
            c.ok = c.fail = (None,)
            for p in dynamic:
                if not (STDIN_READ.search(p) or re.fullmatch(r"\$\(\s*ssh-agent\b[^()]*\)|`\s*ssh-agent\b[^`]*`", p.strip())):
                    return _unknown(ctx, "eval " + _flat(p) + ": text the guard cannot resolve")
            return _walk_docs(c.docs, c, st, ctx, depth)
        return None
    operand = words[1] if len(words) > 1 else None  # source / .
    if operand is not None and operand.startswith(("<(", ">(")):
        if len(words) == 2 and not dyn[0] and operand.startswith("<(") and operand.endswith(")") and _print_only(operand[2:-1], c, st, ctx, earlier):
            c.ok = c.fail = (None,)  # the sourced lines may cd
            return None
        return _unknown(ctx, operand)
    if operand in ("/dev/stdin", "/dev/fd/0") or (operand is None and c.docs):
        if c.docs:
            return _walk_docs(c.docs, c, st, ctx, depth, shared=True)
        return _unknown(ctx, f"program piped into {words[0]}") if c.piped else None
    if operand is not None and ACTIVATE.search(operand) and ".." not in operand.split("/"):
        return None
    c.ok = c.fail = (None,)  # a script file may cd
    return _run_script(operand, "sh", words[2:], c, st, ctx, depth) if operand is not None else None


def _cd(base: str, words: list[str], c: _Cmd, st: _State, ctx: _Ctx) -> None:  # the directories after cd, pushd, popd
    if not c.persist:  # a cd in a pipeline or a background job does not move the shell
        return
    inn = c.inn
    ops = [w for w in words[1:] if w not in ("-L", "-P", "-e", "-@", "--")]
    new = None
    if base == "popd":
        if not st.stack:  # fails: the directory stays
            return
        new = st.stack.pop()
    elif base == "pushd" and not ops:  # swaps with the top of the stack
        if not st.stack:
            return
        new = st.stack.pop()
        st.stack.append(inn)
    else:
        if len(ops) > 1:  # more than one operand: cd fails
            return
        if base == "pushd":
            st.stack.append(inn)
        if not ops:
            new = _cd_to(inn, None if "HOME" in c.cmdenv else _expand("~", st, ctx))  # an assigned HOME is the home; an unknown one makes the directory unknown
        elif ops[0] == "-":
            new = st.old
        else:
            new = _cd_to(inn, _expand(ops[0], st, ctx), ctx.cdpath)
            if _flags(c.seg, ctx).get(ops[0]) or _tilde_user(ops[0]):  # `cd .superl*`, `cd ~user`: a folder the guard cannot name
                new = (None,)
        if ops and (ops[0] == "-" or ".." in ops[0].split("/")) and any(
                d is None or _rel(_real(d), ctx.projreal) is None for d in inn):  # `cd ..` / `cd -` from outside
            new = (None,)  # the old guard's rule: a step back from outside lands nowhere it can name
    if st.nested or st.shared.get("void"):  # a cd in a -c body, or after a cd spelled with quotes: unknown
        new = (None,)
    if any(q and w in ("cd", "pushd", "popd") for w, q in zip(c.seg.words, c.seg.quoted)):  # c''d: later cds unknown
        st.shared["void"] = True  # the old guard could not read such a cd; parity keeps every later cd unknown
    sure = (not c.cond and not st.shared["disturbed"]
            and all(d is not None and d not in st.shared["written"]
                    and (_made(d, st, ctx) or (not _in_fresh(d, ctx) and os.path.isdir(d) and os.access(_real(d), os.X_OK))) for d in new))
    missing = any(d is not None and not _made(d, st, ctx) and (_in_fresh(d, ctx) or not os.path.isdir(d)) for d in new)
    if "PWD" in st.vars:  # bash sets PWD on a cd: an assigned one is gone, or unknown when the cd may not have run
        if sure:
            st.vars.pop("PWD")
            st.multi.pop("PWD", None)
        else:
            st.vars["PWD"] = None
    st.vars.pop("OLDPWD", None)  # bash sets OLDPWD on a cd too
    st.multi.pop("OLDPWD", None)
    st.old = inn
    c.ok = _union(new, inn) if c.cond else tuple(new)
    c.fail = () if sure else (_union(inn, (None,)) if missing else inn)  # after `cd nope;` the old guard knew no folder


def _mkdir(words: list[str], c: _Cmd, st: _State, ctx: _Ctx) -> None:  # `mkdir -p X && cd X`: the folder exists after mkdir succeeds
    flags = [w for w in words[1:] if w.startswith("-")]
    if not c.persist or c.seg.sep not in ("&&", ";", "\n") or not any(f == "--parents" or (not f.startswith("--") and "p" in f) for f in flags):
        return
    if any(f.startswith(("-m", "--mode")) or (not f.startswith("--") and "m" in f) for f in flags):  # a mode may lock it
        return
    sure = not c.cond and not st.shared["disturbed"]
    for w in words[1:]:
        if not w.startswith("-"):
            for d in _cd_to(c.inn, _expand(w, st, ctx)):
                if d is None:
                    sure = False
                    continue
                written = st.shared["written"]
                if any(d == x or d.startswith(x.rstrip("/") + "/") for x in written):  # a file the command wrote
                    sure = False
                    continue
                while d != "/" and not os.path.exists(d):  # each missing folder up to the nearest existing ancestor
                    st.made.add(d)
                    d = os.path.dirname(d) or "/"
                sure = sure and os.path.isdir(d) and os.access(d, os.W_OK | os.X_OK)
    if sure:  # mkdir -p cannot fail here: the chain goes on
        c.fail = ()


GLOB_EXT = re.compile(r"[*?]+(\.[A-Za-z0-9]+)")  # `*.md`: any stem, one literal extension


def _source_name(w: list[str], t: str) -> str:  # the file name a cp/mv/ln/install of the first source would give inside folder t
    own = GLOB_EXT.fullmatch(t.rstrip("/").rsplit("/", 1)[-1])
    if own and w[0] == "mv" and t in w[1:]:  # mv removes a glob source: the files it names share the extension
        named: str = "x" + own.group(1)
        return named
    for x in w[1:]:
        if not x.startswith("-") and x.rstrip("/") != t.rstrip("/"):
            if x.endswith("/") and w[0] in ("rsync", "cp") and len(x) > 1:  # `src/` copies its contents (rsync, BSD cp): any name
                return "?"
            nm = x.rstrip("/").rsplit("/", 1)[-1]
            if nm and any(ch in nm for ch in "*?[") and "$" not in nm and "`" not in nm:  # a glob: the files share its literal extension when every source says so
                exts = {(gm.group(1) if (gm := GLOB_EXT.fullmatch(y.rstrip("/").rsplit("/", 1)[-1])) else None) for y in w[1:] if not y.startswith("-") and y.rstrip("/") != t.rstrip("/")}
                only = next(iter(exts)) if len(exts) == 1 else None
                shared_ext: str = "x" + only if only is not None and w[0] in ("cp", "mv") else "?"
                return shared_ext
            return nm if nm and not any(ch in nm for ch in "$`*?[") else "?"
    return "?"


def _find(words: list[str], c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # find -delete, -fprint and -exec over the start paths
    i, n, starts = 1, len(words), []
    while i < n and words[i] in ("-H", "-L", "-P"):
        i += 1
    while i < n and not (words[i].startswith("-") or words[i] in ("(", "!", ")")):
        starts.append(words[i])
        i += 1
    starts = starts or ["."]
    reach = [p.rstrip("/") + "/" + v if p.rstrip("/") else "/" + v for p in starts for v in FIND_VARIANTS]
    fl = _flags(c.seg, ctx)
    j = i
    while j < n:
        tok = words[j]
        if tok == "-delete":
            for t in reach:
                v = _check(t, c.inn, st, ctx, None, _flag_of(t, fl))
                if v is not None:
                    return v
        elif tok in ("-fprint", "-fprint0", "-fls", "-fprintf") and j + 1 < n:
            v = _check(words[j + 1], c.inn, st, ctx, None, _flag_of(words[j + 1], fl))
            if v is not None:
                return v
        elif tok in ("-exec", "-execdir", "-ok", "-okdir"):
            k = j + 1
            while k < n and words[k] not in (";", "+"):
                k += 1
            cmd = words[j + 1:k]
            for t in reach:  # {} stands for a file below each start path
                sub = [x.replace("{}", t) for x in cmd]
                c2 = _Cmd(c.seg, c.inn, False, False, [], c.cond)
                c2.cmdenv = set(c.cmdenv)
                v = _run_words(sub, [False] * len(sub), c2, st, ctx, depth)
                if v is not None:
                    return v
            j = k
        j += 1
    return None


def _argv_sub(w: list[str]) -> list[str]:  # Python code with sys.argv[N] replaced by the N-th word after the code, when it is plain
    if "-c" not in w[1:] or w.index("-c", 1) + 1 >= len(w):
        return w
    k = w.index("-c", 1) + 1
    rest = w[k + 1:]

    def sub(m: re.Match[str]) -> str:
        n = int(m.group(1))
        a = rest[n - 1] if 1 <= n <= len(rest) else None
        return m.group(0) if a is None or any(ch in a for ch in "'\"\\\n$`") else repr(a)
    return w[:k] + [re.sub(r"\b(?:sys\.)?argv\[(\d+)\]", sub, w[k])] + rest


def _argv_code(w: list[str]) -> str | None:  # the Python code word after -c as written, before _argv_sub, None without one
    k = w.index("-c", 1) + 1 if "-c" in w[1:] else len(w)
    return w[k] if k < len(w) else None


def _patch_dir(w: list[str]) -> str:  # the folder `patch -d DIR` works in, "." without -d
    for i, x in enumerate(w[1:], 1):
        if x in ("-d", "--directory") and i + 1 < len(w):
            return w[i + 1]
        if x.startswith("--directory="):
            return x.split("=", 1)[1]
        if x.startswith("-d") and len(x) > 2:
            return x[2:]
    return "."


def _link_hit(src: str, dests: Iterable[str], inn: tuple[str | None, ...], st: _State, ctx: _Ctx) -> Verdict | None:  # protected verdict when a link's source is a protected file (or the run folder)
    cands = [src]  # a symbolic link's relative source is read from the link's folder, a hard link's from the shell's
    if not src.startswith(("/", "~", "$")) and len(src) > 1 and src[1] != ":":
        for t in dests:
            if t != "?" and not t.endswith("?"):
                cands.append(t.rstrip("/") + "/../" + src if not t.endswith("/") else t + src)
                cands.append(t.rstrip("/") + "/" + src)
    for cand in cands:
        cand = _expand(cand, st, ctx)
        if cand == "?" or "$" in cand or "`" in cand:  # not a literal: unknown, protected only next to a protected name
            if ctx.mentions:
                return Verdict(src, src, "protected")
            continue
        for a in (_loose(cand) if (_is_glob(cand) or "{" in cand) else [cand]):
            if _is_glob(a):
                v = _glob_check(a, inn, st, ctx, None, True)
                if v is not None and v.kind == "protected":
                    return v
                continue
            for lit in (a, a.rstrip("/") + "/orchestrator.json"):  # the source, or a folder that holds the run file
                for base in inn:
                    v = _judge_path(lit, base, ctx)
                    if v is not None and (v.kind == "protected" or (lit == a and os.path.isfile(v.abs))):  # an existing code file: a hard link to it is a second way to write it
                        return v
    return None


def _outside_dests(dests: Iterable[str], inn: tuple[str | None, ...], st: _State, ctx: _Ctx) -> list[tuple[str, str | None, bool]]:  # (folder, name written) of each link destination whose real path lies outside the project, a folder that holds the project too; a `?` part counts below an outside prefix that does not hold the project
    out = []
    for t in dests:
        e = _expand(t, st, ctx)
        if e == "?" or "$" in e or "`" in e:  # an unknown destination: no claim
            continue
        parts = e.split("/")
        pre = "/".join(parts[:parts.index("?")]) if "?" in parts else e
        for base in inn:
            if (base is None and not pre.startswith("/")) or not pre:
                continue
            reals = _lands(pre if pre.startswith("/") else (base or "") + "/" + pre)
            if any(_rel(r, ctx.projreal) is None and not ("?" in parts and _holds(r, ctx.projreal)) for r in reals):
                out.append((e, base, "?" in parts))
    return out


def _link_escape(src: str, symbolic: bool, outs: list[tuple[str, str | None, bool]], inn: tuple[str | None, ...], st: _State, ctx: _Ctx) -> Verdict | None:  # a link made outside the project whose source lies inside it reaches the project from a place the guard does not judge (#1230)
    s0 = _expand(src, st, ctx)
    if s0 == "?" or "$" in s0 or "`" in s0:
        return _unknown(ctx, src)
    rel_src = not s0.startswith(("/", "~")) and not (len(s0) > 1 and s0[1] == ":")
    cands = []  # (source path, folder it reads from)
    for e, base, holes in outs:
        if not rel_src:
            cands.append((s0, base))
        elif symbolic:  # a symbolic link's relative source is read from the link's folder (a `?` part there: unknown below)
            cands.append((e.rstrip("/") + "/../" + s0 if not e.endswith("/") else e + s0, base))
            cands.append((e.rstrip("/") + "/" + s0, base))
        else:  # a hard link's, from the shell's
            cands.append((s0, base))
    for cand, base in cands:
        if (base is None and not cand.startswith("/")) or "?" in cand.split("/"):
            return _unknown(ctx, src)
        for a in (_loose(cand) if (_is_glob(cand) or "{" in cand) else [cand]):
            if _is_glob(a):  # the part before the first glob: in the project, refuse; holds it, unknown
                head = re.split(r"[*?\[{]", a, maxsplit=1)[0]
                pre = (head.rsplit("/", 1)[0] or "/") if "/" in head else "."  # no `/` before the first glob: the folder it reads from
            else:
                pre = a
            for real in _lands(pre if pre.startswith("/") else (base or "") + "/" + pre):
                rel = _rel(real, ctx.projreal)
                if rel is not None:
                    break
                if _holds(real, ctx.projreal):
                    return _unknown(ctx, src)
            else:  # outside in every form
                continue
            v = _judge_path(a if not _is_glob(a) else pre, base, ctx)
            kind = "protected" if v is not None and v.kind == "protected" else ctx.kind
            return Verdict(rel or ".", ctx.projn + "/" + rel if rel else ctx.projn, kind)
    return None


def _tree_why(top: str) -> str:  # why a folder is no plain tree: more than MAX_TREE entries, a run or git name, no plain file; a link below is removed, never followed; "" when ok, any doubt is a reason
    try:
        n, todo = 0, [top]
        while todo:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    n += 1
                    rel = os.path.relpath(e.path, top).replace(os.sep, "/")
                    if n > MAX_TREE:
                        return f"more than {MAX_TREE} entries"
                    if e.name in (".git", ".superlite") or e.name.lower() in NAMES:
                        return "holds .git, .superlite or a run file"
                    if e.is_symlink() or (not e.is_dir(follow_symlinks=False) and e.stat(follow_symlinks=False).st_nlink != 1):  # rm drops this name only (#1458)
                        continue
                    if e.is_dir(follow_symlinks=False):
                        todo.append(e.path)
                    elif not e.is_file(follow_symlinks=False):
                        return f"not a plain file {rel}"
        return ""
    except OSError:
        return "unreadable folder"


def _tree_ok(top: str) -> bool:  # a folder of plain files, folders and links (removed, never followed), no run or git name; any doubt is False
    return not _tree_why(top)


def _owns_within(rel: str, owns: list[str]) -> bool:  # does a task own the folder, a file below it, or a glob that may reach below it?
    from superlite.core.git import owns_match  # lazy
    if owns_match(rel, owns):  # the folder or one above it
        return True
    for o in owns:
        if "*" not in o:
            if (o.rstrip("/") + "/").startswith(rel + "/"):  # the folder itself or an owned file below
                return True
        else:
            lit = o.split("*", 1)[0]
            if (rel + "/").startswith(lit) or lit.startswith(rel + "/"):  # the glob may reach below
                return True
    return False


def _git_run(args: list[str], cwd: str, ctx: _Ctx) -> subprocess.CompletedProcess[bytes] | None:  # a git call without the repository-steering variables, 1 s at most and never past the judge's deadline; None when git cannot run or time is up
    import subprocess  # lazy
    left = ctx.deadline - time.monotonic()
    if left <= 0:
        return None
    env = {k: x for k, x in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    try:
        return subprocess.run(["git", "-C", cwd, *args], env=env, capture_output=True, timeout=min(1, left))
    except Exception:  # noqa: BLE001
        return None


def _git_rc(args: list[str], cwd: str, ctx: _Ctx) -> int | None:  # exit code of a git call; None when git cannot run
    r = _git_run(args, cwd, ctx)
    return None if r is None else r.returncode


def _tracked_ignore(rel: str, top: str, ctx: _Ctx) -> bool | None:  # True when the last matching ignore pattern of rel is no negation and sits in a tracked .gitignore of the work tree; False when git says no such match or another source; None when git cannot tell
    import re  # lazy
    r = _git_run(["check-ignore", "-v", "--", rel], top, ctx)
    if r is None or r.returncode not in (0, 1):
        return None
    if r.returncode == 1:
        return False
    out = r.stdout.decode("utf-8", "replace").split("\n")[0]  # source:line:pattern TAB path
    m = re.match(r"^([^:\t\"]+):(\d+):([^\t]*)\t", out)  # a quoted or odd source is a parse doubt
    if not m or m.group(3).startswith("!"):
        return False  # any parse doubt: not ignored
    src = m.group(1)
    if os.path.isabs(src) or src.startswith("~") or ".." in src.split("/") or os.path.basename(src) != ".gitignore":
        return False
    wt = top  # the work tree top: the first folder up from here holding a .git entry
    while not os.path.lexists(os.path.join(wt, ".git")):
        if os.path.dirname(wt) == wt:
            return False  # no work tree top found: not ignored
        wt = os.path.dirname(wt)
    arel = os.path.relpath(top, wt).replace(os.sep, "/")
    arel = "" if arel == "." else arel
    sdir = os.path.dirname(src)  # the folder of the source, "" at the top
    if sdir and arel != sdir and not arel.startswith(sdir + "/"):  # only a per-folder .gitignore of the target or one of its parents
        return False  # e.g. a core.excludesFile naming a tracked .gitignore elsewhere
    key = (top, src)  # the source is relative to the work tree top of this call
    if key not in ctx.tracked:
        r = _git_run(["ls-files", "--error-unmatch", "--", ":(top)" + src], top, ctx)
        ctx.tracked[key] = None if r is None else r.returncode == 0
    return ctx.tracked[key]


def _worktrees(ctx: _Ctx) -> list[str] | None:  # the real paths of the linked worktrees of the project (not its own root); None when git cannot tell
    if ctx.wts is None:  # once per judge call
        r = _git_run(["worktree", "list", "--porcelain"], ctx.projreal, ctx)
        if r is None or r.returncode != 0:
            return None
        out = [os.path.realpath(x[9:]) for x in r.stdout.decode("utf-8", "replace").splitlines() if x.startswith("worktree ")]
        ctx.wts = [x for x in out if x != ctx.projreal]
    return ctx.wts


def _write_through_why(top: str, projreal: str) -> str:  # why writing into this existing folder could reach a file elsewhere: a hard-linked file or a symlink into the project; "" when ok
    try:
        n, todo = 0, [top]
        while todo:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    n += 1
                    rel = os.path.relpath(e.path, top).replace(os.sep, "/")
                    if n > MAX_TREE:
                        return f"more than {MAX_TREE} entries"
                    if e.is_symlink():
                        real = os.path.realpath(e.path)
                        if real == projreal or real.startswith(projreal.rstrip("/") + "/"):
                            return f"symlink {rel}"
                    elif e.is_dir(follow_symlinks=False):
                        todo.append(e.path)
                    elif e.is_file(follow_symlinks=False) and e.stat(follow_symlinks=False).st_nlink != 1:
                        return f"hard link {rel}"
        return ""
    except OSError:
        return "unreadable folder"


def _raw(t: str, d: str) -> str:  # the literal target joined to its folder, a trailing slash cut
    return _clean(_winpath(t) if t.startswith("/") else d + "/" + t).rstrip("/") or "/"


def _housekeeping(v: Verdict, ctx: _Ctx, folders: bool, write: bool = False, wrote: Container[str] = (), raw: str | None = None, same: Container[str] = ()) -> tuple[bool, str]:  # (ok, why): housekeeping for every place the target names (#1262): all pass, or the first refusal
    for x in (v, *getattr(v, "also", ())):
        ok, why = _housekeeping_at(x, ctx, folders, write, wrote, raw, same)
        if not ok:
            v.rel, v.abs = x.rel, x.abs  # the block names the refused place
            break
    return ok, why


def _housekeeping_at(v: Verdict, ctx: _Ctx, folders: bool, write: bool, wrote: Container[str], raw: str | None, same: Container[str]) -> tuple[bool, str]:  # (ok, why): may the coordinator remove (folders: a folder too) or write this literal target as housekeeping in an active run? (False, "") when the rule does not apply
    try:
        if ctx.mode != "active" or v.rel in ("?", ".") or "?" in v.abs:
            return False, ""
        if any(x in (".git", ".superlite") or x in NAMES for x in v.rel.lower().split("/")):
            return False, ".git, .superlite and run files keep their own rules"
        for p0 in (_clean(v.abs), _clean(os.path.realpath(v.abs))) if "\0" not in v.abs else ():  # the target or a folder above it was written earlier in this call: it may be a link made there
            first = True  # the target itself: only redirects wrote it, so it passes (#1161)
            while p0 and p0 != "/":
                if p0 in wrote and not (first and p0 in same):
                    return False, "below a path this command wrote earlier"
                first = False
                if os.path.dirname(p0) == p0:
                    break
                p0 = os.path.dirname(p0)
        part = _wt_rel(v.rel, ctx.projreal)  # the path below the innermost work tree root
        part = (v.rel if part is None else part).lower()
        if part == ".claude" or part.startswith(".claude/"):
            return False, ".claude settings keep their own rules"
        plan = root = None
        try:
            if ctx.sd:
                with open(os.path.join(ctx.sd, "stable.json"), encoding="utf-8") as f:
                    plan = json.load(f)["plan"]
            from superlite.core import plan as core_plan  # lazy
            tasks = core_plan.Plan.load(plan).tasks if plan else None
            root = core_plan.stable_root(plan) if plan else None
        except Exception:  # noqa: BLE001
            tasks = None
        if not tasks or root is None:
            return False, "no run plan to read Owns from"
        from superlite.core.git import owns_match  # lazy
        if raw and os.path.islink(raw):  # the literal target is itself a link: v names what it leads to
            rtop = os.path.dirname(raw)
            if _tracked_ignore(os.path.basename(raw), rtop, ctx) and (write or _rel(os.path.realpath(raw), os.path.realpath(ctx.projreal)) is not None):  # an ignored link to a project path reaches it
                return False, "symlink"
        top = os.path.dirname(v.abs)
        while top and not os.path.isdir(top) and os.path.dirname(top) != top:  # the deepest existing folder
            top = os.path.dirname(top)
        rel = os.path.relpath(v.abs, top).replace(os.sep, "/")
        rc = _git_rc(["ls-files", "--error-unmatch", "--", rel], top, ctx)
        if rc == 0:
            return False, "tracked by git"
        if rc != 1:
            return False, "git could not tell"
        real = os.path.realpath(v.abs)
        isdir = os.path.isdir(real) and not os.path.islink(v.abs)
        prel = os.path.relpath(real, os.path.realpath(root)).replace(os.sep, "/")
        for t in tasks:
            if (_owns_within(prel, t.owns) if isdir else owns_match(prel, t.owns)):
                return False, f"owned by task {t.id}"
        ign = _tracked_ignore(rel, top, ctx)  # only a tracked .gitignore counts
        if ign is None:
            return False, "git could not tell"
        if ign:  # ignored: a link into the project is refused, other checks follow
            if os.path.islink(v.abs) and (write or _rel(real, os.path.realpath(ctx.projreal)) is not None):  # a link to a project file or folder reaches it
                return False, "symlink"
            if write and _hardlinked(v.abs):  # a write through another name reaches that file
                return False, "hard link"
            if write and isdir:  # a copy into an existing folder writes through links below it
                why = _write_through_why(v.abs, os.path.realpath(ctx.projreal))
                if why:
                    return False, why
            if isdir:
                wts = _worktrees(ctx)
                if wts is None:
                    return False, "git could not tell"
                for w in wts:
                    if w == real or w.startswith(real.rstrip("/") + "/"):
                        return False, f"holds the linked worktree {_rel(w, ctx.projreal) or w}"
                for sd in ctx.sds:
                    r = os.path.realpath(sd)
                    if r == real or r.startswith(real.rstrip("/") + "/"):
                        return False, "holds the run's state folder"
            return True, ""
        if write:
            return False, "not git-ignored"
        try:
            st = os.lstat(v.abs)
        except OSError:
            return False, "not git-ignored; no such file"
        if stat.S_ISLNK(st.st_mode):
            return False, "not git-ignored; symlink"
        if stat.S_ISDIR(st.st_mode):
            if not folders:
                return False, "not git-ignored; a folder"
            why = _tree_why(v.abs)
            return (False, "not git-ignored; " + why) if why else (True, "")
        if not stat.S_ISREG(st.st_mode):
            return False, "not git-ignored; not a regular file"
        if st.st_nlink != 1:
            return False, "not git-ignored; hard link"
        return True, ""  # untracked, unowned, not ignored: today's housekeeping rule
    except Exception:  # noqa: BLE001  any doubt blocks
        return False, "git could not tell"


def _alias_set(key: str, src: str | None, ctx: _Ctx, raw: str | None = None) -> None:  # remember that the path key is a link to src (None: unknown), by its own name, its real path and the kernel's place of raw (#1262)
    keys = (key.lower(), _real(key).lower())
    kernel = _land(raw).lower() if raw is not None else keys[0]
    for k in dict.fromkeys((*keys, kernel)):
        to, clash = src, k not in keys and k in ctx.aliases and ctx.aliases[k] != src
        if clash:  # the kernel's place already names another link: either source may be meant, and the earlier one is not replaced
            to = None
        if k not in ctx.aliases or ctx.aliases[k] != to:
            ctx.aliases[k] = to
            ctx.alias_n += 1
        if not clash:
            ctx.own.add(k)


def _alias_record(made: Sequence[tuple[str, str, bool]], folder: bool, c: _Cmd, st: _State, ctx: _Ctx, exact: bool = False) -> None:  # the links this command makes: (source, destination, symbolic); a destination that may be a folder gives both readings (#1242)
    for src, dst, symbolic in made:
        d0, s0 = _expand(dst, st, ctx), _expand(src, st, ctx)
        if d0 == "?" or "$" in d0 or "`" in d0 or "?" in d0.split("/"):  # an unknown destination: no claim
            continue
        if s0.rstrip("/") == d0.rstrip("/"):  # no link: an unknown word read as -s or -l left cp's destination as its only operand, so link_sources named it (the word is a path and cp copies)
            continue
        known = s0 != "?" and "$" not in s0 and "`" not in s0 and "?" not in s0.split("/")
        for base in c.inn:
            if base is None and not d0.startswith("/"):
                continue
            dr = d0 if d0.startswith("/") else (base or "") + "/" + d0  # as written: its `..` kept, for the kernel's place (#1262)
            dl = _clean(dr)
            if not known:  # an unknown source: anything below the destination is unknown
                _alias_set(dl, None, ctx, dr)
                continue
            only = folder or d0.endswith("/") or (os.path.isdir(dr) and os.path.isdir(dl))  # a folder for sure, for the kernel and lexically: the link is destination/<name>
            nm = s0.rstrip("/").rsplit("/", 1)[-1]
            locs = [(dl, dr)] if exact else [(dl + "/" + nm, dr + "/" + nm)] + ([] if only else [(dl, dr)])
            for loc, raw in locs:
                if s0.startswith("/"):  # a source keeps its `..`: it is judged where the kernel lands
                    sp = s0
                elif symbolic:  # a relative symbolic source is read from the link's folder
                    sp = raw.rsplit("/", 1)[0] + "/" + s0
                elif base is not None:  # a hard link's, from the shell's
                    sp = base + "/" + s0
                else:
                    sp = None
                _alias_set(loc, sp, ctx, raw)


def _code_links(c: _Cmd, st: _State, ctx: _Ctx) -> Verdict | None:  # verdict for the links the code of this call made: ln's gates for each (source, destination)
    links, ctx.code_links = ctx.code_links, []
    ctx.own = set()
    _alias_record([(s, d, y) for s, d, y in links if s != "?" and d != "?"] + [("?", d, y) for s, d, y in links if s == "?" and d != "?"], False, c, st, ctx, True)
    v = _code_links_judge(links, c, st, ctx)
    if v is not None:
        ctx.own = set()
    return v


def _code_links_judge(links: list[tuple[str, str, bool]], c: _Cmd, st: _State, ctx: _Ctx) -> Verdict | None:  # the gates of ln for each link a call's code made
    for src, dst, symbolic in links:
        if src == "?" or dst == "?":  # a link the guard cannot read
            if not ctx.toolwhy:
                ctx.toolwhy = "a link the guard cannot read"
            return _check("?", c.inn, st, ctx)  # the unknown word, with the call's reason (ctx.toolwhy), never the known end
        v = _link_hit(src, [dst], c.inn, st, ctx)
        if v is not None:
            return v
        if ctx.enforce:
            outs = _outside_dests([dst], c.inn, st, ctx)
            v = _link_escape(src, symbolic, outs, c.inn, st, ctx) if outs else None
            if v is not None:
                return v
    return None


def _tool_targets(ctx: _Ctx, w: list[str], text: str | None = None, file: str | None = None, orig: str | None = None) -> list[str]:  # guard_tools.targets, keeping why a script's subprocess call is unknown for the block's word (#705); orig: the code before _argv_sub, whose line the block names (#1811)
    ts = guard_tools.targets(w, text=text, file=file)
    ctx.made_link = ctx.made_link or guard_tools.makes_link()
    ctx.code_links.extend(guard_tools.links())
    ctx.code_copies.extend(guard_tools.copies())
    if "?" in ts and not ctx.toolwhy:
        ctx.toolwhy = guard_tools.unresolved()
        site = guard_tools.call_site()
        if site:
            n, line = site
            rows = orig.split("\n") if orig is not None else []  # _argv_sub keeps every newline: the call stands on the same line number of the code as written
            line = rows[n - 1].strip() if 1 <= n <= len(rows) else line
            where = f"line {n}" if file is None else f"{_rel(_real(file), ctx.projreal) or file}:{n}"
            ctx.toolsite = f"{where}: {_flat(line if len(line) <= 80 else line[:77] + '...', 80)}"
    return ts


def _prog_pairs(w: list[str], flag: str, progs: list[str], ctx: _Ctx) -> list[tuple[str, str]]:  # (target, "?") of each heredoc or here-string read as the interpreter's program
    out = []
    for doc in progs:
        k = w.index("-", 1) if "-" in w[1:] else len(w)
        w2 = _argv_sub(w[:k] + [flag, doc] + w[k + 1:])
        out.extend((t, "?") for t in _tool_targets(ctx, w2, text=ctx.text, orig=doc))
    return out


def _targets(words: list[str], dyn: list[bool], base: str, xargs: bool, c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # judge the paths guard_files and guard_tools name
    base = "ln" if base == "link" else base  # `link A B` is `ln A B`
    w = [base] + list(words[1:]) + (["?"] if xargs else [])  # xargs adds operands read from stdin
    tg: list[str] = []  # the targets guard_files names
    pairs, made, several = [], [], False  # (target, file name for a folder target); the links this command makes
    wd = [False] + list(dyn[1:]) + ([True] if xargs else [])  # the words holding an expansion the guard could not read (#727)
    if base in guard_files.COMMANDS:
        tg = guard_files.targets(w, wd)
        for src in guard_files.link_sources(w, wd):  # a link to a protected file is a way to write it
            v = _link_hit(src, tg, c.inn, st, ctx)
            if v is not None:
                return v
        srcs = guard_files.link_sources(w, wd)
        symbolic = any(x == "--symbolic-link" or x == "--symbolic" or (x.startswith("-") and not x.startswith("--") and "s" in x) for x in w[1:])
        several = len(srcs) > 1 or any(x in ("-t", "--target-directory") or x.startswith("--target-directory=") or (x.startswith("-") and not x.startswith("--") and "t" in x) for x in w[1:])
        made = [(s, d, symbolic) for s in srcs for d in tg if d != "?"]
        links = srcs if ctx.enforce else []
        if links:  # sources a link makes: a link outside the project to one inside it
            outs = _outside_dests(tg, c.inn, st, ctx)
            for src in links:
                v = _link_escape(src, symbolic, outs, c.inn, st, ctx) if outs else None
                if v is not None:
                    return v
        for t in tg:
            if base == "patch" and t == "?":  # the files named inside the patch: below the folder patch runs in
                t = _patch_dir(w).rstrip("/") + "/?"
            pairs.append((t, None if base in REMOVE else _source_name(w, t)))
    flag = "-c"  # the flag that gives an interpreter inline code
    m = INTERP.match(base)
    if m:
        flag = {"node": "-e", "nodejs": "-e", "bun": "-e", "perl": "-e", "ruby": "-e", "php": "-r"}.get(base, "-c")
    js = _js_args(w) if m and _lang_of(base) == "js" else None  # node, nodejs, bun: preloads, script and inline code from one scan
    has_code = m is not None and (js.code if js else flag in w[1:] or (flag == "-c" and "-m" in w[1:]))
    if m and base in ("node", "nodejs") and not (len(w) == 2 and w[1] in NODE_INFO):  # NODE_OPTIONS preloads run before the command line's
        v = _node_options(base, c, st, ctx, depth)
        if v is not None:
            return v
    if js and js.preloads:  # a preload runs before the script: judged like it
        v = _preloads(js.preloads, c, st, ctx, depth)
        if v is not None:
            return v
    if m and _lang_of(base) in ("rb", "pl"):  # `ruby -r X`, `perl -MX`: the module runs before the program
        v = _lib_preloads(_lang_of(base), w, c, st, ctx, depth)
        if v is not None:
            return v
    if m and not has_code and base in ("node", "nodejs"):  # `node --check FILE` reads the file (#1504); only node's own options before the file count, a later `-c` is the script's argument
        opts = []
        for x in w[1:]:
            if x == "--" or not x.startswith("-"):  # `--` or the file operand ends node's options
                break
            opts.append(x)
        node_options = "NODE_OPTIONS" in os.environ or "NODE_OPTIONS" in st.vars or "NODE_OPTIONS" in ctx.text or any("NODE_OPTIONS" in x for x in c.seg.words)  # it can preload code: hook environment, assignment, prefix or env word
        if opts and NODE_CHECK.issuperset(opts) and not node_options:  # an allow list: any other option may run code or write
            has_code = True  # its file operand is a read: no script run to judge
    if m and not has_code:  # an interpreter's script file: written by heredoc in this call, or by this session
        i = _operand(base, w)
        lang = _lang_of(base)
        if i is not None:
            v = _run_script(w[i], lang, w[i + 1:], c, st, ctx, depth, (_node_main if base in ("node", "nodejs") else _node_find) if lang == "js" else None)
            if v is not None:
                return v
        elif not c.docs and not c.piped and (len(w) == 1 or w[1] == "-"):  # `python3 < x.py`, `python3 - < x.py`
            for r in c.seg.redirects:
                if r.op == "<" and r.target and not r.target.startswith(("<(", ">(", "&")):
                    v = _run_script(r.target, lang, w[2:], c, st, ctx, depth)
                    if v is not None:
                        return v
    ctx.made_link = False
    ctx.code_links = []
    ctx.code_copies = []
    if base in guard_tools.COMMANDS or base.lower() in guard_tools.COMMANDS or m:
        progs = c.docs if (m and not has_code) else []  # a heredoc or here-string is the program
        if base == "git":  # git: from each directory, with the command's variables and the project as top
            env = dict(st.vars)
            for x in c.seg.words:  # NAME=value words before git
                if _base(x) == "git":
                    break
                if ASSIGN.match(x):
                    k, val = x.split("=", 1)
                    env[k.rstrip("+")] = None if ("$" in val or "`" in val) else val
            ts = []
            st.shared["git"] = True  # a later `git show` text is not read: this git may have changed the repository (#884)
            for d in (c.inn or (None,)):
                tl = list(guard_tools.targets(w, cwd=d, env=env, top=ctx.projn, text=ctx.text))
                ctx.made_link = ctx.made_link or guard_tools.makes_link()
                ctx.code_links.extend(guard_tools.links())
                ctx.code_copies.extend(guard_tools.copies())
                for t in tl:
                    if t == "?" and not ctx.gitwhy:  # why the guard cannot name the target
                        ctx.gitwhy = guard_tools.why(w, cwd=d, env=env, top=ctx.projn, text=ctx.text)
                    if t not in ts:
                        ts.append(t)
            if ts and any(x.startswith("--directory") or x == "--unsafe-paths" for x in w):  # apply --directory=DIR
                ts.append("?")  # the patch lands below a folder git does not name as its cwd
            pairs.extend((t, "?") for t in ts)
        elif progs:
            pairs.extend(_prog_pairs(w, flag, progs, ctx))
        elif m and not has_code and c.piped and (len(w) == 1 or "-" in w[1:]):  # a program piped in
            pairs.append(("?", None))
        else:
            pairs.extend((t, "?") for t in _tool_targets(ctx, _argv_sub(w) if m and flag == "-c" else w, text=ctx.text, orig=_argv_code(w) if m and flag == "-c" else None))
    if ctx.made_link or base in ("ln", "link") or (base == "rsync" and any(x == "--link-dest" or x.startswith("--link-dest=") for x in w[1:])) or (base in ("cp", "install") and any(x.startswith("--") and x[2:3] in ("l", "s") or re.fullmatch(r"-[a-zA-Z]*[ls][a-zA-Z]*", x) for x in w[1:] if x.startswith("-"))) or (base in ("cp", "rsync") and _link_copy(w, wd, c, st, base)):  # a second name for a file: every recorded text is stale from here (#780)
        st.shared["linked"] = True
        st.shared["scripts"].clear()
    ctx.made_link = False
    v = _code_links(c, st, ctx)  # a link the code made passes the gates of ln
    if v is not None:
        return v
    v = _code_copy_alias(c, st, ctx)  # a link the code moved or copied is a link at its new name (#1278)
    if v is not None:
        return v
    _alias_record(made, several, c, st, ctx)
    if base in ("cp", "mv", "rsync") and ctx.aliases:  # a link-keeping copy or a move of a link this call made: the copy is a link too (#1242, #1278)
        _copy_alias(w, wd, tg, c, st, ctx, base)
    if base in guard_tools._TARS and ctx.aliases:  # a tar extraction beside a link this call made: it may unpack a copy of that link, so anything below its folder has an unknown source (#1242)
        _alias_record([("?", t, False) for t, _x in pairs if t != "?"], True, c, st, ctx)
    old = set(st.shared["wrote"]) | set(st.shared["scripts"]) if base in ("cp", "mv") else ()  # what this call wrote before: mv's own check adds its source
    heredocs = dict(st.shared["scripts"]) if base in ("cp", "mv") else {}  # the heredoc texts before mv's own check drops its source's
    v = _judge_pairs(pairs, base, m is not None, " ".join(w[1:]) + "".join(c.docs), c, st, ctx)
    ctx.own = set()
    if v is None and base in ("cp", "mv", "install", "rsync"):
        _copy_reach(w, wd, c, st, base)
    if v is None and base in ("cp", "mv"):
        _copy_text(w, wd, c, st, old, heredocs)
    return v


_LONG_BOOL = frozenset({"--force", "--recursive", "--archive", "--verbose", "--preserve", "--update", "--interactive", "--no-clobber", "--backup", "--dry-run", "--links", "--remove-source-files", "--progress", "--parents", "--no-target-directory", "--link", "--symbolic-link", "--attributes-only", "--one-file-system", "--debug", "--reflink", "--strip", "--compare"})  # long options that take no value


def _copy_words(w: list[str], wd: list[bool], base: str) -> tuple[list[int], list[tuple[str, bool, int]], set[int]]:  # split a cp/mv/install/rsync call with guard_files._parse: (option word indexes, [(operand, dyn, word index)], operand indexes an unknown long option after an operand may own as its value) (#975)
    slots: list[int] = []
    guard_files._parse(w, base, slots=slots)
    sl = set(slots)
    optx: list[int] = []
    ops: list[tuple[str, bool, int]] = []
    maybe: set[int] = set()
    prev_opt, end = False, False  # the word before is an option word that may own the next one; `--` was read
    for i in range(1, len(w)):
        x = w[i]
        if i in sl and len(x) > 1 and x.startswith("-"):  # an option word
            optx.append(i)
            prev_opt = True
            if ops and x.startswith("--") and "=" not in x and x not in _LONG_BOOL and i + 1 in sl:  # unknown to the spec, after the operands: the next word may be its value
                maybe.add(i + 1)
        elif i in sl:  # an operand
            ops.append((x, wd[i], i))
            prev_opt = False
        elif prev_opt and not end:  # the value of the option before it
            prev_opt = False
        else:  # `--` or an operand after it
            end = True
            if x != "--":
                ops.append((x, wd[i], i))
    return optx, ops, maybe


def _glob_name(f: str, k: str) -> str | None:  # the glob path f against the alias key k: the name f's last part matches in k (k itself or a folder above it), "" when f lies below k, None when f matches no part of k (#1286)
    fp, kp = f.rstrip("/").split("/"), k.split("/")
    if not all(fnmatchcase(kp[i], fp[i]) for i in range(min(len(fp), len(kp)))):
        return None
    return kp[len(fp) - 1] if len(kp) >= len(fp) else ""


def _alias_touches(s0: str, c: _Cmd, ctx: _Ctx, skip: Container[str] = frozenset(), names: list[str] | None = None) -> bool:  # is the path s0 a link this call made (its key not in skip), a folder holding one, or a path below one? A glob s0 matches the keys as a glob; names (a list) takes the base names of the keys or folders it matched (#1286)
    glob_src = _is_glob(s0)
    hit = False
    for base_dir in c.inn:
        if base_dir is None and not s0.startswith("/"):
            continue
        for f in {x.lower() for sa in _places(s0, base_dir) for x in (sa, _real(sa))}:
            if any(k == f or k.startswith(f.rstrip("/") + "/") or f.startswith(k.rstrip("/") + "/") for k in ctx.aliases if k not in skip):
                hit = True
            if glob_src:
                found = [_glob_name(f, k) for k in ctx.aliases if k not in skip]
                hit = hit or any(x is not None for x in found)
                if names is not None:
                    names.extend(x for x in found if x and not _is_glob(x))
            if hit and (names is None or not glob_src):
                return True
    return hit


def _code_copy_alias(c: _Cmd, st: _State, ctx: _Ctx) -> Verdict | None:  # Python code that moves, or copies with links kept, a link this call made (or a source it cannot read): each destination (both readings) is a link with an unknown source, in call order; a verdict only when the copies cannot be read (#1278)
    copies, ctx.code_copies = ctx.code_copies, []
    mine = frozenset(ctx.own)  # the links this same code made: guard_tools already carried their source to each new name (#1263)
    for src, dst, into in copies:
        if not ctx.aliases:
            break
        if src == dst == "?":  # more copies than are read, or neither end read
            if not ctx.toolwhy:
                ctx.toolwhy = "a copy or move the guard cannot read"
            return _check("?", c.inn, st, ctx)
        if dst == "?":  # an unknown destination is a target the call is judged for
            continue
        matched = []  # the names a glob source matched (#1286)
        glob_src = src != "?" and _is_glob(src)
        touched = _alias_touches(src, c, ctx, mine, matched) if glob_src else "?" in src or _alias_touches(src, c, ctx, mine)
        if not (touched or "?" in src):
            continue
        names = list(dict.fromkeys(matched)) if glob_src else [src.rstrip("/").rsplit("/", 1)[-1]]  # a glob's base name is no file name
        made = []
        if into:  # the link lands in the folder dst
            made.extend(("?", dst.rstrip("/") + "/" + n, False) for n in names if n not in ("", ".", "..") and "?" not in n)
        if not made or not dst.endswith("/"):  # or is dst itself
            made.append(("?", dst, False))
        _alias_record(made, False, c, st, ctx)
    return None


def _copy_alias(w: list[str], wd: list[bool], tg: list[str], c: _Cmd, st: _State, ctx: _Ctx, base: str) -> None:  # a mv, or a cp/rsync that keeps links, of a source that is, holds or lies below a link this call made: each destination (both readings) is a link with an unknown source (#1242)
    optx, ops, _maybe = _copy_words(w, wd, base)
    opts = [w[i] for i in optx]
    if base == "mv":  # a move always keeps links
        keeps = True
    elif base == "cp":
        keeps = any(o in ("--recursive", "--archive", "--no-dereference") or (not o.startswith("--") and re.search(r"[rRaPd]", o)) for o in opts)
    else:
        keeps = any(o in ("--archive", "--links") or (not o.startswith("--") and re.search(r"[al]", o)) for o in opts)
    if not keeps:
        return
    tdir = any(o.startswith("--t") or (not o.startswith("--") and "t" in o) for o in opts) if base in ("cp", "mv") else False
    srcs = [x for x, _dy, _i in (ops if tdir else ops[:-1])]
    if base == "mv":  # mv's targets name its sources too: only the destination receives a link
        tg = [t for t in tg if t not in srcs]
    hit, loose = False, False  # a glob source that matched no key names no file: the destination itself is the link (#1286)
    names = []
    for s in srcs:
        s0 = _expand(s, st, ctx)
        if s0 != "?" and "$" not in s0 and "`" not in s0 and _is_glob(s0):  # a glob source: the names it matched are the files moved
            matched = []
            hit = _alias_touches(s0, c, ctx, names=matched) or hit
            names.extend(matched)
            loose = loose or not matched
            continue
        names.append(s.rstrip("/").rsplit("/", 1)[-1])
        if s0 == "?" or "$" in s0 or "`" in s0:
            continue
        hit = hit or _alias_touches(s0, c, ctx)
    if not hit:
        return
    made = []
    for d in tg:
        if d == "?":
            continue
        made.extend(("?", d.rstrip("/") + "/" + n, False) for n in dict.fromkeys(names) if n and "?" not in n)  # the link lands in the folder d
        if loose or not d.endswith("/"):  # or is d itself
            made.append(("?", d, False))
    _alias_record(made, False, c, st, ctx)


def _link_copy(w: list[str], wd: list[bool], c: _Cmd, st: _State, base: str) -> bool:  # may this cp/rsync copy a symlink? A copy that keeps links (cp -r -R -a -P -d, rsync -a -l) of a source that is a symlink, a folder holding one, a path this call wrote earlier or one the guard cannot read: a second name for a file (#883)
    optx, ops, maybe = _copy_words(w, wd, base)
    opts = [w[i] for i in optx]
    if base == "cp":
        keeps = any(o in ("--recursive", "--archive", "--no-dereference") or (not o.startswith("--") and re.search(r"[rRaPd]", o)) for o in opts)
    else:
        keeps = any(o in ("--archive", "--links") or (not o.startswith("--") and re.search(r"[al]", o)) for o in opts)
    if not keeps:
        return False
    tdir = any(o.startswith("--t") or (not o.startswith("--") and "t" in o) for o in opts) if base == "cp" else False  # -t DIR: every operand is a source
    ops = [(x, dy) for x, dy, _i in ops]
    srcs = ops if tdir else ops[:-1]
    srcs = srcs + [(w[i], wd[i]) for i in maybe if not tdir]  # a word an unknown option may own is a source too
    wrote = {k.lower() for k in (*st.shared["wrote"], *st.shared["scripts"])}
    for s, dy in srcs:
        if dy or re.search(r"[$`*?\[{~]", s) or "\0" in s:  # a source the guard cannot read
            return True
        for d in c.inn:
            if d is None:
                return True
            for sa in _places(s, d):
                keys = {sa.lower(), _clean(os.path.realpath(sa)).lower()}
                if any(k in wrote or any(x.startswith(k.rstrip("/") + "/") for x in wrote) for k in keys) or _copied(sa, st):  # a source this call wrote earlier
                    return True
                if os.path.islink(sa):
                    return True
                if os.path.isdir(sa):  # a symlink anywhere below, or too many entries to look through
                    try:
                        n, todo = 0, [sa]
                        while todo:
                            with os.scandir(todo.pop()) as it:
                                for e in it:
                                    n += 1
                                    if n > MAX_TREE or e.is_symlink():
                                        return True
                                    if e.is_dir(follow_symlinks=False):
                                        todo.append(e.path)
                    except OSError:  # any doubt counts
                        return True
    return False


def _copy_text(w: list[str], wd: list[bool], c: _Cmd, st: _State, old: Iterable[str], heredocs: Mapping[str, str] | None = None) -> None:  # a cp/mv of one readable file: the copy's text is the source's text, so a later run of it is judged by that; other copies are files this call wrote (#780)
    optx, ops, maybe = _copy_words(w, wd, "cp")
    opts = [w[i] for i in optx]
    ops = [(x, dy) for x, dy, _i in ops]
    if maybe or len(ops) < 2 or any(o != "--" and (not re.fullmatch(r"-[a-zA-Z]*", o) or "t" in _cluster_flags(o, "cp")[0] or "T" in _cluster_flags(o, "cp")[0]) for o in opts):  # a target-directory option or a long option: not read
        return
    safe = all(o == "--" or re.fullmatch(r"-[fpva]+", o) for o in opts)  # -n -u -i may skip the copy, -l -s link it: the destination gets no text
    if any(dy or re.search(r"[$`*?\[{~]", x) for x, dy in ops):
        return
    dest, srcs = ops[-1][0], [x for x, _d in ops[:-1]]
    for d in c.inn:
        if d is None:
            continue
        absp = lambda x: _clean(_winpath(x) if x.startswith("/") else d + "/" + x)
        da = absp(dest)
        kd = _kplace(_winpath(dest) if dest.startswith("/") else d + "/" + dest)
        into = len(srcs) > 1 or dest.endswith("/") or os.path.isdir(da) or da in st.made or any(k.startswith(da + "/") for k in (*st.shared["scripts"], *st.shared["wrote"]))  # a folder made earlier in this call, or one with files below
        for s in srcs:
            full = _clean(kd + "/" + s.rstrip("/").rsplit("/", 1)[-1]) if into else kd
            text = _source_text(_kplace(_winpath(s) if s.startswith("/") else d + "/" + s), st, old, heredocs) if safe and len(srcs) == 1 else None  # cp reads where the kernel lands (#1277)
            _record_text(full, text, st)


def _source_text(sa: str, st: _State, old: Iterable[str], heredocs: Mapping[str, str] | None) -> str | None:  # the text a copy of source path sa gives: a heredoc of this call, else a plain single-link file nothing wrote before; None when unsure (#780)
    if heredocs and sa in heredocs:  # a source a heredoc wrote earlier in this call gives that text
        return heredocs[sa]
    if os.path.islink(sa) or "\0" in sa or _written_below((sa, _clean(os.path.realpath(sa))), st, old):
        return None
    try:
        ls = os.lstat(sa)
        if stat.S_ISREG(ls.st_mode) and ls.st_nlink == 1 and ls.st_size <= 1000000:  # a hard link may have been written through its other name
            with open(sa, encoding="utf-8") as f:
                return f.read()
    except (OSError, UnicodeError):
        return None
    return None


def _record_text(full: str, text: str | None, st: _State, other: bool = True) -> None:  # mark full written and record text as its script text when the copy is sure (#780)
    keys = (full, _clean(os.path.realpath(full))) if "\0" not in full else (full,)
    if st.shared.get("linked") or _twin(full, st):  # a link made in this call, or a path two mktemp folders share: no text is recorded (#780, #1217)
        text = None
    if text is not None and "\0" not in full:  # the copy may fail on a read-only or linked destination: only a sure copy gives text (#780)
        try:
            if os.path.lexists(full):
                sure = os.path.isfile(full) and not os.path.islink(full) and os.stat(full).st_nlink == 1 and os.access(full, os.W_OK)
            else:
                anc = os.path.dirname(full) or "/"
                while anc != "/" and not os.path.isdir(anc):  # a folder made earlier in this call: its nearest existing parent decides
                    anc = os.path.dirname(anc) or "/"
                sure = os.access(anc, os.W_OK)
        except OSError:
            sure = False
        if not sure:
            text = None
    st.shared["wrote"].update(keys)
    if other:  # a copy's text: another writer, not a redirect (#1161)
        st.shared.setdefault("other", set()).update(keys)
    low = {k.lower() for k in keys}
    for k in [k for k in st.shared["scripts"] if k.lower() in low]:
        st.shared["scripts"].pop(k, None)
    if text is not None:
        st.shared["scripts"][full] = text


def _copied(full: str, st: _State) -> bool:  # may a copy of this call have written the path? (case-folded: below a folder, or a name a pattern matches directly in one)
    fl = full.lower()
    for pre, pat, below in st.shared["copied"]:
        if (below and fl.startswith(pre.rstrip("/") + "/")) or (not below and fl.rsplit("/", 1)[0] == pre and fnmatchcase(fl.rsplit("/", 1)[-1], pat)):
            return True
    return False


def _cluster_flags(x: str, base: str) -> tuple[str, str | None]:  # (the flag letters of a short cluster before its first value-taking letter, that letter's value text or None): -Sbat is -S with the value bat
    vals = guard_files._SPEC.get(base, ("", "", None))[0]
    for i, ch in enumerate(x[1:]):
        if ch in vals:
            return x[1:i + 2], x[i + 2:]
    return x[1:], None


def _copy_reach(w: list[str], wd: list[bool], c: _Cmd, st: _State, base: str) -> None:  # note every path a cp/mv/install/rsync may give a file in this call: a glob, an unknown name or a folder tree counts as written, so running one is an unknown target (#883)
    optx, allops, maybe = _copy_words(w, wd, base)
    opts = [w[i] for i in optx]
    tdir, skip = None, set()  # the -t / --target-directory folder: every other operand is a source
    for i in optx if base != "rsync" else ():
        x = w[i]
        if x.startswith("--") and len(x) > 2 and x.split("=", 1)[0] == "--target-directory"[:len(x.split("=", 1)[0])]:
            if "=" in x:
                tdir = (x.split("=", 1)[1], wd[i])
            elif i + 1 < len(w):
                tdir = (w[i + 1], wd[i + 1])
                skip.add(i + 1)
        elif re.fullmatch(r"-[a-zA-Z]*t.*", x) and not x.startswith("--") and _cluster_flags(x, base)[0].endswith("t"):  # a t after a value-taking letter (-Sbat) is that value's text
            rest = _cluster_flags(x, base)[1]
            if rest:  # -tDIR
                tdir = (rest, wd[i])
            elif i + 1 < len(w):
                tdir = (w[i + 1], wd[i + 1])
                skip.add(i + 1)
    ops = [(x, dy) for x, dy, i in allops if i not in skip]
    variants = [ops] + [[(x, dy) for x, dy, i in allops if i not in skip and i != m] for m in sorted(maybe)]  # a word an unknown option may own is an operand or not: judge both
    for ops in variants:
        _copy_reach_ops(w, wd, c, st, base, opts, ops, tdir)
    for k in [k for k in st.shared["scripts"] if _copied(k, st)]:  # a text recorded earlier may be overwritten by this copy
        st.shared["scripts"].pop(k, None)


def _copy_reach_ops(w: list[str], wd: list[bool], c: _Cmd, st: _State, base: str, opts: list[str], ops: list[tuple[str, bool]], tdir: tuple[str, bool] | None) -> None:  # the destination and source reading of _copy_reach for one operand list
    import glob  # lazy: only a cp/mv/install/rsync reading needs glob.escape; a top-level import costs every hook call
    if tdir is not None:  # the folder is the destination and a trailing slash reading: every source lands inside it
        ops = ops + [(tdir[0].rstrip("/") + "/" if tdir[0].strip("/") else tdir[0], tdir[1])]
        if len(ops) < 2:  # `cp -t DIR` alone: nothing copied
            return
    if len(ops) < 2:
        return
    dest, srcs = ops[-1], ops[:-1]
    if dest[1] or re.search(r"[$`*?\[{~]", dest[0]):  # an unknown destination is judged as a target, not here
        return
    rec = base == "rsync" or any(o in ("--recursive", "--archive") or (not o.startswith("--") and re.search(r"[rRa]", _cluster_flags(o, base)[0])) for o in opts)
    for d in c.inn:
        if d is None:
            continue
        absp = lambda x: _clean(_winpath(x) if x.startswith("/") else d + "/" + x)
        da = absp(dest[0])
        slash = dest[0].endswith("/") or len(srcs) > 1
        roots = {da, _clean(os.path.realpath(da))} if "\0" not in da else {da}
        add = lambda pre, pat, below: [st.shared["copied"].append((r.lower(), pat.lower(), below)) for r in {_clean(x) for x in pre}]
        if base == "rsync":  # a file or a tree lands anywhere below the destination, or is the destination
            add(roots, "", True)
            add([r.rsplit("/", 1)[0] for r in roots], glob.escape(da.rsplit("/", 1)[-1]), False)
        for s, dy in srcs:
            sname = s.rstrip("/").rsplit("/", 1)[-1]
            unk = dy or bool(re.search(r"[$`*?\[{~]", sname)) or bool(re.search(r"[$`*?\[{~]", s))
            pat = "*" if dy or re.search(r"[$`{~]", sname) else sname
            tree = rec or (not unk and os.path.isdir(absp(s)))
            if base == "rsync":
                continue
            if unk or base == "install" or tdir is not None:  # names the call cannot read (a -t copy is not read at all): any such name directly in the destination, or the destination itself
                add(roots, pat, False)
                if not slash:
                    add([r.rsplit("/", 1)[0] for r in roots], glob.escape(da.rsplit("/", 1)[-1]), False)
            if tree:  # a folder lands as dest/name below an existing folder, or as the destination itself
                if unk:
                    add(roots, "", True)
                else:
                    add([r + "/" + sname for r in roots], "", True)
                    if not dest[0].endswith("/"):
                        add(roots, "", True)


SHELL_CHARS = re.compile(r"[$`*?\[{~\\]")  # a word that is no plain literal


def _memo(ctx: _Ctx, key: str, pat: re.Pattern[str], text: str) -> bool:  # does pat match text? asked per segment, searched once per call (#1234)
    if key not in ctx.memo:
        ctx.memo[key] = pat.search(text) is not None
    return ctx.memo[key]


def _redirect_text(seg: Segment, r: Redirect, tgt: str, c: _Cmd, st: _State, ctx: _Ctx, before: Iterable[str], scr0: Mapping[str, str]) -> None:  # record the text of `cat F... > D` and `git show REV:F > D` as D's script text when every part is sure; else D stays written without text (#884)
    w = seg.words
    if not w or any(seg.dyn) or any(not x for x in w) or "PATH" in c.cmdenv or _memo(ctx, "shadowed", SHADOWED, ctx.text) or st.shared.get("linked") or SHELL_CHARS.search(tgt):
        return
    name = w[0]
    if name not in ("cat", "git") or _memo(ctx, "fn " + name, re.compile(r"(?:\b" + name + r"\s*\(\s*\)|\bfunction\s+" + name + r"\b)"), ctx.text):  # a function of that name
        return
    if name == "cat":
        ops = w[2:] if w[1:2] == ["--"] else w[1:]
        if not ops or any(x.startswith("-") or SHELL_CHARS.search(x) for x in ops):  # an option, `-`, a glob or an expansion
            return
    else:
        if len(w) != 3 or w[1] != "show" or ":" not in w[2] or w[2].startswith("-") or SHELL_CHARS.search(w[2]) or "GIT_" in ctx.text or st.shared.get("git") or st.shared.get("disturbed"):
            return
        ops = None
    if len(c.inn) != 1 and name == "git":  # the one known folder
        return
    t = _expand(tgt, st, ctx)
    for d in c.inn:
        if d is None or "$" in t or "`" in t:
            continue
        absp = lambda x: _clean(_winpath(x) if x.startswith("/") else d + "/" + x)
        kabs = lambda x: _kplace(_winpath(x) if x.startswith("/") else d + "/" + x)  # where the kernel reads and writes it (#1277)
        key = absp(t)
        kkey = kabs(t)
        text = None
        if name == "cat":
            assert ops is not None  # the cat branch above set it
            old = set(before) | set(scr0)
            kl = {key.lower(), _clean(os.path.realpath(key)).lower(), kkey.lower()} if "\0" not in key else {key.lower()}
            parts = []
            for x in ops:
                sa = kabs(x)
                if sa.lower() in kl or ("\0" not in sa and _clean(os.path.realpath(sa)).lower() in kl):  # the destination is a source
                    parts = None
                    break
                part = _source_text(sa, st, old, scr0)
                if part is None:
                    parts = None
                    break
                parts.append(part)
            if parts is not None:
                text = "".join(parts)
        else:
            res = _git_run(["cat-file", "blob", w[2]], d, ctx)
            if res is not None and res.returncode == 0 and len(res.stdout) <= 1000000:
                try:
                    text = res.stdout.decode("utf-8")
                except UnicodeError:
                    text = None
        if text is not None and r.op == ">>":  # an append: only onto text recorded for the destination
            text = scr0[kkey] + text if kkey in scr0 else None
        if text is not None:
            _record_text(kkey, text, st, other=False)


def _judge_pairs(pairs: Sequence[tuple[str, str | None]], base: str, m: bool, code: str, c: _Cmd, st: _State, ctx: _Ctx) -> Verdict | None:  # judge the (target, file name) pairs a command or an interpreter's script names, housekeeping included
    inn = c.inn
    if m and "chdir" in code:  # the code moves: unknown
        inn = (None,)
    fl = _flags(c.seg, ctx)
    for w, f in list(fl.items()):  # a glob or brace word holding a variable: the targets carry its expanded text, so it keeps its flag (#1230)
        if "$" in w and f in ("b", "u", "g"):
            fl.setdefault(_expand(w, st, ctx), "b" if f == "u" else f)
    for i, (t, name) in enumerate(pairs):
        flag = _flag_of(t, fl)
        before = set(st.shared["wrote"])
        if m and len(inn) == 1 and inn[0] is not None:  # inline code: the targets come in no source order, so any other one may be an earlier link
            for j, (u, _n) in enumerate(pairs):
                if j != i and "\0" not in u and "$" not in u and u not in ("?", ""):
                    w = _clean(_winpath(u) if u.startswith("/") else inn[0] + "/" + u)
                    before.update((w, _clean(os.path.realpath(w))))
        v = _check(t, inn, st, ctx, name, flag)
        one = len(inn) == 1 and inn[0] is not None and "$" not in t and "`" not in t  # one known folder, literal target
        if v is not None and one and base != "git" and v.kind == "code" and not flag:
            ok, why = _housekeeping(v, ctx, base != "unlink", wrote=before, raw=_raw(t, inn[0])) if base in ("rm", "rmdir", "unlink") else _housekeeping(v, ctx, False, write=True, wrote=before, raw=_raw(t, inn[0]))
            if ok:  # git-ignored or untracked and no task owns it: housekeeping
                continue
            v.why = why
        if v is not None:
            return v
    return None


def _run_words(words: list[str], dyn: list[bool], c: _Cmd, st: _State, ctx: _Ctx, depth: int, bare: Sequence[bool] | None = None) -> Verdict | None:  # judge one command's words (after keywords and assignments)
    bare = list(bare) if bare is not None else [True] * len(words)
    words, dyn, inn, xargs, _sh, bare = _unwrap(list(words), list(dyn), c, st, ctx, bare)
    if not words:
        return None
    ctx.cmd = _base(words[0])
    ctx.gitwhy = ""
    ctx.toolwhy = ""
    ctx.toolsite = ""
    c.inn = c.ok = c.fail = inn  # the wrapper may have changed the directory
    words = [_expand(w, st, ctx, True, not b) if d else w for w, d, b in zip(words, dyn, bare)]  # the variables the guard knows
    dyn = [d and ("$" in w or "`" in w) for w, d in zip(words, dyn)]
    base = _base(words[0])
    if _is_sl(words):
        return None
    if base in ("cd", "pushd", "popd"):
        _cd(base, words, c, st, ctx)
        return None
    if base == "mkdir":
        _mkdir(words, c, st, ctx)
    if base not in ("node", "nodejs"):  # a NODE_OPTIONS word this command runs with: its preloads are judged here, whatever the command (a node reads them at its own run) (#1777)
        v = _node_options(base, c, st, ctx, depth, True)
        if v is not None:
            return v
    v = None
    fl = _flags(c.seg, ctx)
    if dyn[0] or fl.get(words[0]):  # a command word the guard cannot read ($(echo rm), ${RM:-rm}, /bin/r?)
        for w in words[1:]:  # it may be rm or tee: every operand is a write target
            if w.startswith("-") or w == "":
                continue
            v = _check(w, c.inn, st, ctx, None, fl.get(w, ""))
            if v is not None:
                break
    elif "/" in words[0] and base not in SHELLS and _run_script(words[0], None, words[1:], c, st, ctx, depth) is not None:  # a script file run by its path: written earlier in this call, or by this session
        v = _run_script(words[0], None, words[1:], c, st, ctx, depth)
    elif base in SHELLS:
        v = _shell(words, dyn, c, st, ctx, depth)
    elif base == "uv" and words[1:2] == ["run"] and (v := _uv(words, c, st, ctx, depth)) is not None:
        pass
    elif base in ("eval", "source", "."):
        v = _source_or_eval(base, words, dyn, c, st, ctx, depth)
    elif base == "find":
        v = _find(words, c, st, ctx, depth)
    else:
        v = _targets(words, dyn, base, xargs, c, st, ctx, depth)
    if base in DISTURB or base in SHELLS or INTERP.match(base):  # a later cd into a folder this may remove is not sure
        st.shared["disturbed"] = True
    if base in POISON:
        c.ok = c.fail = (None,)
    return v


CLOBBER = frozenset({"read", "mapfile", "readarray", "getopts", "let", "unset"})  # builtins that set a variable the guard cannot read
ARITH = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*(?:[-+*/%&|^]|<<|>>)?=(?!=)|(?:\+\+|--)\s*([A-Za-z_][A-Za-z0-9_]*)|([A-Za-z_][A-Za-z0-9_]*)\s*(?:\+\+|--)")


def _arith_names(text: str) -> list[str]:  # every variable an arithmetic text assigns: `=`, `op=`, `++`/`--` before or after the name
    return [a or b or c for a, b, c in ARITH.findall(text)]


def _clobber(words: list[str], sub: str | None, st: _State) -> None:  # a builtin or `((...))` that sets variables: they become unknown
    names = []
    if not words and sub and sub.startswith("(") and sub.endswith(")"):  # `((v=1))`
        names = _arith_names(sub)
    elif words and words[0] == "let":  # `let v++`, `let 'v += 1'`
        names = _arith_names(" ".join(words[1:]))
    elif words and words[0] in CLOBBER:  # `read v`, `let v=1`, `unset v`
        names = [re.split(r"[=\[]", x)[0] for x in words[1:] if NAME.match(re.split(r"[=\[]", x)[0])]
    elif words and words[0] == "printf" and "-v" in words[:-1]:  # `printf -v v ...`
        names = [words[words.index("-v") + 1].split("[")[0]]
    for n in names:
        _assign(st, n, "" if n == "NODE_OPTIONS" and words[:1] == ["unset"] else None)  # an unset NODE_OPTIONS preloads nothing (#1777)


def _dyn_name(words: list[str]) -> bool:  # does a declare-family, read or printf -v word make a nameref or name a variable the walk cannot read?
    if not words:
        return False
    if words[0] in DECLARE:
        return any(re.match(r"-[A-Za-z]*n", x) or (not x.startswith("-") and re.search(r"[$`'\"]", x.split("=", 1)[0])) for x in words[1:])
    if words[0] == "read":
        return any(not x.startswith("-") and re.search(r"[$`'\"]", x) for x in words[1:])
    if words[0] == "printf" and "-v" in words[:-1]:
        return re.search(r"[$`'\"]", words[words.index("-v") + 1]) is not None
    return False


def _assign(st: _State, name: str, new: str | None) -> None:  # set a shell variable; a reassigned one keeps its earlier value to be judged too
    old = st.vars.get(name, new)
    if old != new:  # reassigned: every value is judged (_alternatives)
        if old is None or new is None:
            new = None
        elif old not in st.multi.get(name, []):
            st.multi.setdefault(name, []).append(old)
    st.vars[name] = new


def _redir_text(r: Redirect) -> str:  # a write redirect as written: its fd, then `op target` (an fd duplicate `>&2`, `2>&-` with no space)
    dup = r.op == ">&" and (r.target == "-" or r.target.removesuffix("-").isdigit())
    return f"{r.fd}{r.op}{r.target}" if dup else f"{r.fd}{r.op} {r.target}"


def _seg_text(seg: Segment) -> str:  # the segment's words, then each write redirect as `op target`
    parts = list(seg.words)
    parts += [_redir_text(r) for r in seg.redirects if r.op in WRITE_REDIRECTS]
    return " ".join(parts)


def _run(c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # one segment; a verdict not yet named gets this segment's text (the innermost wins)
    v = _run_seg(c, st, ctx, depth)
    if v is not None and not v.cmd:
        return replace(v, cmd=_seg_text(c.seg))
    return v


def _run_seg(c: _Cmd, st: _State, ctx: _Ctx, depth: int) -> Verdict | None:  # one segment: nested bodies, redirects, then the command
    seg = c.seg
    _tick(ctx)
    st.here = c.inn
    ctx.cmd = None
    for body in seg.bodies:  # substitutions run in a subshell that reads the block's stdin
        sub = st.fork(c.inn)
        sub.stdin, sub.pipe = list(c.stdin), c.piped
        v = _walk_text(body, sub, ctx, depth + 1)
        if v is not None:
            return v
    arr = ctx.arrays.get(id(seg))
    parts = _array_parts(seg) if arr is not None and arr[0] == "body" else None
    if parts is not None:  # an array body: its words run nothing, its substitutions run
        for part in parts:
            for body in part.bodies:
                sub = st.fork(c.inn)
                sub.stdin, sub.pipe = list(c.stdin), c.piped
                v = _walk_text(body, sub, ctx, depth + 1)
                if v is not None:
                    return v
    elif seg.subshell is not None:
        sub = st.fork(c.inn)
        sub.stdin, sub.pipe = list(c.docs), c.piped  # a `( ... ) <<EOF` subshell reads the command's own docs too
        v = _walk_text(seg.subshell, sub, ctx, depth + 1)
        if v is not None:
            return v
    for r in seg.redirects:
        tgt = r.target
        if r.op not in WRITE_REDIRECTS or tgt in ("", "-") or tgt.startswith(("(", "<(", ">(")):
            continue
        if r.op == ">&" and (tgt.isdigit() or tgt.rstrip("-").isdigit()):  # an fd duplicate
            continue
        tgt = tgt.lstrip(" \t")  # a target re-read from a decoded -c word keeps the space after `>`
        before = set(st.shared["wrote"])
        redir0 = set(st.shared["redir"])  # the keys only redirects wrote before this one (#1161)
        scr0 = dict(st.shared["scripts"])  # the recorded texts before this write drops its own (#884)
        prior = dict(st.shared["scripts"]) if r.op == ">>" and seg.heredocs else {}  # the text this call recorded before an append (#780)
        v = _check(tgt, c.inn, st, ctx, None, r.glob, not r.bare, redir=True)
        lit = tgt  # the target as written, or its expansion when a known variable fills it (#1070)
        if v is not None and "$" in tgt and "`" not in tgt:
            lit = _expand(tgt, st, ctx, True, not r.bare)
            if "$" in lit or "`" in lit or "?" in lit or _is_glob(lit):  # a part the guard does not know stays unknown
                lit = tgt
        if v is not None and v.kind == "code" and not r.glob and len(c.inn) == 1 and c.inn[0] is not None and "$" not in lit and "`" not in lit:  # a literal target from one known folder
            keys = (_clean(v.abs), _clean(os.path.realpath(v.abs))) if "\0" not in v.abs else ()
            same = {k for k in keys if k in redir0 and not _written_below((k,), st, only=st.shared["other"]) and not _copied(k, st)}  # a target only redirects wrote earlier (#1161)
            ok, why = _housekeeping(v, ctx, False, write=True, wrote=before, raw=_raw(lit, c.inn[0]), same=same)
            if ok:
                for k in keys:  # a key that passed on the redirects-only rule is re-checked when the walk ends (#1161)
                    if k in before and k in same:
                        st.shared["reused"].setdefault(k, v)
                v = None
            else:
                v.why = why
        if v is not None:
            return v
        if seg.heredocs and seg.words and _base(seg.words[0]) == "cat" and r.op in (">", ">|", ">>"):
            t = _expand(tgt, st, ctx)  # a script written here may run later in the command
            for d in c.inn:
                if t.startswith("/") or d:
                    key = _kplace(_winpath(t) if t.startswith("/") else (d or "") + "/" + t)
                    if st.shared.get("linked") or _twin(key, st):  # a path two mktemp folders share: its text may be the other one's (#1217)
                        continue
                    if r.op != ">>":
                        st.shared["scripts"][key] = seg.heredocs[0]
                    elif key in prior:  # an append to text recorded earlier: both parts
                        st.shared["scripts"][key] = prior[key] + ("" if prior[key].endswith("\n") else "\n") + seg.heredocs[0]
        elif not seg.heredocs and len(seg.redirects) == 1 and r.op in (">", ">|", ">>") and not r.glob:  # `cat F > D`, `git show R:F > D`: D gets the text (#884)
            _redirect_text(seg, r, tgt, c, st, ctx, before, scr0)
    words, dyn, i = list(seg.words), list(seg.dyn), 0
    neg = False  # `! cmd`: success and failure swap
    while i < len(words) and words[i] in LEAD_KW:
        neg = neg != (words[i] == "!" and not dyn[i])
        i += 1
    if seg.arith is not None:  # `(( v=1 ))`, `for (( i=0; ...))`: the names it assigns become unknown
        for name in _arith_names(seg.arith):
            _assign(st, name, None)
    if i + 1 < len(words) and words[i] in ("for", "select") and not dyn[i] and NAME.match(words[i + 1]):  # a loop the walk did not unroll: its variable is unknown
        _assign(st, words[i + 1], None)
        return None
    if i < len(words) and words[i] in NO_CMD_KW:
        return None
    _clobber(words[i:], seg.subshell, st)
    if _dyn_name(words[i:]):  # a nameref or a name built at run time may be PATH or TMPDIR (#1217)
        st.shared["path"] = True
        ctx.tmpset = True
    assigns = []
    while i < len(words) and ASSIGN.match(words[i]):  # leading NAME=value words
        assigns.append((words[i], dyn[i]))
        i += 1
    if assigns and i < len(words):  # `IFS= read -r X` sets X too
        c.cmdenv.update(w.split("=", 1)[0].rstrip("+") for w, _d in assigns if w.split("=", 1)[0].rstrip("+") in PREFIXED and not (words[i] in DECLARE))
        _clobber(words[i:], None, st)
    if i < len(words) and words[i] in DECLARE:  # export NAME=value
        assigns = [(w, d) for w, d in zip(words[i + 1:], dyn[i + 1:]) if ASSIGN.match(w)]
        i = len(words)
    if i >= len(words):  # nothing but assignments: the shell's variables
        if c.persist:
            for w, d in assigns:
                name, val = w.split("=", 1)
                plus, name = name.endswith("+"), name.rstrip("+")
                if name == "PATH":  # kept for the whole call: a conditional assignment leaves no variable behind (#1217)
                    st.shared["path"] = True
                if arr is not None and arr[0] == "head" and w == words[-1] and arr[1] == name:  # an array's value is unknown
                    _assign(st, name, None)
                    continue
                ctx.site = (seg, assigns.index((w, d)))
                mk = None if plus or not d else _mktemp_value(val, st, ctx)
                if name == "NODE_OPTIONS" and d:
                    val = _node_self(val, name not in st.vars)
                val = mk if mk is not None else _expand(val, st, ctx, False) if d else val
                if plus:  # `NAME+=x` appends to the value; one this command never set is unknown
                    prev = st.vars.get(name)
                    val = "$" if prev is None else prev + val
                new = None if ("$" in val or "`" in val) else val
                if name == "NODE_OPTIONS":  # a value that preloads code, or one the guard cannot read, is judged where it is set, from this folder, whatever command runs next (#1777)
                    v = _node_value(new, c, st, ctx, depth)
                    if v is not None:
                        return v
                if plus and not (c.cond or c.chained):  # the appended value replaces the old one; the old is not a second value
                    st.vars[name] = new
                else:  # a loop body or conditional chain: the earlier value stays possible
                    _assign(st, name, new)
        return None
    v = _run_words(words[i:], dyn[i:], c, st, ctx, depth, _bare(seg)[i:])
    if neg:
        c.ok, c.fail = c.fail, c.ok
    return v


def _array_parts(seg: Segment) -> list[Segment] | None:  # the segments of an array body when it holds only words and substitutions, else None
    assert seg.subshell is not None  # only an array body is asked
    parts = guard_lex.split(seg.subshell)
    if all(not x.redirects and not x.heredocs and x.subshell is None and x.sep in ("\n", "") for x in parts):
        return parts
    return None


def _arrays(text: str, segs: list[Segment]) -> dict[int, tuple[str, str, Segment]]:  # id(segment) -> ("head"|"body", NAME, segment) for each `NAME=(words)` the lexer split in two
    out = {}
    for e in range(len(segs) - 1):
        head, body = segs[e], segs[e + 1]
        if head.sep != ";" or not head.words or body.words or body.subshell is None or not _lit(head, len(head.words) - 1):
            continue
        m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\+?=", head.words[-1])
        if m is None:
            continue
        k = _lead(head)
        mid = head.words[k:-1]
        if mid and mid[0] in DECLARE:  # `local -a NAME=(...)`: options, then assignments
            ok = all(x.startswith("-") or ASSIGN.match(x) for x in mid[1:])
        else:
            ok = all(ASSIGN.match(x) for x in mid)
        name = m.group(1)
        if not ok or not re.search(r"(^|[\s;&|(){}!])" + name + r"\+?=\(", text) or re.search(r"(^|[\s;&|(){}!])" + name + r"\+?=[ \t]*;", text):  # `x=; (cmd)` keeps the subshell walk
            continue
        out[id(head)], out[id(body)] = ("head", name, head), ("body", name, body)
    return out


def _alternatives(seg: Segment, st: _State) -> list[dict[str, str]] | None:  # every mix of earlier values ({name: value}) of the reassigned variables the segment uses; None when over MAX_BRACE
    if not st.multi:
        return []
    text = " ".join(seg.words + [r.target for r in seg.redirects] + seg.heredocs + seg.bodies + [seg.subshell or ""])
    used = [(k, vals) for k, vals in st.multi.items() if re.search(r"\$\{?" + k + r"\b", text) or (
        k in TILDE_FORM and re.search(r"(^|\s)" + re.escape(TILDE_FORM[k]) + r"(/|\s|$)", text))]  # its tilde form: ~, ~+, ~-
    total = 1
    for _, vals in used:
        total *= len(vals) + 1  # the current value or one earlier value
    if total - 1 > MAX_BRACE:
        return None
    combos = [{}]
    for k, vals in used:
        combos = [dict(c, **{k: x}) if x is not None else c for c in combos for x in [None] + list(vals)]
    return [c for c in combos if c]  # the all-current mix is already judged


def _maybe_unset(st: _State, name: str) -> None:  # past a block or chain that may not have run the first assignment of a name: its value is one possible value
    if name not in st.vars:
        return
    val = st.vars[name]
    if val is None:  # an unknown value stays unknown; a KNOWN name keeps the mark, so does NODE_OPTIONS (its value may preload code, #1777)
        if name not in KNOWN and name != "NODE_OPTIONS":
            del st.vars[name]
        return
    if name in KNOWN or name in os.environ:  # the hook's environment may hold it: the value before the command is unknown
        del st.vars[name]
    else:  # bash starts with it unset: empty, beside the literal
        st.vars[name] = ""
    have = st.multi.setdefault(name, [])
    if val not in have:
        have.append(val)


def _snap(st: _State) -> tuple[frozenset[tuple[str, str | None]], frozenset[tuple[str, frozenset[str]]]]:  # the variables and their earlier values, comparable between two walks
    return frozenset(st.vars.items()), frozenset((k, frozenset(v)) for k, v in st.multi.items())


def _loopy(seg: Segment, fors: bool = True) -> bool:  # does the segment start a loop (`for`, `while`, `until`, `select`, after `time`)?
    k = _lead(seg)
    while _lit(seg, k) and seg.words[k] == "time":
        k += 1
    return _lit(seg, k) and seg.words[k] in (("for",) if fors else ()) + ("while", "until", "select")


def _lit(seg: Segment, k: int) -> bool:  # is word k there, not dynamic and not quoted (a missing quoted entry counts as False)?
    return k < len(seg.words) and not seg.dyn[k] and not (seg.quoted[k] if k < len(seg.quoted) else False)


def _lead(seg: Segment) -> int:  # index of the first word after the leading `do`, `then`, `!` ... keywords
    k = 0
    while _lit(seg, k) and seg.words[k] in LEAD_KW and seg.words[k] not in OPEN_KW:  # `if`, `while`, `until` open a block themselves
        k += 1
    return k


def _opens(seg: Segment) -> bool:  # does the segment open a block (`if`, `for` ... after leading keywords and `time`)?
    k = _lead(seg)
    while _lit(seg, k) and seg.words[k] == "time":  # `time while ...; done` opens a block like _loopy reads it
        k += 1
    return _lit(seg, k) and seg.words[k] in OPEN_KW


def _closes(seg: Segment) -> bool:  # does the segment close a block (`fi`, `done`, `esac`)?
    return _lit(seg, 0) and seg.words[0] in CLOSE_KW


SEQ_WORD = re.compile(r"\$\(seq( -?\d+){1,3}\)")
SEQ_TAMPER = re.compile(r"\b(?:alias|unalias|hash|enable|function|builtin|command)\b|\bseq\s*\(|\bPATH\b")  # a seq that may not be the program


def _numbers(w: str, brace: bool, ctx: _Ctx) -> list[str] | None:  # the words of an unquoted `{a..b}` (brace word) or `$(seq [a [s]] b)` of plain integers, bash's own order and zero padding; None when anything else
    if brace:
        m = re.fullmatch(r"\{(-?\d+)\.\.(-?\d+)\}", w)
        if not m:
            return None
        a, b = m.groups()
        lo, hi = int(a), int(b)
        pad = max(len(a), len(b)) if any(x.lstrip("-").startswith("0") and len(x.lstrip("-")) > 1 for x in (a, b)) else 0
        step = 1 if hi >= lo else -1
        if abs(hi - lo) >= MAX_BRACE:
            return None
        return [str(x).zfill(pad) if x >= 0 else "-" + str(-x).zfill(max(pad - 1, 0)) for x in range(lo, hi + step, step)]
    if not SEQ_WORD.fullmatch(w) or ctx.ifs or SEQ_TAMPER.search(ctx.text):
        return None
    n = [int(x) for x in w[5:-1].split()]
    first, step, last = (1, 1, n[0]) if len(n) == 1 else ((n[0], 1, n[1]) if len(n) == 2 else (n[0], n[1], n[2]))
    if step <= 0 or last < first or (last - first) // step + 1 > MAX_BRACE:
        return None
    return [str(x) for x in range(first, last + 1, step)]


def _loop_values(seg: Segment, k: int, st: _State, ctx: _Ctx) -> list[str] | None:  # the words bash binds for a for header's list (from word k), None when unreadable
    vals = []
    for x in range(k, len(seg.words)):
        w, q = seg.words[x], (seg.quoted[x] if x < len(seg.quoted) else False)
        g = seg.globs[x] if x < len(seg.globs) else ""
        if g in ("g", "u"):  # an unquoted glob, or a brace in a quoted word
            return None
        n = None if q else _numbers(w, g == "b", ctx)
        if n is not None:  # `{a..b}` or `$(seq ...)` of plain integers
            cand = n
        elif g == "b":
            cand = _braces(w)
            if cand is None:  # a sequence, or too many words
                return None
        elif seg.dyn[x]:
            if ctx.ifs or any(re.search(r"\$\{?" + n + r"\b", w) for n in st.multi) or (q and w.startswith("~")):
                return None
            cand = [_expand(w, st, ctx)]
        elif not q and (w == "~" or w.startswith("~/")):
            cand = [_expand(w, st, ctx)]
        elif not q and w.startswith("~"):  # `~+`, `~-`, `~user`: a folder the guard cannot name
            return None
        else:
            cand = [w]
        if any(a == "" or re.search(r"[$`\s*?\[]", a) for a in cand):  # bash splits and globs an unquoted `$NAME` later
            return None
        vals.extend(cand)
        if len(vals) > MAX_BRACE:
            return None
    return vals or None


_MISSING = object()


def _after_loop(st: _State, name: str, vals: list[str], pre: object) -> None:  # past the last done: the loop may have run fewer times, or in a subshell
    if pre is None:
        st.vars[name] = None
        return
    cur = st.vars.get(name)
    if cur is None:
        return
    for old in list(vals) + ([pre] if isinstance(pre, str) else []):
        if old != cur and old not in st.multi.get(name, []):
            st.multi.setdefault(name, []).append(old)


def _hold_back(st: _State, held: dict[int, tuple[str, list[str]]], loop: int) -> None:  # past a loop: the earlier values its copies set aside are possible again
    name, vals = held.pop(loop, ("", []))
    for old in vals:
        if old != st.vars.get(name) and old not in st.multi.get(name, []):
            st.multi.setdefault(name, []).append(old)


def _unroll(segs: list[Segment], i: int, st: _State, ctx: _Ctx) -> tuple[int, list[Segment], dict[int, tuple[str, str]], dict[int, tuple[str, list[str], object]]] | None:  # (index of done, segments with the body once per value, binds) for a readable for loop
    seg = segs[i]
    p, w = _lead(seg), seg.words
    if not (_lit(seg, p) and _lit(seg, p + 1) and _lit(seg, p + 2) and w[p] == "for" and w[p + 2] == "in" and NAME.match(w[p + 1])):
        return None
    if any(b and not SEQ_WORD.fullmatch("$(" + b + ")") for b in seg.bodies) or seg.subshell is not None or seg.redirects or seg.heredocs:  # a `$(seq ...)` list word is read by _loop_values
        return None
    name = w[p + 1]
    vals = _loop_values(seg, p + 3, st, ctx)
    if vals is None:
        return None
    depth, end = 1, None
    for e in range(i + 1, len(segs)):  # the matching `done`
        if _opens(segs[e]):
            depth += 1
        elif _closes(segs[e]):
            depth -= 1
            if depth == 0:
                end = e
                break
    if end is None or segs[end].words[0] != "done":
        return None
    if any(re.search(r"\$\{?" + name + r"\b", r.target) for r in segs[end].redirects):  # bash reads it before the loop binds NAME
        return None
    new: list[Segment] = []
    binds: dict[int, tuple[str, str]] = {}
    done, last = segs[end], None
    pre = st.vars.get(name, _MISSING)  # the value before the loop
    cut = lambda xs, pad: (list(xs) + [pad] * p)[:p] + [pad] * 4
    for n, val in enumerate(vals):
        h = replace(seg, words=w[:p] + ["for", name, "in", val], dyn=cut(seg.dyn, False), quoted=cut(seg.quoted, False), globs=cut(seg.globs, ""), bodies=cut(seg.bodies, ""))
        binds[id(h)] = (name, val)
        new.append(h)
        new.extend(segs[i + 1:end])
        last = replace(done) if n == len(vals) - 1 else replace(done, sep=";")
        new.append(last)
    return end, new, binds, {id(last): (name, vals, pre)}


def _docs_of(seg: Segment) -> list[str]:  # the heredocs and here-string texts a segment feeds its command
    return list(seg.heredocs) + [r.target + "\n" for r in seg.redirects if r.op == "<<<"]


def _block_stdin(segs: list[Segment]) -> dict[int, list[Any]]:  # id(segment) -> [docs, piped] it takes from the blocks and groups of this list
    out, stack = {}, []
    for e, seg in enumerate(segs):
        if _opens(seg):
            stack.append(e)
        elif _closes(seg) and stack:
            o = stack.pop()
            docs, piped = _docs_of(seg), o > 0 and segs[o - 1].sep == "|"
            if piped and segs[o - 1].words[:1] == ["cat"] and all(x.startswith("-") for x in segs[o - 1].words[1:]):  # `cat <<EOF | while ...`
                docs = _docs_of(segs[o - 1]) + docs
            if docs or piped:  # a block that feeds nothing adds nothing
                for x in segs[o:e]:
                    have = out.setdefault(id(x), [[], False])
                    have[0].extend(docs)
                    have[1] = have[1] or piped
        elif not seg.words and seg.subshell is None and seg.group >= 0:  # a closing group: `{ ...; } <<EOF`, `x | { ...; }`
            o = min(seg.group, e)
            docs, piped = _docs_of(seg), o > 0 and segs[o - 1].sep == "|"
            if piped and segs[o - 1].words[:1] == ["cat"] and all(x.startswith("-") for x in segs[o - 1].words[1:]):
                docs = _docs_of(segs[o - 1]) + docs
            if docs or piped:
                for x in segs[o:e]:
                    have = out.setdefault(id(x), [[], False])
                    have[0].extend(docs)
                    have[1] = have[1] or piped
        elif not seg.words and seg.subshell is None and (seg.heredocs or any(r.op == "<<<" for r in seg.redirects)):  # a heredoc with no known group
            docs = _docs_of(seg)
            for x in segs[:e]:
                out.setdefault(id(x), [[], False])[0].extend(docs)
    return out


def _rolled_end(segs: list[Segment], i: int, op: str, bstdin: dict[int, list[Any]]) -> int | None:  # index of the done of the rolled loop at i, None when _walk cannot replay it on its own
    if op == "|" or segs[i].sep == "|":  # a loop in a pipeline runs in a subshell
        return None
    depth = 1
    for e in range(i + 1, len(segs)):  # the matching `done`, as _unroll finds it
        if _opens(segs[e]):
            depth += 1
        elif _closes(segs[e]):
            depth -= 1
            if depth == 0:
                break
    else:
        return None
    if segs[e].words[0] != "done" or segs[e].sep in ("|", "&", "&&", "||"):  # a chain or pipeline goes on past the done
        return None
    body = segs[i:e + 1]
    inner = _block_stdin(body)
    if any(bstdin.get(id(x)) != inner.get(id(x)) for x in body):  # a block or group around the loop feeds it stdin
        return None
    return e


def _replay(body: list[Segment], st: _State, ctx: _Ctx, depth: int, force_cond: bool) -> Verdict | None:  # run a rolled loop's header .. done again from the folders its last round left, until they stop growing
    ctx.replay.add(id(body[0]))
    try:
        d = st.dirs
        for _ in range(MAX_DIRS + 2):  # the folders only grow; past MAX_DIRS they are (None,)
            v = _walk(body, st, ctx, depth, force_cond)
            if v is not None:
                return v
            st.dirs = _union(d, st.dirs)  # the loop may stop after any round
            if st.dirs == d:
                return None
            d = st.dirs
        st.dirs = (None,)  # no fixed point: the folder is unknown
        return None
    finally:
        ctx.replay.discard(id(body[0]))


def _walk(segs: list[Segment], st: _State, ctx: _Ctx, depth: int, force_cond: bool = False) -> Verdict | None:  # judge the segments in order; st.dirs follows the cds
    segs, heads, dones = list(segs), {}, {}  # a for loop is unrolled in the copy; heads: header copy -> (variable, value)
    n, i, ok, depth_c = len(segs), 0, None, 0
    fail: tuple[str | None, ...] = ()  # read only while ok is set
    start = st.dirs
    bstdin = _block_stdin(segs)
    pend = []  # (name, block depth, chained) of first assignments that may not have run
    skips = {}  # block depth -> the directories where the chain before its header skipped the block
    held: dict[int, tuple[str, list[str]]] = {}  # unrolled loop (its last done copy) -> (variable, earlier values set aside while a copy runs its own value)
    loops: dict[int, int] = {}  # header copy -> its unrolled loop: a nested loop on the same variable keeps its own held values
    marks: dict[int, tuple[list[Segment], tuple[str | None, ...], Any, int]] = {}  # id(done) of a rolled loop -> (its header .. done, the folders, variables and link count at its header), replayed after the done unless its first pass left them as they were (#1776)
    while i < n:
        op = segs[i - 1].sep if i > 0 else ""
        late: tuple[str | None, ...] = ()  # the skipped directories of a rolled loop: they rejoin after its replay, which starts from the folders its body left
        if _closes(segs[i]) and depth_c in skips and not (i + 1 < n and id(segs[i + 1]) in heads):  # the block's last close: the skipped directories come back
            if id(segs[i]) in marks:
                late = skips.pop(depth_c)
            else:
                st.dirs = _union(st.dirs, skips.pop(depth_c))
        skip = (fail if op == "&&" else ok) if op in ("&&", "||") and ok is not None else None  # where the chain does not reach this segment
        if op in ("&&", "||") and ok is not None:
            inn = ok if op == "&&" else fail
        else:  # a new chain
            inn, ok, fail, start = st.dirs, None, (), st.dirs
        st.here = inn  # a for header's list is read from here
        un = _unroll(segs, i, st, ctx) if id(segs[i]) not in heads and segs[i].sep != "|" else None
        if un is not None:
            orig = [segs[i]] + segs[i + 1:un[0]] + [segs[un[0]]]  # header, body, done before the copy
            segs[i:un[0] + 1] = un[1]
            n = len(segs)
            heads.update(un[2])
            loops.update(dict.fromkeys(un[2], next(iter(un[3]))))
            old = {id(x) for x in orig[1:]}  # the body segments are reused; the header and done copies are new
            for x in un[1]:
                if id(x) not in old and id(x) not in bstdin:
                    src = orig[0] if id(x) in un[2] else orig[-1]
                    if id(src) in bstdin:
                        bstdin[id(x)] = bstdin[id(src)]
            dones.update(un[3])
        elif id(segs[i]) not in heads and id(segs[i]) not in ctx.replay and _loopy(segs[i]):  # a rolled loop: its next round starts at the header
            e = _rolled_end(segs, i, op, bstdin)
            if e is None:
                ctx.wide += 1  # _walk_text runs the whole text again from the folders it leaves
            else:
                marks[id(segs[e])] = (segs[i:e + 1], inn, _snap(st), ctx.alias_n)
        j = i
        while j < n - 1 and segs[j].sep == "|":  # a pipeline: every part runs in its own subshell
            j += 1
        sep = segs[j].sep
        u_ok = u_fail = inn
        for k in range(i, j + 1):
            seg = segs[k]
            if _opens(seg):
                depth_c += 1
            elif _closes(seg):
                depth_c = max(0, depth_c - 1)
                for e in [e for e in pend if e[1] > depth_c]:
                    pend.remove(e)
                    _maybe_unset(st, e[0])
            if id(seg) not in heads and _loopy(seg) and not _loopy(seg, False):  # a for loop that was not unrolled
                ctx.rolled += 1
            if k > i and id(seg) not in heads and id(seg) not in ctx.replay and _loopy(seg):  # a loop piped into runs in a subshell: _walk does not replay it
                ctx.wide += 1
            if not inn:  # a branch that cannot run
                continue
            if id(seg) in dones:  # the last done copy: the earlier values stay possible
                _hold_back(st, held, id(seg))
                _after_loop(st, *dones[id(seg)])
            if id(seg) in heads:  # an unrolled header: it binds its variable to this copy's value
                _tick(ctx)
                st.vars[heads[id(seg)][0]] = heads[id(seg)][1]
                held.setdefault(loops[id(seg)], (heads[id(seg)][0], []))[1].extend(st.multi.pop(heads[id(seg)][0], []))  # the copy's body sees only its own value
                if i == j:
                    u_ok, u_fail = inn, inn
                continue
            extra, bpipe = bstdin.get(id(seg), ([], False))  # what the blocks and groups around it feed it
            cstdin, cpipe = st.stdin + extra, st.pipe or bpipe
            docs = _docs_of(seg)
            prev = segs[k - 1] if k > i else None
            if prev is not None and prev.words[:1] == ["cat"] and all(x.startswith("-") for x in prev.words[1:]):
                docs = _docs_of(prev) + docs  # `cat <<EOF | sh`
            docs += cstdin
            persist = i == j and sep != "&"
            c = _Cmd(seg, inn, persist, (k > 0 and segs[k - 1].sep == "|") or cpipe, docs, st.cond or force_cond or depth_c > 0)
            c.chained, c.stdin, c.pipe = op in ("&&", "||"), cstdin, cpipe
            known = set(st.vars)
            v = _run(c, st, ctx, depth)
            alts = _alternatives(seg, st) if v is None else []  # a reassigned variable: its earlier values
            if alts is None:
                v = _unknown(ctx, "too many variable values")
            for combo in (alts or []):
                before = dict(st.vars)
                st2 = st.fork(c.inn)  # an earlier value runs for real on its own copy of the shell
                st2.vars.update(combo)
                c2 = _Cmd(seg, c.inn, c.persist, c.piped, docs, c.cond)
                c2.chained, c2.stdin, c2.pipe = c.chained, c.stdin, c.pipe
                v = _run(c2, st2, ctx, depth)
                if v is not None:
                    break
                c.ok, c.fail = _union(c.ok, c2.ok), _union(c.fail, c2.fail)
                for name, val in st2.vars.items():  # what the run changed goes back, so derived names keep every value
                    if val != combo.get(name, before.get(name, _MISSING)):
                        _assign(st, name, val)
                for name, vals in st2.multi.items():
                    have = st.multi.setdefault(name, [])
                    for x in vals:
                        if x not in have and x != st.vars.get(name):
                            have.append(x)
                    if not have:
                        del st.multi[name]
            if v is not None:
                return v
            if c.chained or depth_c > 0:  # a first assignment that may not have run
                pend.extend((x, depth_c, c.chained) for x in st.vars if x not in known)
            if i == j:
                u_ok, u_fail = c.ok, c.fail
        if ok is None:
            ok, fail = u_ok, u_fail
        elif op == "&&":
            ok, fail = u_ok, _union(fail, u_fail)
        else:
            ok, fail = _union(ok, u_ok), u_fail
        if sep not in ("&&", "||"):  # the chain ends: the shell may sit in any directory the chain can leave it
            st.dirs = _union(ok, fail) or start
            ran = _union(u_ok, u_fail)
            if skip is not None and ran and i == j and _opens(segs[i]) and segs[i].words[_lead(segs[i])] in BODY_KW:  # `cd x && for ...; do`: the body runs only where the header ran
                st.dirs, skips[depth_c] = ran, _union(skips.get(depth_c, ()), skip)
            ok, fail = None, ()
            for e in [e for e in pend if e[2]]:
                pend.remove(e)
                _maybe_unset(st, e[0])
        if id(segs[j]) in marks:
            body, hdirs, hsnap, hn = marks.pop(id(segs[j]))
            if st.dirs != hdirs or ctx.alias_n != hn or _snap(st) != hsnap:  # a first pass that left them as they were has reached the fixed point: a second walk repeats it
                v = _replay(body, st, ctx, depth, force_cond)
                if v is not None:
                    return v
        if late:
            st.dirs = _union(st.dirs, late)
        i = j + 1
    for loop in list(held):  # a loop whose last done did not run: its earlier values stay possible
        _hold_back(st, held, loop)
    for d in skips.values():  # a block left open: its skipped directories stay possible
        st.dirs = _union(st.dirs, d)
    for e in pend:
        _maybe_unset(st, e[0])
    return None


def judge(command: str, cwd: str | None, project: str, mode: str, sds: Sequence[str] = (), transcript: str | None = None) -> Verdict | None:  # Verdict for the first write the policy denies, else None
    ctx = _Ctx(command, project, mode, sds)
    ctx.transcript = transcript
    here = _clean(_winpath(cwd)) if cwd else ctx.projn
    if not here.startswith("/"):
        here = _clean(ctx.projn + "/" + here)
    try:
        st = _State((here,))
        v = _walk_text(command, st, ctx, 0)
        if v is None:  # a write later in the text may precede a repeat of a redirect (loops, find -exec, xargs): re-check each reused key (#1161)
            reused: dict[str, Verdict] = st.shared["reused"]
            for k, rv in reused.items():
                if _written_below((k,), st, only=st.shared["other"]) or _copied(k, st):
                    rv.why = "a path another command of this call writes too"
                    return rv
        return v
    except _Unknown as e:  # a NUL in a path, a `..` after an unreadable folder, or the step or time budget spent: blocks when the guard enforces
        return _unknown(ctx, {"path": "a path with a NUL", "unread": "a `..` after a folder the guard cannot read"}.get(e.args[0], "step or time budget"))


MESSAGES = {
    "harness": ["Blocked: superlite's T3 thread identity cache (SUPERLITE_HOME/harness) is written only by its hooks."],
    "protected": ["Blocked: .superlite/orchestrator.json and .superlite/human-replies.jsonl are never written directly. "
                  "Change the orchestrator state only with `sl orchestrator ...` (for example `sl orchestrator approve "
                  "--review <path>`); human-replies.jsonl is written only by the hook that records the human's replies. "
                  ".superlite/backlog.json is written only by `sl backlog`; the run files of a state folder outside the "
                  "project are protected by their absolute path."],
    "human": ["Human orchestrator: no build starts until the human approves the plan. Write the review plan "
              "docs/plans/<date>-<topic>.review.md (see skills/writing-plans/review-plan.md), show its path with a "
              "five-line summary, ask the human to reply approve, end your turn, then run sl orchestrator approve "
              "--review <path>."],
    "code": ["Blocked: the superlite coordinator must not write project code. Dispatch it instead:",
             "- Fix: give a fixer a finding id F-<Tn>-<n>, tiered per skills/subagent-driven-development/fixing.md: known cause, "
             "one module -> fixer-sonnet; cross-module -> fixer-sonnet-high; unknown cause -> fixer-opus. A brief you write by "
             "hand goes to .superlite/briefs/fix-<id>.md (`sl findings route` writes them for you); .superlite/fixes/<id>.md "
             "holds only the note the fixer writes itself.",
             "- Wave 0 skeleton/stub/config files belong to an implementer-haiku task.",
             "- New code belongs to an implementer task. You may write only docs/plans/**, docs/*/plans/**, SPEC*.md, "
             "docs/**/*.md, docs/** images (png, jpg, jpeg, gif, svg, webp), any docs.md and .superlite/**, rm a file or folder git "
             "does not track and no task Owns, and write or rm a git-ignored path no task Owns.",
             "- Logs and command output: redirect them into {scratch}/ (for example > {scratch}/ios-test.log), or into a git-ignored folder no task Owns such as .build/, named literally or through a variable with one known value; a name built from $(...) stays unknown.",
             "- An inline build (the run's plan holds exactly one task): you may write that task's Owns yourself.",
             "- A throwaway edit to check a render: `sl render_edit start <file>` records it and allows the edit; "
             "`sl render_edit restore` undoes it.",
             "- A project check that writes files (a reproduction or verification command such as `make record-fixtures`): give it to a checker as a `C<n>: run <command>; see: <what must hold>` line (fleet on: `sl fleet spawn --role checker --brief <file>`; fleet off: Agent `superlite:checker`); it runs the command in the run root, reports, and puts back what it wrote (agents/checker.md, Command checks).",
             "- A throwaway script (count lines, compare outputs, time a command): write it under {scratch}/ and run it from "
             "there. The folder is git-ignored and `sl orchestrator end` removes it; a run of a script there is judged like a "
             "heredoc script, so it may read the project but not write project code. A subprocess call whose program is "
             "not a string literal (`[prog, ...]`) is judged unknown; a list name bound once to a literal list (used "
             "only as the call's argument or a `*` splat) counts as that list, `sys.executable` as python3, and a later "
             "argument that is not a literal is judged like an unknown shell variable.",
             "- After the run, `sl orchestrator end` archives the run markers and the guard stops; never delete "
             ".superlite by hand."],
}


def _scratch_hint(project: str, sd: str) -> str:  # the coordinator's throwaway-script folder: project-relative when the state folder lies in the project
    return sd[len(project) + 1:] + "/scratch" if sd.startswith(project + "/") else sd + "/scratch"


def _hint(word: str) -> str:  # the way out for the kind of word the guard could not resolve
    if word.startswith(("<(", ">(")):
        return SOURCE_HINT
    if word.startswith("eval ") and word.endswith(": text the guard cannot resolve"):
        return EVAL_HINT
    if word.endswith(CHANGED):
        return CHANGED_HINT
    if SUBPROCESS_WORD.match(word):  # a subprocess program or argument list built at run time (#1503)
        return SUBPROCESS_HINT
    if SCRIPT_WORD.match(word):  # a write path inside script code the guard cannot resolve (#1503)
        return SCRIPT_HINT
    return MANY_HINT if word == "too many variable values" else UNRESOLVED_HINT


def _way_out(cmd: str, word: str) -> str:  # the hint line for an unresolved word: a capture hint wins, and an eval word keeps EVAL_HINT's `--also` sentence after it (#1503); a captured run_tests wait line takes no paths
    hint = _hint(word)
    cap = guard_tools.capture_hint(cmd, word)
    if not cap:
        return hint
    return cap + " " + EVAL_ALSO if hint == EVAL_HINT and cap != guard_tools.RUN_TESTS_CAPTURE_HINT else cap


def _flat(s: str, limit: int = 120) -> str:  # one line, no control characters
    s = re.sub(r"[\r\n\t]", " ", s)
    return re.sub(r"[\x00-\x1f\x7f]", "", s)[:limit].strip()


def _incident(sd: str, kind: str, tool: str, target: str, rule: str | None = None, cwd: str | None = None, command: str | None = None) -> None:  # append one incident line; never raises
    try:
        row = {"kind": kind, "agent": "coordinator", "tool": tool, "target": _flat(target, 400 if rule else 120)}
        if rule:  # a rule-block row names the rule and the directory
            row.update(rule=rule, cwd=cwd)
        if command:  # a named target also names the refused command (#1378)
            row["command"] = _flat(command, 400)
        with open(os.path.join(sd, "incidents.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except (OSError, TypeError, ValueError):
        pass


def _args(argv: Sequence[str]) -> tuple[str, str, str, str | None]:  # (mode, project, sd, owns or None)
    opts = {}
    it = iter(argv)
    for a in it:
        if a in ("--mode", "--project", "--sd", "--owns"):
            opts[a[2:]] = next(it)
        else:
            raise ValueError("unknown argument " + a)
    if opts.get("mode") not in ("idle", "active", "human") or "project" not in opts or "sd" not in opts:
        raise ValueError("--mode, --project and --sd are required")
    return opts["mode"], opts["project"], opts["sd"], opts.get("owns")


def _owns_ok(path: str, project: str, sd: str) -> bool:  # may the coordinator write this file as the inline task's Owns? any doubt is no
    try:
        ctx = _Ctx("", project, "active", (sd,))
        if not ctx.inline or "\0" in path:
            return False
        full = _clean(path if path.startswith("/") else ctx.projn + "/" + path)
        real = _real(full)
        return bool(_rel(real, ctx.projreal)) and _owned(real, ctx) and _judge_path(path, ctx.projn, ctx) is None
    except Exception:  # noqa: BLE001
        return False


def _err(text: str) -> None:  # print on stderr whatever the stream's encoding
    try:
        print(text, file=sys.stderr)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode("ascii"), file=sys.stderr)


def _ack() -> None:  # the allow line the hook waits for: an exit 0 without it was no judge (a fake cached Python)
    nonce = os.environ.get("SUPERLITE_GUARD_NONCE", "")
    print("guard: ok" + (" " + nonce if nonce else ""))


_PY_BL = re.compile(r"backlog(\.py)?\s+(decide|answer|start|plan)(?![A-Za-z0-9_-])", re.I)


def py_data(code: str) -> bool:  # #1142: True when a Python program holds the backlog words only in string literals and comments and cannot run text
    masked = guard_tools._mask(code)
    if masked is None or any(r.search(masked) for r in guard_tools._RUNS_TEXT):
        return False
    return not _PY_BL.search(masked.replace("\\", "").replace('"', "").replace("'", ""))


def _py_data_main() -> int:  # --py-data: the program on stdin; exit 0 and the ack only for data, any error or doubt is 1
    try:
        ok = py_data(sys.stdin.read())
    except Exception:  # noqa: BLE001
        return 1
    if ok:
        _ack()
        return 0
    return 1


def main(argv: list[str] | None = None) -> int:  # hook entry: 2 blocks, 0 passes and every internal error
    if (sys.argv[1:] if argv is None else argv) == ["--py-data"]:
        return _py_data_main()
    try:
        mode, project, sd, owns = _args(sys.argv[1:] if argv is None else argv)
    except (ValueError, StopIteration):
        return 0
    if owns is not None:  # --owns PATH: exit 0 and the ack only for an active run's inline Owns file, else 1
        if mode == "active" and _owns_ok(owns, project, sd):
            _ack()
            return 0
        return 1
    tool, cmd = "", ""
    try:
        data = json.loads(sys.stdin.read())
        if not isinstance(data, dict):
            raise ValueError("hook input is not an object")
        tool = str(data.get("tool_name") or "")
        tin = data.get("tool_input")
        cmd = tin.get("command") if isinstance(tin, dict) else None
        if not isinstance(cmd, str):
            raise ValueError("no command in the hook input")
        cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else None
        pd = os.environ.get("SUPERLITE_FLEET_PARENT_DIR")
        tp = data.get("transcript_path") if isinstance(data.get("transcript_path"), str) else None
        v = judge(cmd, cwd or project, project, mode, (sd, pd) if pd else (sd,), transcript=tp)
    except Exception as e:  # noqa: BLE001  fail open on anything
        _incident(sd, "guard-error", tool, f"{type(e).__name__}: {e}")
        _ack()  # the judge ran and logged its own error
        return 0
    if v is None:
        _ack()
        return 0
    named = v.rel not in ("?", ".")
    target = v.rel if named and not v.word else f"unresolved {_flat(v.word)} in: {cmd}" if v.word else cmd  # the word first: the incident cuts the rest
    rule = v.tag or v.kind
    _incident(sd, "rule-block", tool, target, rule=rule, cwd=cwd or project, command=(v.cmd or cmd) if named and not v.word else None)
    for line in MESSAGES[rule]:
        _err(line.replace("{scratch}", _scratch_hint(project, sd)))  # the scratch folder line (#690) names its folder
    if v.cmd:  # the one command of the chain that was refused
        _err(REFUSED.format(_flat(v.cmd, 300)))
    if v.kind == "protected" and v.word and not v.tag:  # a protected block from a word the guard cannot resolve: the cause, the way out and the word
        found = [n for n in NAMES if n in cmd.lower()] or NAMES  # the protected names the command mentions, in NAMES order; all when the mention came from another text
        _err("Why protected: the command names a protected file (" + ", ".join(found) + "); the target the guard cannot resolve may be one of them.")
        _err(_way_out(cmd, v.word).replace("{scratch}", _scratch_hint(project, sd)))
        if v.site:
            _err(f"Subprocess call: {v.site}")
        _err(f"Unresolved word: {_flat(v.word, 500)}")
        _err(f"Blocked command: {_flat(cmd)}")
    if v.kind != "protected":  # the protected message names no target
        if v.why:  # why the target is no housekeeping, right after the refused line
            _err(f"Not housekeeping: {_flat(v.why, 300)}")
        if v.word:  # the word the guard could not resolve
            _err(_way_out(cmd, v.word).replace("{scratch}", _scratch_hint(project, sd)))  # the way out for the cause, right before the word so the last lines stay as before
            if v.site:
                _err(f"Subprocess call: {v.site}")
            _err(f"Unresolved word: {_flat(v.word, 500)}")
        if named:  # the absolute path on its own line; the last line stays `Blocked target: <rel>` as before
            _err(f"Absolute target: {_flat(v.abs, 500)}")
            _err(f"Blocked target: {_flat(v.rel, 500)}")
        else:
            _err(f"Blocked command: {_flat(cmd)}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
