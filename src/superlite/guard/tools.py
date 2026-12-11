"""Tools and interpreters: name the paths a simple command writes.

targets(words) takes the already-decoded words of one simple command (the lexer did the quoting) and returns the
paths it writes, as written: "." for a whole-tree discard (git reset --hard), "?" for a write whose target is not
literal, a directory with a trailing "/" for an extraction into it. COMMANDS holds the lower-case command names this
module reads (a path and ".exe" are stripped from the command word first).
"""

from __future__ import annotations

import ast
import fnmatch
import functools
import io
import os
import posixpath
import re
import shlex
import tokenize
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from superlite.guard import files as guard_files
from superlite.guard import lex as guard_lex

_PY = re.compile(r"^(python|pypy|py)[\d.]*$")
_NODE = frozenset({"node", "nodejs", "bun"})
_SEVENZ = frozenset({"7z", "7za", "7zr", "7zz"})
_TARS = frozenset({"tar", "bsdtar", "gtar", "gnutar"})
_PS_ALIAS = {"ri": "remove-item", "del": "remove-item", "erase": "remove-item", "rd": "remove-item",
             "copy": "copy-item", "cpi": "copy-item", "move": "move-item", "mi": "move-item", "ren": "rename-item",
             "rni": "rename-item", "sc": "set-content", "ac": "add-content", "ni": "new-item", "clc": "clear-content",
             "tee-object": "tee-object", "export-csv": "export-csv", "export-clixml": "export-clixml",
             "expand-archive": "expand-archive", "invoke-webrequest": "invoke-webrequest", "iwr": "invoke-webrequest",
             "invoke-restmethod": "invoke-webrequest", "irm": "invoke-webrequest"}
_PS_CMDLETS = frozenset({
    "set-content", "add-content", "clear-content", "out-file", "new-item", "remove-item", "copy-item", "move-item",
    "rename-item",
}) | frozenset(_PS_ALIAS)
COMMANDS: frozenset[str] = frozenset(
    {"git", "cpio", "pax", "ruby", "php", "perl", "unzip", "python", "python3", "python2", "py", "pypy", "pypy3"}
    | _TARS | _NODE | _SEVENZ | _PS_CMDLETS
)
RUN_TESTS_CAPTURE_HINT = (
    "The guard cannot follow a value captured from sl run_tests output: start the run with sl run_tests ... "
    "--background, then run sl run_tests --wait with no path as its own command (it waits on this tree's newest "
    "background run), or copy the printed wait: line literally into the next command."
)
ROUTE_CAPTURE_HINT = (
    "The guard cannot follow a value captured from sl findings route output: add --send and route starts one fixer "
    "per brief itself (sl findings route --plan PLAN --send REPORT.json), or copy the literal brief= path it printed "
    "into the next command; add a note to a brief with the Edit tool."
)
SL_CAPTURE_HINT = (
    "The guard cannot follow a value captured from sl {tool} output: run the tool in one call, then copy the literal "
    "text it printed into the next command instead of capturing it in a variable."
)
_CAPTURE_STEPS = 4  # variable-to-variable hops capture_hint follows
_VAR_READ = re.compile(r"\$(\w+)|\$\{(\w+)\}")
_CAP_WORD = re.compile(r"[^\s|;&()<>]+")


def _cmd(word: str) -> str:
    base: str = re.split(r"[/\\]", word)[-1].lower()
    return base[:-4] if base.endswith(".exe") else base


def _join(base: str, p: str) -> str:
    """p below the directory base; base "" or "." leaves p alone."""
    if not base or base == "." or p == "?" or p.startswith("/") or re.match(r"^[A-Za-z]:[/\\]", p):
        return p
    if p in (".", "./", ""):
        return base
    while p.startswith("./"):
        p = p[2:]
    return base.rstrip("/") + "/" + p


def _dirp(d: str) -> str:
    return d if d.endswith(("/", "\\")) else d + "/"


def _uniq(items: list[str]) -> list[str]:
    out: list[str] = []
    for i in items:
        if i not in out:
            out.append(i)
    return out


# ---------------------------------------------------------------- git

_GIT_VALOPTS = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--exec-path",
                          "--config-env"})
_GIT_CMDS = frozenset(
    "add am annotate apply archive bisect blame branch bundle cat-file check-ignore checkout checkout-index cherry "
    "cherry-pick clean clone commit config count-objects describe diff diff-files diff-index diff-tree difftool fetch "
    "format-patch fsck gc grep help init log ls-files ls-remote ls-tree merge merge-base mergetool mv notes prune pull "
    "push range-diff read-tree rebase reflog remote repack replace reset restore rev-list rev-parse revert rm "
    "shortlog show show-ref sparse-checkout stash status submodule switch symbolic-ref tag update-index update-ref "
    "version worktree write-tree".split()
)
_GIT_SKIP = frozenset({"-s", "--source", "-b", "-B", "--orphan", "-e", "--exclude"})  # an option and its word
_GIT_VALLETTERS = {"clean": "e", "restore": "s", "checkout": "bB", "switch": "cC"}


def _git_flag(args: list[str], short: str, long: str, sub: str) -> bool:
    """args hold --LONG (also shortened to a prefix) or -SHORT in a cluster, read up to the first value letter."""
    vals = _GIT_VALLETTERS.get(sub, "")
    for a in args:
        if a == "--":
            return False
        if a.startswith("--"):
            o = a[2:].split("=", 1)[0]
            if long and o and long.startswith(o):
                return True
        elif a.startswith("-") and short:
            for ch in a[1:]:
                if ch == short:
                    return True
                if ch in vals:
                    break
    return False


_GIT_OUT = frozenset({"diff", "log", "show", "format-patch", "archive", "diff-tree", "diff-index", "diff-files",
                      "range-diff", "whatchanged", "show-branch"})


def _git_out(sub: str, args: list[str], base: str) -> list[str]:
    """--output=FILE (also shortened), format-patch -o DIR, archive -o FILE: the file or folder written."""
    out: list[str] = []
    names = ("output", "output-directory") if sub == "format-patch" else ("output",)
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            break
        v = None
        if a.startswith("--"):
            o, eq, val = a[2:].partition("=")
            if o in names or (len(o) >= 3 and any(n.startswith(o) for n in names)):
                v = val if eq else (args[i] if i < len(args) else "?")
                i += 0 if eq else 1
        elif a.startswith("-o") and sub in ("format-patch", "archive"):
            v = a[2:] if len(a) > 2 else (args[i] if i < len(args) else "?")
            i += 0 if len(a) > 2 else 1
        if v is not None:
            out.append(_join(base, v))
    return _uniq(out)


_GIT_CONFIG_WRITTEN = re.compile(r"(?:^|[^\w./-])git(?:\s+-\S+(?:\s+[^-\s]\S*)?)*\s+config(?:\s|$)")
_UNKNOWN_TREE = "$GIT_WORK_TREE"  # a work tree the guard cannot name
_READ_ONLY = frozenset({"grep", "egrep", "fgrep", "rg", "echo", "printf", "test", "[", "true", "false", ":", "cat", "head",
                        "tail", "wc", "ls", "pwd", "date"})  # commands whose words never run


_LIVE_DEPTH = 8  # nesting levels re-lexed by _live_text; deeper bodies count as raw text (the judge's MAX_DEPTH)


def _live_text(text: str) -> str:  # the text of `text` that can run; unreadable: the raw text
    try:
        return _live(text, 0, False)
    except (RecursionError, Exception):  # a lexer error or a nest too deep to walk: the conservative reading, all of it
        return text


@functools.lru_cache(maxsize=64)
def _live(text: str, depth: int, consumed: bool) -> str:  # `text` without a read-only command's words, unless its output is consumed
    if depth >= _LIVE_DEPTH:  # too deep to read: the raw text, the conservative reading
        return text
    out: list[str] = []
    for sg in guard_lex.split(text):
        k = 0
        while k < len(sg.words) and (sg.words[k] in guard_lex._CONTROL or guard_lex._ASSIGN.match(sg.words[k])):
            k += 1
        runs = _cmd(sg.words[k]) == "rg" and any(w.startswith(("--pre", "--hostname-bin")) for w in sg.words[k:]) if k < len(sg.words) else False  # rg runs the command these options name
        piped = consumed or sg.sep in ("|", "|&")  # the output feeds a substitution or the next stage, which can run it
        if k >= len(sg.words) or runs or piped or _cmd(sg.words[k]) not in _READ_ONLY:
            out.extend(sg.words)
        else:  # the assignments before it still run
            out.extend(sg.words[:k])
        out.extend(sg.heredocs)
        out.extend(r.target for r in sg.redirects)
        out.extend(_live(b, depth + 1, True) for b in sg.bodies)
        if sg.subshell:
            out.append(_live(sg.subshell, depth + 1, consumed))
    return "\n".join(out)


def _is_abs(p: str) -> bool:
    return p.startswith("/") or re.match(r"^[A-Za-z]:[/\\]", p) is not None


def _dyn(w: str) -> bool:  # a word whose value the guard cannot read: "?" (a non-literal argument), a $ or a backtick (#726)
    return w == "?" or "$" in w or "`" in w


_CALL_DIR: list[str | None] = [""]  # the folder the subprocess call being read runs in, from the shell's folder ("": the shell's own, None: unknown) (#728)


def _exists(cwd: str | None, base: str, p: str) -> bool:  # does p exist below base (from cwd)?
    if "$" in base or "$" in p or base.startswith("~") or p.startswith("~"):  # an unknown folder: nothing to look at
        return False
    full = _join(base, p)
    if not _is_abs(full):  # a subprocess call's cwd= folder (#728)
        if _CALL_DIR[0] is None:
            return False
        full = _join(_CALL_DIR[0], full)
    return os.path.exists(full if _is_abs(full) or cwd is None else os.path.join(cwd, full))


def _inside(cwd: str | None, top: str) -> bool:  # does the shell sit in top (unknown: yes)?
    if cwd is None:
        return True
    a, b = os.path.realpath(cwd), os.path.realpath(top)
    return a == b or a.startswith(b.rstrip("/") + "/")


def _alias(words: list[str], i: int, al: str, cfg: dict[str, str], cwd: str | None, env: Mapping[str, str | None] | None, top: str | None, text: str | None, cflag: bool,
           why: list[str] | None = None) -> list[str]:
    """A -c alias of a subcommand that is no git command, judged as what it runs (one level deep)."""
    rest = words[i:]
    if al.startswith("!"):  # git runs a shell alias at the work tree's top
        paths = _shell(al[1:] + "".join(" " + shlex.quote(a) for a in rest))
        if top and (cflag or _inside(cwd, top)):
            paths = [_join(top, p) for p in paths]
        return paths
    try:
        aw = shlex.split(al)
    except ValueError:
        if why is not None:
            why.append(f"{words[i - 1]}: an alias the guard cannot split")
        return ["?"]
    if not aw or aw[0].lower() in {k[6:] for k in cfg if k.startswith("alias.")}:  # an alias of another alias: not followed
        if why is not None:
            why.append(f"{words[i - 1]}: an alias of another alias")
        return ["?"]
    return _git(words[:i - 1] + aw + rest, cwd, env, top, text, why)


def _git(words: list[str], cwd: str | None = None, env: Mapping[str, str | None] | None = None, top: str | None = None,
         text: str | None = None, why: list[str] | None = None) -> list[str]:
    base, sub, i, cflag, wt, cfg = "", "", 1, False, None, {}
    toks: list[str] = []  # what makes the config unreadable, in the order why() names it
    unk = False  # a config the guard cannot read (include, --config-env, GIT_CONFIG*, a git dir, git config in the command)
    n = len(words)
    while i < n:
        a = words[i]
        if a in _GIT_VALOPTS:
            v = words[i + 1] if i + 1 < n else ""
            if a == "-C":
                base = _join(base, v) if base else v
                cflag = True
            elif a == "--work-tree":
                wt = v
                cflag = True
            elif a == "-c":
                k, _, val = v.partition("=")
                cfg[k.lower()] = val
                if k.lower().startswith(("include.", "includeif.")):
                    toks.append("-c include.")
            elif a == "--config-env":
                toks.append("--config-env")
            elif a == "--git-dir":
                cflag = True
            i += 2
            continue
        if a.startswith("--work-tree="):
            wt = a.split("=", 1)[1]
            cflag = True
        elif a.startswith("--config-env="):
            toks.append("--config-env")
        elif a.startswith("--git-dir="):
            cflag = True
        elif a.startswith("-C") and len(a) > 2:
            base = _join(base, a[2:]) if base else a[2:]
            cflag = True
        elif a.startswith("-"):
            pass
        else:
            sub = a
            i += 1
            break
        i += 1
    if not sub:
        return []
    if _dyn(sub):  # a subcommand that is not a literal may be checkout, restore, apply or clean (#726)
        if why is not None:
            why.append(f"subcommand {sub} is not a literal")
        return ["?"]
    blob = _live_text(text) if text is not None else " ".join(words)
    low = blob.lower()
    for tok, hit in (("GIT_CONFIG", "GIT_CONFIG" in blob), ("GIT_DIR", "GIT_DIR" in blob), ("--git-dir", "--git-dir" in low),
                     ("git config", _GIT_CONFIG_WRITTEN.search(low) is not None)):
        if hit:
            toks.append(tok)
    rank = ["-c include.", "--config-env", "GIT_CONFIG", "GIT_DIR", "--git-dir", "git config"]
    toks.sort(key=rank.index)
    unk = bool(toks)
    env = env or {}
    if wt is None:  # not given on the command line: GIT_WORK_TREE (precise from env, else named elsewhere), core.worktree
        if "GIT_WORK_TREE" in env:
            wt = env["GIT_WORK_TREE"] or _UNKNOWN_TREE
        elif "GIT_WORK_TREE" in blob:
            wt = _UNKNOWN_TREE
        elif "core.worktree" in cfg:
            wt = cfg["core.worktree"]
        elif unk:
            wt = _UNKNOWN_TREE
    if wt is not None:
        if not wt or wt.startswith("~") or "$" in wt or "`" in wt:  # an unknown tree
            base = _UNKNOWN_TREE
        else:
            base = wt if _is_abs(wt) or not base else _join(base, wt)
    if sub not in _GIT_CMDS:
        al = [v for k, v in cfg.items() if k.startswith("alias.") and k[6:] == sub.lower()]
        if al:
            return _alias(words, i, al[-1], cfg, cwd, env, top, text, cflag, why)
        if unk and why is not None:
            why.append(f"{sub}: no git command, read as an alias while the command names {toks[0]}")
        return ["?"] if unk else []  # an alias from a config this cannot read
    args = words[i:]
    out = _git_args(sub, args, base, cwd, why)
    if "?" in out or any(t == "?" or t.endswith("/?") or "$" in t or "`" in t for t in out):  # the targets already hold an unknown word: its cause stays (#749)
        return out
    return _uniq(out + _git_unknown_opts(sub, args, base, cwd))


_GIT_MAYBE = {"reset": "--hard", "switch": "-f", "checkout": "-f", "restore": "-W", "read-tree": "-u", "checkout-index": "-a"}
_GIT_SWITCH_NEW = frozenset({"-c", "-C", "--create", "--force-create", "--orphan", "--detach", "-d"})


def _git_unknown_opts(sub: str, args: list[str], base: str, cwd: str | None) -> list[str]:
    """An unknown word where an option may stand is read once as the subcommand's writing flag (#749)."""
    flag = _GIT_MAYBE.get(sub)
    if not flag or (sub in ("reset", "checkout") and "--" in args):  # git refuses words after -- there
        return []
    skips = _GIT_SKIP | {"-c", "-C", "--create", "--force-create"} if sub == "switch" else _GIT_SKIP
    pos: list[int] = []
    nops = 0
    k = 0
    while k < len(args):
        a = args[k]
        k += 1
        if a == "--":
            break
        if a in skips:
            k += 1
        elif guard_files._unknown(a, True):
            pos.append(k - 1)
        elif not a.startswith("-"):
            nops += 1
    out: list[str] = []
    for j in pos:
        if sub == "switch" and nops == 0 and not any(a in _GIT_SWITCH_NEW for a in args):  # git needs a branch operand
            continue
        if sub == "reset" and any(a in ("--soft", "--mixed") for a in args):  # one mode
            continue
        out += _git_args(sub, args[:j] + [flag] + args[j + 1:], base, cwd, None)
    return out


def _git_args(sub: str, args: list[str], base: str, cwd: str | None, why: list[str] | None) -> list[str]:
    paths: list[str] = []
    ops: list[str] = []
    dd, skip = False, False
    for a in args:  # the operands after the subcommand; -- ends the options
        if skip:
            skip = False
            continue
        if dd:
            paths.append(a)
        elif a == "--":
            dd = True
        elif a in _GIT_SKIP:
            skip = True
        elif not a.startswith("-"):
            ops.append(a)
    for a in args:
        if a == "--":
            break
        if a.startswith("--") and len(a) > 2 and "pathspec-from-file".startswith(a[2:].split("=", 1)[0]):
            if why is not None:
                why.append("--pathspec-from-file")
            return ["?"]
    root = base or "."

    def whole() -> list[str]:
        return [root if base else "."]

    if sub == "apply" and any(a in ("--check", "--stat", "--numstat", "--summary") for a in args) \
            and not any(a in ("--apply", "--index", "--cached", "-3", "--3way") for a in args):  # reads only
        return []
    if sub in ("apply", "am"):  # the patch may touch any file below the directory git runs in
        return whole()
    if sub in _GIT_OUT:  # a command that writes its output to a named file or folder
        return _git_out(sub, args, base)
    if sub == "stash":  # the first word that is not an option or an option's value is the subcommand; an unknown one may rewrite the tree (#750)
        first, skip = None, False
        for a in args:
            if skip:
                skip = False
            elif a in ("-m", "--message", "--pathspec-from-file"):
                skip = True
            elif a == "--":
                break
            elif not a.startswith("-"):
                first = a
                break
        if first is None or first in ("push", "save", "list", "show", "create", "store", "drop", "clear"):
            return []
        return whole()  # pop, apply, branch and a word that is not known
    if sub == "reset":
        for a in args:  # also shortened (--har); an unclear --m counts as --merge
            if a == "--":
                break
            if a.startswith("--") and len(a) > 2:
                o = a[2:].split("=", 1)[0]
                if any(w.startswith(o) for w in ("hard", "merge", "keep")):
                    return whole()
        return []
    if sub == "switch":
        return whole() if _git_flag(args, "f", "force", sub) or _git_flag(args, "", "discard-changes", sub) else []
    if sub == "checkout-index":
        pre = [_join(base, a.split("=", 1)[1]) for a in args if a.startswith("--prefix=")]  # files land under the prefix
        if _git_flag(args, "f", "force", sub) or _git_flag(args, "a", "all", sub):
            return pre or whole()
        return pre
    if sub == "read-tree":
        return whole() if _git_flag(args, "u", "", sub) else []
    if sub not in ("checkout", "restore", "rm", "mv", "clean"):
        return []
    if sub not in ("restore", "checkout") and _git_flag(args, "n", "dry-run", sub):
        return []
    if sub == "restore":
        if _git_flag(args, "S", "staged", sub) and not _git_flag(args, "W", "worktree", sub):
            return []
        paths = ops + paths
    elif sub == "rm":
        if _git_flag(args, "", "cached", sub):
            return []
        paths = ops + paths
    elif sub == "mv":
        paths = ops + paths
    elif sub == "clean":
        paths = ops + paths or ["./?"]  # no path: any file below the directory, its own folder is no target
    else:  # checkout: without --, <tree-ish> <path>..., or one operand that names an existing path
        if _git_flag(args, "f", "force", sub):
            return whole()
        if not dd:
            if len(ops) >= 2:
                paths = ops[1:]
            start = any(_git_flag(args, s, lg, sub) for s, lg in (("b", ""), ("B", ""), ("", "orphan"), ("", "detach")))  # the operand is a commit
            if ops and (ops[0].startswith("~") or _exists(cwd, base, ops[0]) or any(  # --ours/--theirs/--conflict take only paths
                    _git_flag([x], "", "ours", sub) or _git_flag([x], "", "theirs", sub)
                    or _git_flag([x], "", "conflict", sub) for x in args)):
                paths.append(ops[0])
            elif ops and _dyn(ops[0]) and not start:  # an operand that is not a literal may be a path (#726)
                if why is not None:
                    why.append(f"checkout operand {ops[0]} may be a path; git switch takes only a branch")
                paths.append("?")
        if _git_flag(args, "p", "patch", sub) and not paths:
            paths = ["."]
    out: list[str] = []
    for p in paths:
        out.append("?" if p.startswith(":") else _join(base, p))  # pathspec magic
    return _uniq(out)


# ---------------------------------------------------------------- archives

_TAR_VAL = frozenset(
    "file files-from exclude exclude-from exclude-tag exclude-tag-under exclude-tag-all strip-components "
    "use-compress-program transform xform owner group mode mtime newer newer-mtime after-date format label suffix "
    "blocking-factor record-size tape-length info-script new-volume-script volno-file rsh-command rmt-command "
    "index-file checkpoint-action hole-detection level listed-incremental quoting-style quote-chars no-quote-chars "
    "sort starting-file to-command warning xattrs-include xattrs-exclude owner-map group-map pax-option options "
    "include newer-than uid gid uname gname passphrase older older-mtime older-than older-mtime-than "
    "newer-mtime-than sparse-version exclude-ignore exclude-ignore-recursive set-mtime-format".split()
)
_TAR_FLAG = frozenset(  # long options without a separate value (or with one only after =): the riskier reading
    "xattrs checkpoint incremental extract get directory cd absolute-names to-stdout verbose list create append "
    "update diff delete gzip gunzip bzip2 xz lzma lzip lzop zstd compress uncompress keep-old-files keep-newer-files "
    "overwrite no-overwrite-dir preserve-permissions same-permissions preserve-order same-order same-owner "
    "no-same-owner no-same-permissions numeric-owner one-file-system recursive dereference hard-dereference "
    "ignore-zeros ignore-failed-read totals utc sparse selinux no-selinux acls no-acls no-xattrs touch wildcards "
    "no-wildcards anchored no-anchored show-omitted-dirs show-transformed-names atime-preserve remove-files "
    "unlink-first skip-old-files overwrite-dir no-recursion null verify check-links interactive confirmation "
    "occurrence backup full-time exclude-vcs exclude-backups exclude-caches exclude-caches-all exclude-caches-under "
    "no-ignore-case ignore-case posix restrict help usage version".split()
)
_TAR_ALL = _TAR_VAL | _TAR_FLAG


_TAR_MODES = frozenset("create list append update catenate concatenate diff compare delete".split())  # tar modes other than extract, spelled out whole (#727)


def _tar(args: list[str]) -> list[str]:
    x = absn = False
    unk = other = False  # an unknown word where an option may stand; a literal mode other than extract (#727)
    d, explicit, first, dd = ".", False, True, False
    oq = ""
    members: list[tuple[str, str]] = []

    def cd(new: str) -> str:  # tar joins a relative -C onto the one before it
        if new.startswith("/") or re.match(r"^[A-Za-z]:[/\\]", new):
            return new
        return new if d == "." else d.rstrip("/") + "/" + new

    for a in args:
        if oq:  # a value
            ch, oq = oq[0], oq[1:]
            if ch == "C":
                d, explicit = cd(a), True
            first = False
            continue
        r = ""
        if dd:
            members.append((d, a))
            continue
        if a != "--" and guard_files._unknown(a, True):  # it may be -x or -xP (#727)
            unk = True
        if a == "--":
            dd = True
        elif a.startswith("--"):  # a long option, also shortened to a prefix; an unclear prefix is the riskier option
            o = a[2:].split("=", 1)[0]
            other = other or o in _TAR_MODES
            if "extract".startswith(o) or "get".startswith(o):
                x = True
            if "absolute-names".startswith(o):
                absn = True
            if "to-stdout".startswith(o) and len(o) >= 4:  # --to and --to- may be --to-command
                return []
            if "directory".startswith(o) or "cd".startswith(o):  # --cd: bsdtar's name for -C
                if "=" in a:
                    d, explicit = cd(a.split("=", 1)[1]), True
                else:
                    oq = "C"
            elif "=" not in a:  # --file X, --older-than D: the next word is the value, no member name
                names = [n for n in _TAR_ALL if n.startswith(o)]
                if o in _TAR_ALL:
                    names = [o]
                if names and all(n in _TAR_VAL for n in names):
                    oq = "V"
        elif a.startswith("-") and len(a) > 1:
            r = a[1:]
        elif first and a.isalpha() and a.isascii():  # old style: tar xf
            r = a
        else:
            members.append((d, a))
        for i, ch in enumerate(r):
            if ch == "s" and a.startswith("-") and r[i + 1:i + 2] and not r[i + 1].isalnum():  # bsdtar -s,old,new, : the rest is a value
                break
            if ch in "ctruAd":  # a mode other than extract: tar takes one mode (#727)
                other = True
            if ch == "x":
                x = True
            elif ch == "P":
                absn = True
            elif ch == "O":  # members go to stdout
                return []
            elif ch in "CfTXbKNgVHLFI":
                if a.startswith("-"):
                    rest = r[i + 1:]
                    if rest:
                        if ch == "C":
                            d, explicit = cd(rest), True
                    else:
                        oq = ch
                    break
                oq += ch
        first = False
    if unk and not other:  # an unknown word may be -x and -P: members land anywhere (#727)
        return ["?"]
    if not x:
        return []
    if absn:  # absolute member names land anywhere
        return ["?"]
    out = [_join(md, m) for md, m in members]  # a member lands in the directory in force, the shell's by default
    if explicit or not members:
        out.append(_dirp(d))
    return _uniq(out)


def _unzip(args: list[str]) -> list[str]:
    d, oq, absn = ".", "", False
    for a in args:
        if oq:
            if oq == "C":
                d = a
            oq = ""
            continue
        if a.startswith("--") or not a.startswith("-") or len(a) < 2:
            continue
        r = a[1:]
        for i, ch in enumerate(r):
            if ch in "ltvZzpc":  # listing, testing, piping: nothing is written
                return []
            if ch == ":":
                absn = True
            elif ch == "d":
                if i + 1 < len(r):
                    d = r[i + 1:]
                else:
                    oq = "C"
                break
            elif ch == "P":  # -P PASSWORD
                if i + 1 >= len(r):
                    oq = "P"
                break
            elif ch == "x":  # the member names to leave out follow
                break
    return ["?"] if absn else [_dirp(d)]


def _sevenz(args: list[str]) -> list[str]:
    sub = next((a.lower() for a in args if not a.startswith("-")), "")
    if sub not in ("x", "e"):
        return []
    d = "."
    for a in args:
        if a.startswith("-o") and len(a) > 2:  # -ooutdir (-ao... is the overwrite mode)
            d = a[2:]
    return [_dirp(d)]


def _cpio(args: list[str]) -> list[str]:
    for a in args:
        if a in ("--extract", "--pass-through"):
            return ["?"]
        if a.startswith("-") and not a.startswith("--"):
            for ch in a[1:]:
                if ch in "HFIORCEM":  # an option with a value ends the cluster
                    break
                if ch in "ip":
                    return ["?"]
    return []


_PAX_VALUE = frozenset("bfopsxBEGTU")  # pax option letters that take a value


def _pax(args: list[str]) -> list[str]:  # -r (read, copy) writes names the guard cannot see; -w writes its -f archive (#1263)
    write, archive, take = False, "-", ""
    for a in args:
        if take:
            if take == "f":
                archive = "?" if guard_files._unknown(a, True) else a
            take = ""
            continue
        if a == "--":
            break
        if guard_files._unknown(a, True):  # it may be -r
            return ["?"]
        if not a.startswith("-"):
            continue
        for i, ch in enumerate(a[1:], 1):
            if ch == "r":
                return _why("pax read mode extracts names the archive holds")
            if ch == "w":
                write = True
            elif ch in _PAX_VALUE:  # the rest of the cluster, or the next word
                if i + 1 == len(a):
                    take = ch
                elif ch == "f":
                    archive = a[i + 1:]
                break
    return [archive] if write and archive != "-" else []


# ---------------------------------------------------------------- interpreter code

class _Name(str):  # an argument that stands for several literals (a name assigned or looped over several)
    alts: list[str] = []


_NAMES: list[dict[str, list[str]]] = [{}]  # the names of the code in hand that are assigned only literals
_PARTS: list[dict[str, list[str]]] = [{}]  # the names whose value has an unknown piece (_UNK): read only by a content writer's file name (#1503)
_ASSIGN = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*([-+*/%|&^@]|//|\*\*|<<|>>)?=(?![=>])\s*")
_TUP = re.compile(r"(?m)^[ \t]*([A-Za-z_]\w*(?:[ \t]*,[ \t]*[A-Za-z_]\w*)+)[ \t]*=(?![=>])[ \t]*")  # a, b = x, y
_FOR = re.compile(r"(?<![\w.])for\s+([A-Za-z_][\w\s,()]*?)\s+in\s+")
_UNK = "\x00"  # an unknown piece inside a composed path
_TEMP: list[str | None] = [None]  # the temp root of the code in hand (None: unknown)
_TEMP_ENV = re.compile(r"\$(?:TMPDIR|TEMP|TMP)\b|\$\{(?:TMPDIR|TEMP|TMP)\}")
_TEMP_NAMED = re.compile(r"\b(?:TMPDIR|TEMP|TMP|tempdir)\b")
_PATH_CTORS = frozenset({"Path", "PurePath", "PosixPath", "WindowsPath", "PurePosixPath", "PureWindowsPath"})
_JOINS = frozenset({"os.path.join", "posixpath.join", "ntpath.join", "path.join", "join"})
_IDENT = re.compile(r"[A-Za-z_]\w*")
_WALRUS = re.compile(r"(?<![\w$.])([A-Za-z_]\w*)\s*:=()(?!=)\s*")  # NAME := value; group 2 is empty: a plain binding (#750)
_ATTR_STORE = re.compile(r"\.\s*([A-Za-z_]\w*)\s*(?:[-+*/%|&^@]|//|\*\*|<<|>>)?=(?![=>])")  # OBJ.NAME = v: the name may be a module's global (#750)
_TEXT_STORE = re.compile(r"\bsetattr\s*\([^,()]*(?:\([^()]*\))?[^,()]*,\s*['\"](\w+)['\"]|\b(?:globals|vars|locals)\s*\(\s*\)\s*\[\s*['\"](\w+)['\"]|__dict__\s*\[\s*['\"](\w+)['\"]")  # a name rebound through its text (#750)
_IMPORT = re.compile(r"(?m)(?:^|[;:])[ \t]*(?:from\s+[\w.]+\s+)?import\s+(\([^)]*\)|[^\n;]*)")  # the names an import statement binds (#750)
_STR_OPEN = re.compile(r"([rRbBuUfF]{0,2})('''|\"\"\"|'|\")")


def _final(v: str, named: bool = False) -> str:  # an unknown piece becomes a `?` component below an absolute literal prefix (or an f-string's), else all is unknown; named: a content writer takes the path
    if _UNK not in v:
        return v
    pre = v[:v.index(_UNK)]
    cut = max(pre.rfind("/"), pre.rfind("\\"))
    folder = pre[:cut + 1]
    if pre and cut >= 0 and _is_abs(pre):
        return folder + "?"
    parts = [x for x in folder.replace("\\", "/").split("/") if x not in ("", ".")]
    if named and len(parts) >= 2 and parts[0] == ".superlite" and parts[1] in ("briefs", "scratch") and ".." not in parts and not _is_abs(pre) and "/" not in v[v.index(_UNK) + 1:].replace("\\", "/"):  # a brief or scratch file whose name is the only unknown part (#1503)
        return folder + "?"
    return "?"


def _scan_close(code: str, i: int) -> int:  # index of the bracket closing the one at i (len(code) if none)
    depth, q, n = 0, "", len(code)
    while i < n:
        c = code[i]
        if q:
            if c == "\\":
                i += 1
            elif c == q:
                q = ""
        elif c in "'\"":
            q = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n


def _stmt_end(code: str, i: int, commas: bool = False) -> int:  # end of the statement or argument starting at i
    depth, q, n = 0, "", len(code)
    while i < n:
        c = code[i]
        if q:
            if c == "\\":
                i += 1
            elif c == q:
                q = ""
        elif c in "'\"":
            q = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                return i
            depth -= 1
        elif depth == 0 and c in (";\n" if commas else ";\n,"):
            return i
        i += 1
    return n


_OSPATH = frozenset({"dirname", "abspath", "realpath", "normpath"})


def _parent(x: str) -> str:  # Path(x).parent, no file system; an unknown piece makes it unknown
    if _UNK in x:
        return _UNK
    d = posixpath.dirname(x.rstrip("/") or x)
    return d or "."


def _ospath(fn: str, x: str) -> str:  # os.path.dirname / abspath / realpath / normpath of a value, no file system
    if _UNK in x:
        return _UNK
    if fn == "dirname":
        return posixpath.dirname(x)
    if fn == "normpath":
        return posixpath.normpath(x)
    return posixpath.normpath(x) if _is_abs(x) else _UNK  # abspath, realpath: a relative value needs the process directory


def _join1(x: str, y: str) -> str:  # os.path.join / Path division of two literals
    if _UNK in x:  # what follows an unknown piece stays visible to _final; a wholly unknown value stays one
        return x if x == _UNK else x + "/" + y
    if _is_abs(y) or not x:  # an absolute part starts over
        return y
    return x + y if x.endswith("/") else x + "/" + y


class _Comp:  # a Python path expression: literals, f-strings, names, Path(...), os.path.join(...), `/`
    def __init__(self, s: str, names: dict[str, list[str]]) -> None:
        self.s, self.i, self.names, self.ctor = s, 0, names, False

    def ws(self) -> None:
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def top(self, atom_only: bool) -> list[str] | None:
        r = self.term() if atom_only else self.expr()
        self.ws()
        return r if r is not None and self.i == len(self.s) else None

    @staticmethod
    def _cap(vals: list[str]) -> list[str]:  # a name's values, or unknown when more than 64
        return list(vals) if len(vals) <= 64 else [_UNK]

    @staticmethod
    def _cross(left: list[str], right: list[str], f: Callable[[str, str], str]) -> list[str]:  # every pair joined by f, or unknown when more than 64 pairs
        if len(left) * len(right) > 64:
            return [_UNK]
        return [f(x, y) for x in left for y in right]

    def expr(self) -> list[str] | None:  # values of a sum: `prod` results joined by a string `+`
        left = self.prod()
        while left is not None:
            self.ws()
            if self.s[self.i:self.i + 1] == "+" and self.s[self.i + 1:self.i + 2] != "=":
                self.i += 1
                right = self.prod()
                if right is None:
                    return None
                left = self._cross(left, right, lambda x, y: (x + y if "/" in y or "\\" in y else x) if _UNK in x else x + y)  # plain concatenation, a suffix with a folder (either separator) stays visible to _final
            else:
                break
        return left

    def prod(self) -> list[str] | None:  # terms joined by `/` (`//` excluded); binds tighter than `+`
        left = self.term()
        while left is not None:
            self.ws()
            c = self.s[self.i:self.i + 1]
            if c == "/" and self.s[self.i:self.i + 2] != "//":
                self.i += 1
                right = self.term()
                if right is None:
                    return None
                left = self._cross(left, right, _join1)
            else:
                break
        return left

    def term(self) -> list[str] | None:  # an atom and its attribute, call and subscript tails
        self.ws()
        v = self.atom()
        while v is not None:
            c = self.s[self.i:self.i + 1]
            if c == ".":
                self.i += 1
                m = _IDENT.match(self.s, self.i)
                if not m:
                    return None
                self.i = m.end()
                if self.s[self.i:self.i + 1] == "(":
                    a = self.args()
                    if a is None:
                        return None
                    v = self._method(m.group(0), v, a)
                else:
                    v = [_parent(x) for x in v] if m.group(0) == "parent" else [_UNK]
            elif c == "[":
                self.i = min(_scan_close(self.s, self.i) + 1, len(self.s))
                v = [_UNK]
            else:
                break
        return v

    @staticmethod
    def _method(name: str, v: list[str], a: list[list[str]]) -> list[str]:  # the values after `.name(args)` on a Path value
        if name in ("resolve", "absolute"):  # an absolute value is its normalised path; a relative one stays as written
            return [posixpath.normpath(x) if _is_abs(x) and _UNK not in x else x for x in v]
        if name == "as_posix":
            return v
        if name == "with_name" and len(a) == 1:
            return _Comp._cross(v, a[0], lambda x, y: _join1(_parent(x), y))
        if name == "joinpath":
            for x in a:
                v = _Comp._cross(v, x, _join1)
            return v
        return [_UNK]

    def args(self) -> list[list[str]] | None:  # the positional arguments of the call at self.i (a `(`)
        self.i += 1
        out: list[list[str]] = []
        while True:
            self.ws()
            if self.s[self.i:self.i + 1] == ")":
                self.i += 1
                return out
            kw = re.match(r"[A-Za-z_]\w*\s*=(?!=)", self.s[self.i:self.i + 80])
            if kw:
                self.i += kw.end()
            v = self.expr()
            if v is None:
                return None
            if not kw:
                out.append(v)
            self.ws()
            if self.s[self.i:self.i + 1] == ",":
                self.i += 1
            elif self.s[self.i:self.i + 1] != ")":
                return None

    def atom(self) -> list[str] | None:
        s, i = self.s, self.i
        c = s[i:i + 1]
        if c == "(":
            self.i += 1
            v = self.expr()
            self.ws()
            if v is None or self.s[self.i:self.i + 1] != ")":  # a tuple or something else
                return None
            self.i += 1
            return v
        sm = _STR_OPEN.match(s, i)
        if sm:
            return self.string(sm)
        m = _IDENT.match(s, i)
        if not m:
            return None
        j = m.end()
        while True:  # a dotted name
            d = re.compile(r"\.[A-Za-z_]\w*").match(s, j)
            if not d:
                break
            j = d.end()
        name = s[i:j]
        self.i = j
        if s[j:j + 1] != "(":
            return self._cap(self.names[name]) if name in self.names else [_UNK]
        a0 = self.i
        args = self.args()
        if args is None:
            return None
        if name in ("tempfile.gettempdir", "tempfile.mkdtemp"):
            return self._temp(name, s[a0 + 1:self.i - 1])
        if name == "tempfile.TemporaryDirectory":  # its .name is the folder; the object itself is no path
            dn = _DOT_NAME.match(s, self.i)
            if not dn:
                return [_UNK]
            self.i = dn.end()
            return self._temp(name, s[a0 + 1:dn.start() - 1])
        last = name.rsplit(".", 1)[-1]
        if last in _PATH_CTORS or name in _JOINS:
            acc = args[0] if args else ["."]
            self.ctor = True
            for a in args[1:]:
                acc = self._cross(acc, a, _join1)
            return acc
        if name in ("str", "os.fspath", "fspath") and len(args) == 1:
            return args[0]
        if last in _OSPATH and name.rsplit(".", 1)[0] in ("os.path", "posixpath", "path", name) and len(args) == 1:
            return [_ospath(last, x) for x in args[0]]
        return [_UNK]

    @staticmethod
    def _temp(name: str, raw: str) -> list[str]:  # tempfile's root, or a fresh folder below it
        root = _TEMP[0]
        if root is None:
            return [_UNK]
        if name == "tempfile.gettempdir":
            return [root] if not raw.strip() else [_UNK]
        try:
            call = ast.parse("f(" + raw + ")", mode="eval").body
        except Exception:  # noqa: BLE001  any doubt is unknown
            return [_UNK]
        if not isinstance(call, ast.Call) or len(call.args) > 2:
            return [_UNK]
        vals = list(call.args) + [k.value for k in call.keywords if k.arg in ("prefix", "suffix")]
        extra = [k.value for k in call.keywords if k.arg in ("ignore_cleanup_errors", "delete") and name == "tempfile.TemporaryDirectory"]
        if len(vals) + len(extra) != len(call.args) + len(call.keywords) or not all(isinstance(v, ast.Constant) for v in extra):
            return [_UNK]
        for v in vals:
            if not (isinstance(v, ast.Constant) and isinstance(v.value, str)) or any(x in v.value for x in ("/", "\\", "..")):
                return [_UNK]
        return [root + "/?"]

    def string(self, sm: re.Match[str]) -> list[str] | None:  # a string or f-string literal
        s = self.s
        pre, q = sm.group(1).lower(), sm.group(2)
        j = sm.end()
        start = j
        while j < len(s) and not s.startswith(q, j):
            j += 2 if s[j] == "\\" else 1
        if j >= len(s):  # unterminated
            return None
        body = s[start:j]
        self.i = j + len(q)
        if "f" not in pre:
            return [body if "r" in pre else re.sub(r"\\(.)", r"\1", body, flags=re.S)]
        out = [""]
        k = 0
        while k < len(body):
            c = body[k]
            if c in "{}" and body[k + 1:k + 2] == c:
                piece, k = [c], k + 2
            elif c == "{":
                e = _scan_close(body, k)
                expr = body[k + 1:e].strip()
                piece = self._cap(self.names[expr]) if _IDENT.fullmatch(expr) and expr in self.names else [_UNK]
                k = e + 1
            else:
                m = re.compile(r"[^{}\\]+|\\.?", re.S).match(body, k)
                text = m.group(0) if m else c
                k += len(text) if m else 1
                piece = [text if "r" in pre else re.sub(r"\\(.)", r"\1", text, flags=re.S)]
            out = self._cross(out, piece, lambda x, y: x + y)
        return out


def _compose_raw(text: str, names: dict[str, list[str]], atom_only: bool = False) -> list[str] | None:
    """The values a Python path expression can take (an unknown piece is _UNK), None when it is not understood."""
    return _Comp(text.strip(), names).top(atom_only)


def _compose(text: str, names: dict[str, list[str]], atom_only: bool = False, named: bool = False) -> list[str] | None:
    """_compose_raw with each value finalised: "/tmp/s/?" for an unknown piece below an absolute prefix, else "?"."""
    r = _compose_raw(text, names, atom_only)
    return _uniq([_final(v, named) for v in r]) if r is not None else None


_DOT_NAME = re.compile(r"\.name(?![\w(])")
_TD_CALL = re.compile(r"tempfile\.TemporaryDirectory\(")
_WITH = re.compile(r"(?<![\w.])(?:async\s+)?with\s+")
_AUG = r"\s*(?:[-+*/%|&^@]|//|\*\*|<<|>>)?=(?!=)"


def _td_name_ok(code: str, n: str) -> bool:  # NAME.name stands only when NAME has one binding, every NAME.name is a read and every other use is .cleanup()
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    parent = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    stores = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.Global, ast.Nonlocal)) and n in node.names:
            return False
        if any(isinstance(getattr(node, f, None), str) and getattr(node, f) == n for f in ("name", "asname", "arg", "rest")):  # def, class, import-as, except, parameter, match capture
            return False
        if isinstance(node, ast.Attribute) and node.attr == "name" and isinstance(node.value, ast.Name) and node.value.id == n and not isinstance(node.ctx, ast.Load):
            return False
        if not (isinstance(node, ast.Name) and node.id == n):
            continue
        up = parent.get(id(node))
        if not isinstance(node.ctx, ast.Load):
            stores += 1
            if not (isinstance(up, ast.Assign) and len(up.targets) == 1 and up.targets[0] is node):
                return False
        elif not (isinstance(up, ast.Attribute) and up.value is node and up.attr in ("name", "cleanup")):
            return False
        elif up.attr == "cleanup" and not (isinstance(cp := parent.get(id(up)), ast.Call) and cp.func is up):
            return False
    return stores == 1


def _td_value(expr: str) -> list[str] | None:  # the folder of an expression that is exactly one tempfile.TemporaryDirectory(...) call, else None
    expr = expr.strip()
    m = _TD_CALL.match(expr)
    if not m or _scan_close(expr, m.end() - 1) != len(expr) - 1:
        return None
    return _Comp._temp("tempfile.TemporaryDirectory", expr[m.end():-1])


def _with_header(code: str, i: int) -> str:  # the text of a `with` header: up to the first `:` at bracket depth 0
    depth, q, j = 0, "", i
    while j < len(code):
        c = code[j]
        if q:
            if c == "\\":
                j += 1
            elif c == q:
                q = ""
        elif c in "'\"":
            q = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == ":" and depth <= 0:
            break
        j += 1
    return code[i:j]


def _split_top(text: str) -> list[str]:  # the top-level comma-separated parts
    out: list[str] = []
    q, depth = "", 0
    cur: list[str] = []
    i = 0
    while i < len(text):
        c = text[i]
        if q:
            if c == "\\":
                cur.append(c)
                i += 1
                c = text[i] if i < len(text) else ""
            elif c == q:
                q = ""
        elif c in "'\"":
            q = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            out.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    if "".join(cur).strip():
        out.append("".join(cur))
    return out


def _assigned(code: str, lang: str, scan: str | None = None,
              params: list[tuple[int, str, list[str] | None]] | None = None,
              part_out: dict[str, list[str]] | None = None) -> dict[str, list[str]]:  # name -> its literals; any other assignment drops it
    scan = code if scan is None else scan  # the text the events are found in (strings and comments masked)
    lits: dict[str, list[str]] = {}
    bad: set[str] = set()
    partial: dict[str, list[str]] = {}  # a name assigned a value with an unknown piece: the values, for a writer's file name only
    events: list[Any] = [(m.start(), _ASSIGN.match(code, m.start())) for m in _ASSIGN.finditer(scan)]  # found in scan, read in code
    events += [(m.start(), _FOR.match(code, m.start())) for m in _FOR.finditer(scan)] if lang == "py" else []
    tups = [(m.start(), m) for m in _TUP.finditer(scan)] if lang == "py" else []  # tuple unpacking at a statement start
    tup_ends = {t[1].end() for t in tups}
    events = [e for e in events if e[1] is not None and not (e[1].re is _ASSIGN and e[1].end() in tup_ends)]
    events += [(off, _TUP.match(code, off)) for off, _ in tups]  # found in scan, read in code
    events += [(off, (name, vals)) for off, name, vals in params or []]  # a helper's parameter, at its def line
    events += [(m.start(), (m.end(), None, None)) for m in _WITH.finditer(scan)] if lang == "py" else []  # a `with` header, read in code
    other: set[str] = set()  # names bound by something other than `NAME = tempfile.TemporaryDirectory()`
    if lang == "py":  # a walrus binds like `=`; an attribute store, an import and a text rebinding make the name unknown (#750)
        events += [(m.start(), _WALRUS.match(code, m.start())) for m in _WALRUS.finditer(scan)]
        for m in _ATTR_STORE.finditer(scan):
            bad.add(m.group(1))
        for m in _TEXT_STORE.finditer(code):
            bad.add(next(g for g in m.groups() if g))
        for m in _IMPORT.finditer(scan):
            bad.update(_IDENT.findall(m.group(1)))
            if "*" in m.group(1):  # any name may be bound
                return {}
    events.sort(key=lambda e: e[0])
    for _, m in events:
        known = {k: v for k, v in lits.items() if k not in bad and k not in partial}
        if isinstance(m, tuple) and len(m) == 3:  # a `with` header: `EXPR as NAME` items
            head = _with_header(code, m[0])
            if head.lstrip().startswith("("):
                items = [head]
            else:
                items = _split_top(head)
            for item in items:
                am = re.fullmatch(r"(.*)\s+as\s+([A-Za-z_]\w*)\s*", item, re.S) if not head.lstrip().startswith("(") else None
                if am is None:  # no `as`, a tuple target or a parenthesised header: every name after `as` is unknown
                    for t in re.findall(r"\bas\s*\(?\s*([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)", item):
                        bad.update(_IDENT.findall(t))
                        other.update(_IDENT.findall(t))
                    continue
                other.add(am.group(2))
                v = _td_value(am.group(1))
                if v is None or any(_UNK in x for x in v):
                    bad.add(am.group(2))
                else:
                    lits.setdefault(am.group(2), []).extend(x for x in v if x not in lits.get(am.group(2), []))
            continue
        if isinstance(m, tuple):  # a helper parameter: the literals of its calls, or unknown
            other.add(m[0])
            if m[1] is None:
                bad.add(m[0])
            else:
                lits.setdefault(m[0], []).extend(v for v in m[1] if v not in lits.get(m[0], []))
            continue
        if m.re is _TUP:  # a, b = x, y: each name takes its own value when the counts match, else all are unknown
            names = _IDENT.findall(m.group(1))
            other.update(names)
            parts = _split_top(code[m.end():_stmt_end(code, m.end(), True)])
            raws = [_compose_raw(x, known) for x in parts] if len(parts) == len(names) else []
            for n, r in zip(names, raws):
                if r is None or any(_UNK in v for v in r):
                    bad.add(n)
                else:
                    lits.setdefault(n, []).extend(v for v in r if v not in lits.get(n, []))
            bad.update(names[len(raws):])
            continue
        if m.re is _FOR:  # for NAME in (literal, ...): the name takes every value
            names = _IDENT.findall(m.group(1))
            other.update(names)
            vals = None
            if len(names) == 1 and _IDENT.fullmatch(m.group(1).strip()) and code[m.end():m.end() + 1] in ("[", "("):
                close = _scan_close(code, m.end())
                parts = _split_top(code[m.end() + 1:close])
                raws = [_compose_raw(x, known) for x in parts]
                if parts and all(r is not None and all(_UNK not in v for v in r) for r in raws):
                    vals = [v for r in raws if r is not None for v in r]
            if vals is None:
                bad.update(names)
            else:
                lits.setdefault(names[0], []).extend(v for v in vals if v not in lits.get(names[0], []))
            continue
        name = m.group(1)
        td = _td_value(code[m.end():_stmt_end(code, m.end())]) if lang == "py" and not m.group(2) else None  # NAME = tempfile.TemporaryDirectory(...)
        if td is not None and not any(_UNK in x for x in td):  # NAME.name is the folder; NAME itself is no path
            lits.setdefault(name + ".name", []).extend(x for x in td if x not in lits.get(name + ".name", []))
        else:
            other.add(name)
        pp = re.compile(r"(?:pathlib\.)?(?:Path|PurePath)\(").match(code, m.end()) if lang == "py" else None
        pm = _LIT.match(code, pp.end() if pp else m.end())
        vals = None
        if pm and not m.group(2):
            end = pm.end()
            if pp:  # Path('lit') then the closing parenthesis
                cm = re.compile(r"[ \t]*\)").match(code, end)
                end = cm.end() if cm else -1
            tail = code[end:].lstrip(" \t") if end >= 0 else "x"
            if not tail or tail[0] in ";\n,)":  # the statement ends here
                vals = [_unq(pm, lang)]  # type: ignore[list-item]
        pv = None
        if vals is None and lang == "py" and not m.group(2):  # a composition of literals and known names
            raw = _compose_raw(code[m.end():_stmt_end(code, m.end())], known)
            if raw is not None and all(_UNK not in v for v in raw):
                vals = raw
            elif raw is not None and name not in bad:  # a partly known value
                pv = raw
        if pv is not None:
            partial.setdefault(name, []).extend(v for v in pv if v not in partial.get(name, []))
        elif vals is None or None in vals:
            bad.add(name)
        else:
            lits.setdefault(name, []).extend(v for v in vals if v is not None and v not in lits.get(name, []))
    for k in [k for k in lits if k.endswith(".name")]:  # NAME.name holds only while NAME is bound once, never set and no setattr
        n = k[:-5]
        e = re.escape(n)
        uses = len(re.findall(r"(?<![\w.])" + e + r"(?!\w)", scan))  # every mention of the object
        plain = len(re.findall(r"(?<![\w.])" + e + r"(?:\s*=\s*tempfile\.TemporaryDirectory\(|\.name(?![\w(])|\.cleanup\()", scan))  # its binding, a read of .name, cleanup()
        if n in other or uses != plain or not _td_name_ok(code, n) or re.search(r"(?<![\w.])" + e + r"\.name(?:" + _AUG + r"|\s*(?:,[^\n()=]*)+=(?!=))|\bfor\s[^\n:]*(?<![\w.])" + e + r"\.name\b|\bas\s+" + e + r"\.name", scan) or re.search(r"\bsetattr\b", scan):
            del lits[k]
    if part_out is not None:
        part_out.update({k: v if _UNK in v else _uniq(lits.get(k, []) + v) for k, v in partial.items() if k not in bad})  # a writer judges every value the name may hold, literals bound before or after too; a wholly unknown one blocks alone
    return {k: v for k, v in lits.items() if k not in bad and k not in partial}


# A call's arguments are parsed from the literal code: (keyword or None, literal text or None when not literal).
Arg = tuple[str | None, str | None]
_ArgFn = Callable[[list[Arg], str], list[str]]


def _parse_args(code: str, pos: int, lang: str, bare: bool, named: bool = False) -> tuple[list[Arg], int]:
    n = len(code)
    i = pos
    while i < n and code[i] in " \t":
        i += 1
    paren = i < n and code[i] == "("
    if paren:
        i += 1
    elif not bare:
        return [], pos
    args: list[Arg] = []

    def at_end(j: int) -> bool:
        if j >= n:
            return True
        return code[j] == ")" if paren else code[j] in ";\n"

    while True:
        while i < n and (code[i] in " \t\r\n" if paren else code[i] in " \t"):
            i += 1
        if at_end(i):
            return args, min(i + 1, n)
        key = None
        m = re.match(r"([A-Za-z_]\w*)\s*(?:=(?!=)|:(?!:))\s*", code[i:i + 80])  # keyword argument
        if m and lang != "js":
            key, i = m.group(1), i + m.end()
        val: str | None = None
        start = i
        j = i
        pm = re.match(r"[rRbBuU]{0,2}(?=['\"])", code[i:i + 3]) if lang == "py" else None
        if pm:
            j = i + pm.end()
        if j < n and code[j] in "'\"`":
            q = code[j]
            k, buf = j + 1, []
            while k < n and code[k] != q:
                if code[k] == "\\" and k + 1 < n:
                    buf.append(code[k + 1])
                    k += 2
                else:
                    buf.append(code[k])
                    k += 1
            text = "".join(buf)
            k += 1
            e = k
            while e < n and code[e] in " \t":
                e += 1
            dyn = (q == "`" and "${" in text) or (q == '"' and lang == "php" and "$" in text) or (
                q == '"' and lang == "pl" and ("$" in text or "@" in text)) or (
                q == '"' and lang == "rb" and "#{" in text)
            if (e >= n or code[e] == "," or at_end(e)) and not dyn:
                val, i = text, k
        if val is None:  # not a literal: skip to the next top-level comma
            depth, q = 0, ""
            while i < n:
                c = code[i]
                if q:
                    if c == "\\":
                        i += 1
                    elif c == q:
                        q = ""
                elif c in "'\"`":
                    q = c
                elif c in "([{":
                    depth += 1
                elif c in ")]}":
                    if depth == 0:
                        break
                    depth -= 1
                elif depth == 0 and (c == "," or (not paren and c in ";\n")):
                    break
                i += 1
        if val is None and lang != "py" and _NAMES[0]:  # a bare name: the caller may resolve it to the literals it was assigned
            ident = code[start:i].strip()
            if ident in _NAMES[0]:
                val = _Name(ident)
                val.alts = _NAMES[0][ident]
        if val is None and lang == "py":  # a composition of literals and names: the path, or one with a `?` component
            alts = _compose(code[start:i], {**_NAMES[0], **_PARTS[0]} if named else _NAMES[0], named=named)
            if alts and len(alts) == 1:
                val = None if alts[0] == "?" else alts[0]
            elif alts:
                val = _Name(code[start:i].strip())
                val.alts = alts
        args.append((key, val))
        while i < n and code[i] in " \t":
            i += 1
        if i < n and code[i] == ",":
            i += 1
            continue
        return args, min(i + 1, n) if paren else i


def _pos(args: list[Arg]) -> list[str | None]:
    return [v for k, v in args if k is None]


def _t(v: str | None) -> str:
    return "?" if not v else v


def _a_arg(i: int) -> _ArgFn:
    def f(args: list[Arg], raw: str) -> list[str]:
        p = _pos(args)
        return [_t(p[i])] if i < len(p) else ["?"]
    return f


def _a_last(args: list[Arg], raw: str) -> list[str]:
    p = _pos(args)
    return [_t(p[-1])] if len(p) >= 2 else ["?"]


def _a_all(args: list[Arg], raw: str) -> list[str]:
    p = _pos(args)
    return [_t(v) for v in p] if p else ["?"]


def _a_open(pi: int, mi: int, pk: str = "file", mk: str = "mode") -> _ArgFn:
    def f(args: list[Arg], raw: str) -> list[str]:
        p = _pos(args)
        kw = {k: v for k, v in args if k}
        mode = p[mi] if mi < len(p) else kw.get(mk, "")
        path = p[pi] if pi < len(p) else kw.get(pk)
        if mode is None or any(c in mode for c in "wax+"):  # a mode that is not literal counts as a write
            return [_t(path)]
        return []
    return f


def _a_osopen(args: list[Arg], raw: str) -> list[str]:
    if re.search(r"O_WRONLY|O_RDWR|O_CREAT|O_APPEND|O_TRUNC", raw):
        return [_t((_pos(args) or [None])[0])]
    return []


# ---- a shell command inside interpreter code (os.system, subprocess, child_process, system, backticks)

_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "ash", "fish"})
_PSHELLS = frozenset({"powershell", "pwsh"})
_WRAP = frozenset({"env", "sudo", "doas", "nohup", "time", "command", "exec", "nice", "ionice", "stdbuf", "setsid",
                   "builtin", "timeout", "chroot", "unbuffer", "caffeinate"})
_FIND_W = frozenset({"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"})
_depth = [0]
_LIT = re.compile(r"""[ \t\r\n]*(?:[rRbBuU]{0,2}'((?:[^'\\]|\\.)*)'|[rRbBuU]{0,2}"((?:[^"\\]|\\.)*)"|`((?:[^`\\]|\\.)*)`)""",
                  re.S)


def _unq(m: re.Match[str], lang: str) -> str | None:  # a literal's text, None when it interpolates
    text: str = next(g for g in m.groups() if g is not None)
    q = m.group(0).lstrip(" \t\r\n").rstrip()[-1]
    if (q == "`" and "${" in text) or (q == '"' and lang in ("php", "pl") and ("$" in text or "@" in text)) or (
            q == '"' and lang == "rb" and "#{" in text):
        return None
    pre = m.group(0).lstrip(" \t\r\n")[:-len(text) - 2].lower() if q != "`" else ""  # the string prefix (r, b, u)
    if "r" in pre and lang == "py":  # a raw string keeps its backslashes
        return text
    return _decode_esc(text, lang, q, "b" in pre)


_ESC_COMMON = {"n": "\n", "t": "\t", "r": "\r", "f": "\f", "\\": "\\", '"': '"'}
_ESC_NUM = {  # the numeric escapes each language decodes (octal first; a bare \0 only where the language has just that)
    "py": re.compile(r"[0-7]{1,3}|x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}"),
    "pyb": re.compile(r"[0-7]{1,3}|x[0-9A-Fa-f]{2}"),
    "js": re.compile(r"0(?![0-9])|x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|u\{[0-9A-Fa-f]{1,6}\}"),
    "rb": re.compile(r"[0-7]{1,3}|x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}"),
    "php": re.compile(r"[0-7]{1,3}|x[0-9A-Fa-f]{2}|u\{[0-9A-Fa-f]{1,6}\}"),
    "pl": re.compile(r"[0-7]{1,3}|x[0-9A-Fa-f]{2}"),
}
_ESC_TAB = {  # the letter and sign escapes each language decodes to a known character; any other alphanumeric escape is unknown
    "py": {**_ESC_COMMON, "'": "'", "a": "\a", "b": "\b", "v": "\v"},
    "pyb": {**_ESC_COMMON, "'": "'", "a": "\a", "b": "\b", "v": "\v"},
    "js": {**_ESC_COMMON, "'": "'", "b": "\b", "v": "\v", "`": "`"},
    "rb": {**_ESC_COMMON, "s": " ", "a": "\a", "b": "\b", "e": "\x1b", "v": "\v", "`": "`"},
    "php": {**_ESC_COMMON, "v": "\v", "e": "\x1b", "$": "$", "`": "`"},
    "pl": {**_ESC_COMMON, "a": "\a", "b": "\b", "e": "\x1b", "$": "$", "@": "@", "`": "`"},
}


def _decode_esc(text: str, lang: str, q: str, byt: bool = False) -> str | None:  # the value of a string literal's text: its escapes decoded (None: an escape that language does not decode to a known character)
    key = "pyb" if byt and lang == "py" else lang
    tab, num = _ESC_TAB.get(key, _ESC_TAB["py"]), _ESC_NUM.get(key, _ESC_NUM["py"])
    out: list[str] = []
    i = 0
    while i < len(text):
        c = text[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        e = text[i + 1] if i + 1 < len(text) else ""
        if lang in ("rb", "php", "pl") and q == "'":  # a single-quoted string reads only \\ and \'
            out.append(e if e in ("\\", "'") else "\\" + e)
            i += 2
            continue
        m = num.match(text, i + 1)
        if m:
            g = m.group(0)
            if g[0] == "u" and g[1:2] == "{":
                v = int(g[2:-1], 16)
            elif g[0] in "xuU":
                v = int(g[1:], 16)
            else:
                v = int(g, 8)
            if v > 0x10FFFF or (v > 255 and key != "py" and g[0] not in "uU"):
                return None
            out.append(chr(v))
            i = m.end()
        elif e in tab:
            out.append(tab[e])
            i += 2
        elif e == "\n" and lang in ("py", "js", "rb"):  # a line continuation
            i += 2
        elif e and not e.isalnum() and e != "\n":  # an escaped sign: python and php keep the backslash, the others drop it
            out.append(("\\" + e) if lang in ("py", "php") and e not in "$\"'\\" else e)
            i += 2
        else:  # a letter or digit this language does not decode (\a in JS, \u in PHP, \N{..}, \u in bytes)
            return None
    return "".join(out)


_WHY: list[str] = []  # the reasons the last targets() call recorded for a subprocess call it names "?" (#705)


def _why(reason: str) -> list[str]:  # record why a subprocess call is unknown; its "?" target
    if reason not in _WHY:
        _WHY.append(reason)
    return ["?"]


_ORIGIN: list[tuple[str, list[list[tuple[int, int, int]]]] | None] = [None]  # the code the guard received and the rewrites _unaliased made of it, as stages of (old start, old length, new length) (#1503)
_EDITS: list[list[tuple[int, int, int]]] = []  # the rewrite stages of the last _unaliased call
_LATE: list[tuple[int, str]] = []  # the script-line causes of the last targets() call, kept apart from the explicit _WHY causes: (offset in the code that holds the call, cause)


def _unedit(stages: list[list[tuple[int, int, int]]], pos: int) -> int:  # the offset in the code before the rewrites that an offset after them stands for
    for edits in reversed(stages):
        shift = 0
        for start, old, new in edits:
            at = start + shift
            if pos < at:
                break
            if pos < at + new:  # inside a rewritten word: its start
                pos, shift = at, at - start
                break
            shift += new - old
        pos -= shift
    return pos


def _line_at(code: str, pos: int) -> tuple[int, str]:  # the script line a call starts on and its number, counted and quoted in the code targets() received, before the guard's own rewrites (#1503)
    if _ORIGIN[0] is not None:
        code, pos = _ORIGIN[0][0], _unedit(_ORIGIN[0][1], pos)
    start = code.rfind("\n", 0, pos) + 1
    end = code.find("\n", pos)
    return code.count("\n", 0, pos) + 1, code[start:len(code) if end < 0 else end].strip()


def _line_cause(code: str, pos: int) -> str:  # the script line of a call, as the cause of its "?" (#1503)
    n, line = _line_at(code, pos)
    return f"script line {n}: " + (line[:80] + "..." if len(line) > 80 else line)


_EXTRACT = r"\.(?:extractall|extract)\s*\("
_SP_BARE = r"(?<![\w.])(?:subprocess\.)?(?:run|call|check_call|check_output|Popen|getoutput|getstatusoutput)\s*\("
_SITE: list[tuple[int, str] | None] = [None]  # (script line number, line) of the call that recorded the first _WHY cause of the last targets() call (#1811)


def _imported_module(code: str, pos: int) -> bool:  # the receiver before .extract is a plain name (or the full path of a module) an import binds and no other binding form of the code names (#1503)
    m = re.search(r"(?<![\w.)\]])([^\W\d]\w*(?:\.\w+)*)\s*$", code[max(0, pos - 200):pos])
    if m is None:  # a call or subscript receiver is an archive
        return False
    recv = m.group(1)  # the guard has spelled an alias out as its module path: both readings count
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # any doubt keeps the archive reading
        return False
    stands: dict[str, set[str]] = {}  # the modules each imported name stands for
    spelled: dict[str, set[str]] = {}  # the paths each imported name can be written as
    others: set[str] = set()  # the names another binding form names
    for x in ast.walk(tree):
        if isinstance(x, ast.Import):
            for a in x.names:
                bound = a.asname or a.name.split(".")[0]  # `import a.b` binds a
                stands.setdefault(bound, set()).add(a.name if a.asname else bound)
                spelled.setdefault(bound, set()).add(a.name)
        elif isinstance(x, ast.ImportFrom):
            pre = "." * x.level + (x.module or "")
            for a in x.names:
                full = pre + ("." if x.module else "") + a.name
                stands.setdefault(a.asname or a.name, set()).add(full)
                spelled.setdefault(a.asname or a.name, set()).add(full)
        elif isinstance(x, ast.Name) and not isinstance(x.ctx, ast.Load):
            others.add(x.id)
        elif isinstance(x, ast.arg):
            others.add(x.arg)
        elif isinstance(x, (ast.Global, ast.Nonlocal)):
            others.update(x.names)
        elif not isinstance(x, ast.alias):  # a def, class, except or match target
            others.update(v for v in (getattr(x, "name", None), getattr(x, "rest", None)) if isinstance(v, str))
    names = {b for b in stands if recv == b or recv in spelled[b]}
    return bool(names) and not any(len(stands[n]) > 1 or n in others for n in names) and recv.split(".")[0] not in others


_LINK: list[bool] = [False]  # did the last targets() call read code or shell text that makes a link (#883)


def makes_link() -> bool:  # True when the last targets() call read code or shell text that makes a link
    return _LINK[0]


_MADE: list[tuple[str, str, bool]] = []  # the links the last targets() call read: (source, destination, symbolic) (#1242)
_UNREAD: list[bool] = [False]  # a link the last targets() call flagged but could not read
_LINK_KEYS = {"py": ("src", "dst"), "php": ("target", "link")}  # the keyword names of a link function's source and destination


def links() -> list[tuple[str, str, bool]]:  # the links of the last targets() call, in call order; an unreadable one is ("?", "?", True)
    return list(dict.fromkeys(_MADE))  # two patterns may read one call


_COPIED: list[tuple[str, str, bool]] = []  # the Python moves and link-keeping copies the last targets() call read: (source, destination, into: a destination folder receives the source) (#1278)
_SHELLED: list[tuple[str, str, str]] = []  # the shell moves and link-keeping copies code ran: ("move" or "copy", source, destination) (#1286)
_FROM_CODE: list[int] = [0]  # above 0 while shell text or argv run from code is read (#1286)


def copies() -> list[tuple[str, str, bool]]:  # the moves and link-keeping copies of the last targets() call, in call order; more than _MOVED_CAP: one unread record
    found = list(dict.fromkeys(_COPIED))
    return [("?", "?", False)] if len(found) > _MOVED_CAP else found


def _move_links(start: int, d: str | None) -> None:  # the links from `start` on were made in folder d (None: unknown)
    for i in range(start, len(_MADE)):
        src, dst, sym = _MADE[i]
        if not sym or d is None:  # a relative symbolic source is read from the link's folder
            src = _in_dir(d, src)
        _MADE[i] = (src, _in_dir(d, dst), sym)


def _move_records(copy_start: int, start: int, d: str | None) -> None:  # the shell moves from those two starts on ran in folder d (None: unknown) (#1286)
    for i in range(copy_start, len(_COPIED)):
        a, b, into = _COPIED[i]
        _COPIED[i] = (_in_dir(d, a), _in_dir(d, b), into)
    for i in range(start, len(_SHELLED)):
        name, a, b = _SHELLED[i]
        _SHELLED[i] = (name, _in_dir(d, a), _in_dir(d, b))


def _argv_moves(c: str, w: list[str]) -> None:  # record a mv, or a cp/rsync that keeps links, that code runs: each source and the destination (#1286)
    if c not in ("mv", "cp", "rsync"):
        return
    opts, ops = guard_files._parse([c] + w[1:], c)
    if c != "mv":  # a move always keeps links
        long, short = (("--recursive", "--archive", "--no-dereference"), "rRaPd") if c == "cp" else (("--archive", "--links"), "al")
        if not any(k in long or (len(k) == 1 and k in short) for k, _ in opts):
            return
    dest = None if c == "rsync" else guard_files._val(opts, "t", "--target-directory")  # rsync -t keeps times
    if dest is None:  # the last operand is the destination
        if len(ops) < 2:
            return
        ops, dest = ops[:-1], ops[-1]
    name = "move" if c == "mv" else "copy"
    for src in ops:
        _SHELLED.append((name, src, dest))
        _COPIED.append((src, dest, True))


def _argv_links(c: str, w: list[str]) -> bool:  # record the links of ln, link or cp; True when it names any
    if c not in ("ln", "link", "cp"):
        return False
    words = ["cp" if c == "cp" else "ln"] + w[1:]  # `link A B` is `ln A B`
    sym = any(a in ("--symbolic", "--symbolic-link") or (a.startswith("-") and not a.startswith("--") and "s" in a) for a in w[1:])
    srcs = guard_files.link_sources(words)
    dests = guard_files.targets(words) if srcs else []
    made = [(s, d, sym) for s in srcs for d in dests]
    _MADE.extend(made)
    return bool(made)


def _call_link(name: str, lang: str, args: list[Arg], raw: str) -> None:  # record the link a call of a link function makes: (source, destination, ...)
    sym = "ymlink" in name or name.startswith("ln_s")  # symlink, ensureSymlink, createSymlink, FileUtils.ln_s*
    inner = raw.strip()
    inner = inner[1:-1] if inner.startswith("(") else inner
    splat = any(x.lstrip().startswith(("*", "...", "@")) for x in _split_top(inner))  # a splat or a list moves the positions
    for combo in _expand(args):
        p = _pos(combo)
        kw = {k: v for k, v in combo if k}
        ks, kd = _LINK_KEYS.get(lang, (None, None))
        src = _t(kw[ks] if ks in kw else (p[0] if p else None))
        dst = _t(kw[kd] if kd in kw else (p[1] if len(p) > 1 else None))
        if splat:
            src = dst = "?"
        if ("src_dir_fd" in kw or "relative" in kw or name == "ln_sr") and not _is_abs(src):  # read from another folder
            src = "?"
        if ("dir_fd" in kw or "dst_dir_fd" in kw) and not _is_abs(dst):
            dst = "?"
        _MADE.append((src, dst, sym))


def _path_link(name: str, lit: str | None, args: list[Arg]) -> None:  # Path.symlink_to, hardlink_to: the receiver is the link; link_to: the argument is
    p = _pos(args)
    other = _t(p[0] if p else dict(a for a in args if a[0]).get("target"))
    here = lit if lit is not None else "?"
    _MADE.append((here, other, False) if name == "link_to" else (other, here, name == "symlink_to"))


_PY_COPIES = frozenset(("copy", "copy2", "copyfile", "copytree"))  # they keep a symbolic link only when told, a hard link never
_PY_INTO = frozenset(("move", "copy", "copy2"))  # a destination folder receives the source under its own name
_MOVED_CAP = 256  # links moves may add in one code text; more: unreadable


def _third_arg(call: str) -> str | None:  # the text of the third top-level argument of a call's argument text "(a, b, c)", else None
    depth, cur = 0, ""
    parts: list[str] = []
    for ch in call[1:]:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth < 0:
                break
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts[2].strip() if len(parts) > 2 and parts[2].strip() else None


def _keeps_links(name: str, call: str) -> bool:  # does this copy call (its argument text) copy a symbolic link as a link?
    key, follows = ("symlinks", "False|0") if name == "copytree" else ("follow_symlinks", "True|1")
    kw = re.search(r"(?<![\w.])" + key + r"\s*=(?!=)\s*", call)
    if not kw:  # the defaults: copytree follows links, so do copy, copy2 and copyfile; a third positional argument of copytree is symlinks
        third = _third_arg(call) if name == "copytree" else None
        return third is not None and not re.match(r"\s*\w+\s*=(?!=)", third) and not re.fullmatch(r"(?:False|0)", third)
    return not re.match(r"(?:" + follows + r")\s*(?:[,)]|$)", call[kw.end():])


def _as_named(old: str, d: str) -> str:  # the absolute move source `old` as the relative link path `d` spells it: the longest of d, or of a folder of d, that old ends with (the shell's folder is not known here); else old (#1286)
    if not _is_abs(old) or _is_abs(d):
        return old
    parts, low = d.split("/"), old.lower()
    lead = next((i for i, p in enumerate(parts) if p not in ("", ".", "..")), len(parts))  # leading '..' and '.' parts name no folder of old
    heads = ("/".join(parts[:k]) for k in range(len(parts), lead, -1))
    return next((h for h in heads if low.endswith("/" + "/".join(parts[lead:len(h.split("/"))]).lower())), old)


def _globbed(made: list[tuple[str, str, bool]], a: str) -> list[str]:  # the shell move source `a`, and each link path or folder of one that it matches as a glob (#1286)
    if "*" not in a and "[" not in a:
        return [a]
    pat = posixpath.normpath(a.replace(os.sep, "/")).split("/")
    found = [a]  # a name may hold a bracket
    for _, dst, _ in made:
        d = posixpath.normpath(dst.replace(os.sep, "/"))
        parts = d.split("/")
        for k in range(1, len(parts) + 1):
            n = min(k, len(pat))
            tail = pat[len(pat) - n:]
            if k > len(pat) and (_is_abs(a) or not _is_abs(d)):  # only a relative glob names the end of a longer, absolute link path
                continue
            if k < len(pat) and (not _is_abs(a) or _is_abs(d) or all(not p.strip("*") for p in tail)):  # an absolute glob over a relative link must share more than bare stars
                continue
            if all(fnmatch.fnmatchcase(x.lower(), p.lower()) for x, p in zip(parts[k - n:k], tail)):
                found.append("/".join(parts[:k]))
    return _uniq(found)


def _renamed(made: list[tuple[str, str, bool]], name: str, a: str, b: str) -> list[tuple[str, str, bool]]:  # the links `made` again under their new names after `name` takes a to b
    copy = name in _PY_COPIES
    kept = [t for t in made if t[2] or not copy]
    if "?" in a or "?" in b:
        return [("?", b, sym) for _, _, sym in kept]
    old = posixpath.normpath(a.replace(os.sep, "/"))
    base = posixpath.basename(old)
    into = _join(b, base) if name in _PY_INTO and base not in ("", ".", "..") else None
    out: list[tuple[str, str, bool]] = []
    for src, dst, sym in kept:
        d = posixpath.normpath(dst.replace(os.sep, "/"))
        here = _as_named(old, d)
        if _is_abs(d) and not _is_abs(here):  # a relative source spelled with leading '..' or '.' parts still ends the absolute link path
            here = "/".join(here.split("/")[next((i for i, p in enumerate(here.split("/")) if p not in ("", ".", "..")), 0):])
        low, o = d.lower(), here.lower()  # a file system may ignore case, as the judge's alias keys do
        rel = not _is_abs(here) and _is_abs(d)
        folder = o.rstrip("/") + "/"
        if low == o or (rel and low.endswith("/" + o)):
            out.append((src, b, sym))
            if into is not None:
                out.append((src, into, sym))
        elif low.startswith(folder) or (rel and "/" + folder in low):  # a link below the folder
            cut = low.find("/" + folder) + 1 if not low.startswith(folder) else 0
            rest = d[cut + len(folder):]
            out.append((src, _join(b, rest), sym))
            if into is not None:
                out.append((src, _join(into, rest), sym))
    return out


def _py_moves(code: str, scan: str, first: int, at: list[int], lang: str, shelled: list[tuple[int, tuple[str, str, str]]]) -> None:  # a link this code made, then renamed, moved or copied as a link (by a Python call, or a shell move it runs: `shelled`, with the call's offset), is made again at its new name (#1263, #1286)
    if len(_MADE) == first:
        return
    calls: list[tuple[Any, ...]] = []  # (offset, name, the ( of a Python call, its Path receiver, the ends of a shell move)
    if lang == "py":
        calls = [(m.start(), m.group(1) or m.group(2), m.end() - 1, None, None) for m in re.finditer(_PY_MOVE, scan)]
        for m in re.finditer(r"\.\s*(rename|replace)\s*\(", scan):
            path = re.search(_PY_PATH, code[max(0, m.start() - 400):m.start()])
            if path:
                calls.append((m.start(), "Path." + m.group(1), m.end() - 1, path.group(2), None))
    calls.extend((pos, name, None, None, (a, b)) for pos, (name, a, b) in shelled)
    added = 0
    for pos, name, paren, recv, ends in sorted(calls, key=lambda c: c[0]):  # a later move sees an earlier one's names
        args: list[Arg] = []
        if ends is None:
            args, end = _parse_args(code, paren, "py", False)
            if name in _PY_COPIES and not _keeps_links(name, scan[paren:end]):
                continue
        links = list(zip(at, _MADE[first:]))
        made = list(dict.fromkeys(t for o, t in links if o < pos or (ends is not None and o == pos)))  # only links made before this call; one shell text makes and moves
        seen = {t for o, t in links if o <= pos}
        for combo in _expand(args) if ends is None else [args]:
            if ends is not None:
                a, b = ends
            elif recv is None:
                a, b = _py_ends(combo)
            else:  # Path(a).rename(b)
                p = _pos(combo)
                a, b = recv, _t(p[0] if p else dict(x for x in combo if x[0]).get("target"))
            sources = [a] if ends is None else _globbed(made, a)  # the shell expands a glob
            for t in [t for s in sources for t in _renamed(made, name, s, b)]:
                if t in seen:
                    continue
                if added >= _MOVED_CAP:
                    _UNREAD[0] = True
                    return
                seen.add(t)
                _MADE.append(t)
                at.append(pos)
                added += 1


def _py_copies(code: str, scan: str, mark: Callable[[int], None]) -> None:  # record each module call that moves, or copies with links kept; Path.rename and replace are recorded by _py_methods (#1278)
    for m in re.finditer(_PY_MOVE, scan):
        name, paren = m.group(1) or m.group(2), m.end() - 1
        args, end = _parse_args(code, paren, "py", False)
        if name in _PY_COPIES and not _keeps_links(name, scan[paren:end]):
            continue
        for combo in _expand(args):
            a, b = _py_ends(combo)
            if not _fresh_source(a, code[paren:end]):  # a file tempfile made holds no link
                _COPIED.append((a, b, name in _PY_INTO))
        mark(m.start())


def _py_links(code: str, scan: str, mark: Callable[[int], None]) -> None:  # record os.symlink / os.link calls; any other use of those names is unreadable
    read: set[int] = set()  # where the name of a read call ends
    for m in re.finditer(_PY_LINK_CALL, scan):
        args, end = _parse_args(code, m.end() - 1, "py", False)
        _call_link(m.group(1), "py", args, code[m.end() - 1:end])
        read.add(m.end(1))
        mark(m.start())
    if any(m.end() not in read for m in re.finditer(r"\bos\s*\.\s*(?:symlink|link)\b|\.\s*(?:symlink|link)\b(?=\s*\()", scan)):  # o.symlink(...), l = os.link; x.link as an attribute read is no link
        _UNREAD[0] = True
    imports = list(re.finditer(_PY_IMPORT + r"(?:\s+as\b)?", scan))
    inside = {m.start() + n.start() for m in imports for n in re.finditer(r"\b(?:symlink|link)\b", m.group(0))}
    names: set[str] = set()
    for m in imports:
        for n in re.finditer(r"\b(symlink|link)\b(\s+as\b)?", m.group(0)):
            if n.group(2):  # another name stands for it
                _UNREAD[0] = True
            else:
                names.add(n.group(1))
    for name in names:  # an imported name: every other use is a read call, and there is one
        uses = [m.end() for m in re.finditer(r"(?<![\w.])" + name + r"(?!\w)", scan) if m.start() not in inside]
        if not uses or any(u not in read for u in uses):
            _UNREAD[0] = True


def _unquoted(code: str, lang: str) -> str:  # JS or Ruby code with comments and strings blanked (same offsets)
    def blank(m: re.Match[str]) -> str:  # a string keeps its quotes
        t = m.group(0)
        if m.lastindex:
            return t
        q = t[0] if t[0] in "'\"`" else ""
        return q + re.sub(r"[^\n]", " ", t[len(q):len(t) - len(q)]) + q

    return re.sub(_TEXT[lang], blank, code)


def _js_refs(code: str) -> None:  # a link function passed on uncalled, or renamed, is an unread link
    scan = _unquoted(code, "js")
    spans = [m.span() for m in re.finditer(_JS_UNPACK, scan)]
    unread = False
    for m in re.finditer(_JS_REF, scan):
        key = re.match(r"\s*:", scan[m.end():])
        if any(a <= m.start() < b for a, b in spans):
            called = re.search(r"(?<![\w$])" + re.escape(m.group(0)) + r"\s*\(", scan)
            unread |= bool(key or re.match(r"\s+as\b", scan[m.end():])) or not called
        elif not (key and scan[:m.start()].rstrip().endswith(("{", ","))):  # `{ symlink: true }` is a key
            unread = True
    if unread:
        _LINK[0] = _UNREAD[0] = True


def _flag_unread(start: int) -> None:  # the links from `start` on with neither end read are unknown
    for i in range(start, len(_MADE)):
        if _MADE[i][:2] == ("?", "?"):
            _MADE[i] = ("?", "?", True)


def _rb_included(code: str, mark: Callable[[int], None]) -> None:  # after `include FileUtils`, bare ln / ln_s / symlink calls make links
    scan = _unquoted(code, "rb")
    inc = re.search(r"(?<![\w.:])include\b[ \t(]*(?:::)?FileUtils\b", scan)
    if inc is None:
        return
    for m in re.finditer(_RB_BARE, scan):
        if m.start() < inc.end() or re.search(r"\bdef\s+$", scan[:m.start()]):
            continue
        args, end = _parse_args(code, m.end(), "rb", True)
        start = len(_MADE)
        _call_link(m.group(0), "rb", args, code[m.end():end])
        _flag_unread(start)
        _LINK[0] = True
        mark(m.start())


def unresolved() -> str:  # the first explicit reason the last targets() call recorded for a "?", else the script line of the first code run that has one (its earliest call), "" when none
    return _WHY[0] if _WHY else _LATE[0][1] if _LATE else ""


def call_site() -> tuple[int, str] | None:  # (line number, line) of the call that recorded unresolved()'s explicit cause in the last targets() call, else None
    return _SITE[0]


_CODE: list[str | None] = [None]  # the Python code in hand, for the list names and sys.executable it reads (#780)
_SP_FUNCS = frozenset(("run", "call", "check_call", "check_output", "Popen", "getoutput", "getstatusoutput"))
_DYN_NAMES = frozenset(("globals", "locals", "vars", "exec", "eval", "setattr", "__import__", "compile", "getattr", "delattr"))


def _bound(tree: ast.AST) -> dict[str, int]:  # how often each name is bound anywhere in the code
    n: dict[str, int] = {}
    for x in ast.walk(tree):
        names: list[str] = []
        if isinstance(x, ast.Name) and not isinstance(x.ctx, ast.Load):
            names = [x.id]
        elif isinstance(x, ast.arg):
            names = [x.arg]
        elif isinstance(x, ast.alias):
            names = [(x.asname or x.name).split(".")[0]]
        elif isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = [x.name]
        elif isinstance(x, ast.ExceptHandler) and x.name:
            names = [x.name]
        elif isinstance(x, (ast.MatchAs, ast.MatchStar)) and x.name:
            names = [x.name]
        elif isinstance(x, ast.MatchMapping) and x.rest:
            names = [x.rest]
        elif isinstance(x, (ast.Global, ast.Nonlocal)):
            names = list(x.names)
        for i in names:
            n[i] = n.get(i, 0) + 1
    return n


def _sp_trust(tree: ast.AST, bound: dict[str, int]) -> set[str]:  # the names that stand for subprocess or one of its functions: bound once, by an import
    ok: set[str] = set()
    for x in ast.walk(tree):
        if isinstance(x, ast.Import):
            ok.update(a.name for a in x.names if a.name == "subprocess" and a.asname is None and bound.get("subprocess") == 1)
        elif isinstance(x, ast.ImportFrom) and x.module == "subprocess" and not x.level:
            ok.update(a.name for a in x.names if a.asname is None and a.name in _SP_FUNCS and bound.get(a.name) == 1)
    return ok


def _own_names(code: str) -> set[str]:  # in code that names no subprocess, the names it binds exactly once, by a module-level def, async def or class, and no other way: a bare call of one is no subprocess call (#1811)
    if any(w in code for w in ("subprocess", "importlib", "__import__")):  # a base, a default value or a string may run one with no call spelled out
        return set()
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # any doubt keeps the call a subprocess call
        return set()
    for x in ast.walk(tree):
        if isinstance(x, ast.Name) and x.id in _DYN_NAMES or isinstance(x, ast.Attribute) and x.attr in _DYN_NAMES:  # code that binds or runs names by text
            return set()
        if isinstance(x, ast.ImportFrom) and any(a.name == "*" for a in x.names):  # a star import may bind any name
            return set()
        if isinstance(x, ast.Attribute) and (x.attr in _REBIND_ATTRS or x.attr.startswith("__") and x.attr.endswith("__")):  # module objects rebind names by text
            return set()
        if isinstance(x, ast.Import) and any(a.name.split(".")[0] in _REBIND_MODS for a in x.names):
            return set()
        if isinstance(x, ast.ImportFrom) and (x.module or "").split(".")[0] in _REBIND_MODS:
            return set()
    top = [x.name for x in tree.body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not x.decorator_list]  # a decorator may return any function
    bound = _bound(tree)
    return {i for i in top if bound.get(i) == 1}


def _def_name_offsets(code: str) -> set[int] | None:  # where each def's name starts, however wide the space after def; None when the code does not parse (#1811)
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    starts = [0] + [m.end() for m in re.finditer(r"\r\n|\r|\n", code)]  # where each line starts, as the parser counts lines
    head = re.compile(r"(?:async(?:[ \t\f]|\\\r?\n|\\\r)+)?def(?:[ \t\f]|\\\r?\n|\\\r)+")
    out: set[int] = set()
    for x in ast.walk(tree):
        if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)):
            line = code[starts[x.lineno - 1]:starts[x.lineno] if x.lineno < len(starts) else len(code)]
            at = starts[x.lineno - 1] + len(line.encode()[:x.col_offset].decode(errors="ignore"))  # col_offset counts UTF-8 bytes
            m = head.match(code, at)
            if m is not None:
                out.add(m.end())
    return out


def _sp_call(x: ast.AST | None, trust: set[str]) -> bool:  # is x a call of a subprocess function?
    if not isinstance(x, ast.Call):
        return False
    f = x.func
    if isinstance(f, ast.Attribute):
        return isinstance(f.value, ast.Name) and f.value.id == "subprocess" and f.attr in _SP_FUNCS and "subprocess" in trust
    return isinstance(f, ast.Name) and f.id in _SP_FUNCS and f.id in trust


_REBIND_ATTRS = frozenset(("getattr", "setattr", "modules", "f_globals", "f_locals"))
_REBIND_MODS = frozenset(("__main__", "builtins", "inspect", "gc", "importlib", "ctypes"))


@functools.lru_cache(maxsize=32)
def _py_facts(code: str) -> tuple[dict[str, list[str]], bool]:  # (list names bound once to a literal list or tuple of strings, sys.executable readable) (#780)
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError):
        return {}, False
    parent: dict[int, ast.AST] = {}
    for x in ast.walk(tree):
        if isinstance(x, ast.Name) and x.id in _DYN_NAMES:  # code that binds or runs names by text: nothing is readable
            return {}, False
        if isinstance(x, ast.ImportFrom) and any(a.name == "*" for a in x.names):
            return {}, False
        if isinstance(x, ast.Attribute) and x.attr.startswith("__") and x.attr.endswith("__"):  # sys.__dict__[...] = ... rebinds by text
            return {}, False
        if isinstance(x, ast.Attribute) and (x.attr in _DYN_NAMES or x.attr in _REBIND_ATTRS):  # module objects rebind names by text
            return {}, False
        if isinstance(x, ast.Import) and any(a.name.split(".")[0] in _REBIND_MODS for a in x.names):
            return {}, False
        if isinstance(x, ast.ImportFrom) and (x.module or "").split(".")[0] in _REBIND_MODS:
            return {}, False
        for c in ast.iter_child_nodes(x):
            parent[id(c)] = x
    bound = _bound(tree)
    trust = _sp_trust(tree, bound)
    lists: dict[str, list[str]] = {}
    for x in ast.walk(tree):
        if (isinstance(x, ast.Assign) and len(x.targets) == 1 and isinstance(x.targets[0], ast.Name)
                and isinstance(x.value, (ast.List, ast.Tuple)) and bound.get(x.targets[0].id) == 1
                and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in x.value.elts)):
            lists[x.targets[0].id] = [e.value for e in x.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
    for x in ast.walk(tree):  # every other use is a subprocess call's first argument or a `*` splat in a list
        if isinstance(x, ast.Name) and x.id in lists and isinstance(x.ctx, ast.Load):
            p = parent.get(id(x))
            ok = (isinstance(p, ast.Starred) and isinstance(parent.get(id(p)), (ast.List, ast.Tuple))) or (
                isinstance(p, ast.Call) and _sp_call(p, trust) and p.args and p.args[0] is x)
            if not ok:
                del lists[x.id]
    for x in ast.walk(tree):  # an attribute name or a string equal to a list name may reach it through a module object
        if (isinstance(x, ast.Attribute) and x.attr in lists) or (isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value in lists):
            return {}, False
    sysok = False
    if bound.get("sys") == 1:
        sysok = any(isinstance(x, ast.Import) and any(a.name == "sys" and a.asname is None for a in x.names) for x in ast.walk(tree))
        sysok = sysok and not any(isinstance(x, ast.Attribute) and x.attr == "executable" and not isinstance(x.ctx, ast.Load)
                                  for x in ast.walk(tree))
    return lists, sysok


def _facts() -> tuple[dict[str, list[str]], bool]:  # _py_facts of the Python code in hand
    return _py_facts(_CODE[0]) if _CODE[0] is not None else ({}, False)


def _bare_list(raw: str) -> list[str] | None:  # the list a subprocess call's first argument names, when it is a readable list name
    m = re.match(r"\s*\(?\s*([A-Za-z_]\w*)\s*(?=[,)\n]|$)", raw)
    return _facts()[0].get(m.group(1)) if m else None


def _elem(part: str, lang: str) -> str | None:  # one argv element's literal value, None when it is not a literal
    if lang == "py" and part.strip() == "sys.executable" and _facts()[1]:
        return "python3"
    m = _LIT.match(part)
    if m and not part[m.end():].strip():
        return _unq(m, lang)
    if lang == "py":  # a name bound only to one literal, or a composition of literals (#705)
        r = _compose_raw(part.strip(), _NAMES[0])
        if r is not None and len(r) == 1 and _UNK not in r[0]:
            return r[0]
    return None


def _cmd_words(raw: str, lang: str) -> tuple[list[str], list[int]] | None:  # the command words and their kinds: 0 a literal, 1 one word that is not a literal ("?"), 2 any number of words; None when unreadable
    s = raw.lstrip(" \t\r\n")
    if s.startswith("("):
        s = s[1:]
    words: list[str] = []
    kinds: list[int] = []
    if lang == "py":  # a list name bound once stands for its list (#780)
        nm = re.match(r"([A-Za-z_]\w*)\s*(?=[,)\n]|$)", s)
        known = _facts()[0].get(nm.group(1)) if nm else None
        if nm and known is not None:
            words, kinds = list(known), [0] * len(known)
            s = s[nm.end():].lstrip(" \t")
            if s.startswith(","):
                s = s[1:]
            elif s and s[0] not in ");\n":
                return None
            return (words, kinds) if words else None  # the rest are options
    while True:
        s = s.lstrip(" \t\r\n")
        if not s or s[0] in ");":
            break
        if s[0] == "[":  # the argv list
            j = _scan_close(s, 0)
            if j >= len(s):
                return None
            parts = _split_top(s[1:j])
            if parts and not parts[-1].strip():  # a trailing comma
                parts.pop()
            for part in parts:
                p = part.strip()
                if not p:
                    return None
                if p.startswith("*") and lang == "py":  # a splat of a readable list is its words (#780)
                    inner = p[1:].strip()
                    flat = _facts()[0].get(inner) if re.fullmatch(r"[A-Za-z_]\w*", inner) else None
                    if flat is None and inner.startswith("[") and _scan_close(inner, 0) == len(inner) - 1:
                        sub = [q.strip() for q in _split_top(inner[1:-1])]
                        if sub and not sub[-1]:
                            sub.pop()
                        vals = [None if (not q or q.startswith("*")) else _elem(q, lang) for q in sub]
                        flat = None if any(x is None for x in vals) else [x for x in vals if x is not None]
                    if flat is not None:
                        words.extend(flat)
                        kinds.extend([0] * len(flat))
                        continue
                v = None if p.startswith("*") else _elem(p, lang)
                words.append("?" if v is None else v)
                kinds.append(2 if p.startswith("*") else int(v is None))  # an unpacked list: any number of words
            s = s[j + 1:].lstrip(" \t")
            if s.startswith("+"):  # the list + more words: any number of words
                words.append("?")
                kinds.append(2)
                break
            if s and s[0] not in ",);\n":  # the list is part of another expression (a slice, a method call)
                return None
        else:
            m = _LIT.match(s)
            nxt = s[m.end():].lstrip(" \t") if m else ""
            v = _unq(m, lang) if m and (not nxt or nxt[0] in ",);\n") else None
            if v is not None and m:
                words.append(v)
                kinds.append(0)
                s = s[m.end():]
            elif words and re.match(r"\{|\w+\s*(?:=(?!=)|:(?!:))|function\b|async\b|\(|\w+\s*=>|\)", s):  # options
                break
            elif not words:  # the program, or the shell string, is not a literal (#705)
                return ["?"], [1]
            else:
                return None
        s = s.lstrip(" \t")
        if s.startswith(","):
            s = s[1:]
        else:
            break
    return (words, kinds) if words else None


def _runs_code(c: str) -> bool:  # an interpreter whose inline code _eval_code reads
    return _PY.match(c) is not None or c in _NODE or c in ("ruby", "php", "perl")


def _known(w: str) -> bool:
    c = _cmd(w)
    return (c in guard_files.COMMANDS or c in COMMANDS or c in _SHELLS or c in _PSHELLS or c in ("find", "xargs", "eval")
            or _PY.match(c) is not None)


def _shell(text: str, cd: bool = True) -> list[str]:  # the paths shell text writes; cd: a later relative target after cd, pushd or popd is unknown (#750)
    out, moved = _shell1(text, False, cd)
    return out


def _is_cd(words: list[str]) -> bool:  # does the command change the shell's folder?
    k = 0
    while k < len(words) and (_cmd(words[k]) in ("command", "builtin", "{") or words[k] in guard_lex._CONTROL or re.match(r"[A-Za-z_]\w*=", words[k])):
        k += 1
    if k < len(words) and _cmd(words[k]) == "eval":  # eval text that holds a cd moves the folder
        n, nc, ns = len(_MADE), len(_COPIED), len(_SHELLED)
        moved = _shell1(" ".join(words[k + 1:]), False, True)[1]
        del (_MADE[n:], _COPIED[nc:], _SHELLED[ns:])  # _argv already recorded the eval text's links and moves
        return moved
    return k < len(words) and _cmd(words[k]) in ("cd", "pushd", "popd", "chdir")


def _shell1(text: str, moved: bool, cd: bool) -> tuple[list[str], bool]:  # (the paths, whether a folder change came before the end)
    out: list[str] = []

    def add(items: list[str]) -> None:
        for t in items:
            m = _in_dir(None, t) if moved else t
            if m == "?" and t != "?":
                _why("shell text changes folder (cd, pushd, popd)")
            out.append(m)

    for seg in guard_lex.split(text):
        words = ["?" if d else w for w, d in zip(seg.words, seg.dyn)]
        if words and seg.dyn[0]:  # a command that is not literal
            out.append("?")
        n, nc, ns = len(_MADE), len(_COPIED), len(_SHELLED)
        add(_argv(words))
        if moved:
            _move_links(n, None)
            _move_records(nc, ns, None)
        for r in seg.redirects:
            if r.op.startswith(("<<", "<")) and r.op != "<>":
                continue
            if r.op == ">&" and (r.target.isdigit() or r.target == "-"):  # an fd duplicate
                continue
            t = r.target
            if any(c in t for c in "$`") or t.startswith("~"):
                out.append("?")
            elif guard_files._real(t):
                add([t])
        for body in list(seg.bodies) + ([seg.subshell] if seg.subshell else []):
            sub, m2 = _shell1(body, moved, cd)
            out.extend(sub)
            moved = moved or m2  # a folder change inside ( ) or { } is not undone
        if cd and _is_cd(words):
            moved = True
    return _uniq(out), moved


def _argv(words: list[str]) -> list[str]:  # the paths one command (decoded words) writes
    while words and words[0] in guard_lex._CONTROL:  # a control word (then, do, !, ...) before the command word
        words = words[1:]
    if not words:
        return []
    k = 0
    if _cmd(words[0]) in _WRAP or re.match(r"[A-Za-z_]\w*=", words[0]):  # skip a wrapper and its options
        k = next((i for i in range(1, len(words)) if _known(words[i]) and not words[i].startswith("-")), len(words))
        if k == len(words):
            first = next((x for x in words[1:] if not x.startswith("-") and not re.match(r"[A-Za-z_]\w*=", x)), None)
            return ["?"] if first == "?" else []  # a wrapper whose program is not a literal (#705)
    w = words[k:]
    c = _cmd(w[0])
    if _FROM_CODE[0]:
        _argv_moves(c, w)
    maker = c in ("ln", "link") or (c in ("cp", "install", "rsync") and any(  # a link maker
            re.fullmatch(r"--(?:link(?:-dest.*|s)?|symbolic-link)|-[A-Za-z]*l[A-Za-z]*" + ("|-[A-Za-z]*s[A-Za-z]*|-[A-Za-z]*[rRaPd][A-Za-z]*|--(?:recursive|archive|no-dereference)" if c == "cp" else "|-[A-Za-z]*a[A-Za-z]*|--archive" if c == "rsync" else ""), a)
            for a in w[1:]))
    if maker:
        _LINK[0] = True
    if not _argv_links(c, w) and maker and not (c == "rsync" and any(a.startswith("--link-dest") for a in w[1:])):
        _UNREAD[0] = True
    if c == "xargs" or (c == "find" and any(a in _FIND_W or a == "?" for a in w)):  # find: a word that is not a literal may be an action (#705)
        return ["?"]
    if "?" in w[1:-1] and (c in _SHELLS or c in _PSHELLS or _runs_code(c)):  # such a word before the last may be -c and its code (#705)
        return ["?"]
    if c == "eval":
        return _shell(" ".join(w[1:]))
    if c in _SHELLS or c in _PSHELLS:
        for i, a in enumerate(w[1:], 1):
            if a.lower() in ("-c", "-command", "-lc", "-ec", "-ic", "-cl") and i + 1 < len(w):
                return _shell(w[i + 1])
        return []
    out: list[str] = []
    if c in guard_files.COMMANDS:
        out.extend(guard_files.targets(w))
    out.extend(_targets(w))
    return _uniq(out)


_SRC: list[str | None] = [None]  # the code in hand, any language (#750)
_CALL_FN: list[str] = [""]  # the function name of the call being read


def _a_sh(args: list[Arg], raw: str, lang: str = "py") -> list[str]:  # os.system, subprocess.run, ...
    whole = raw
    if lang == "php" and _CALL_FN[0] == "proc_open" and raw[:1] == "(":  # the command is its first argument; the others are descriptors and the folder
        raw = "(" + _split_top(raw[1:-1])[0] + ")"
    found = _cmd_words(raw, lang)
    if found is None or _depth[0] >= 4:
        if lang != "py" and _call_dir(args, lang, whole)[0]:
            return _why("subprocess folder option (cwd, chdir, proc_open cwd) is not followed")
        return ["?"]
    words, kinds = found
    if kinds[0]:  # the program, or the shell string, is not a literal (#705)
        return _why("subprocess program is not a string literal")
    k = next((i for i, x in enumerate(kinds) if x), -1)  # the first argument that is not a literal
    cause = f"subprocess argument {k + 1} is not a string literal"  # the program is argument 1
    if 2 in kinds:  # an unpacked list or a `+` tail: any words, -c CODE too
        return _why(cause)
    named, d = _call_dir(args, lang, whole)
    prev = _CALL_DIR[0]
    if named:
        _CALL_DIR[0] = None if prev is None or d is None else _join(prev, d)
    _depth[0] += 1
    _FROM_CODE[0] += 1
    made, copied, shelled = len(_MADE), len(_COPIED), len(_SHELLED)
    sh = _CALL_FN[0] in ("getoutput", "getstatusoutput") or any(
        v != "False" and v != "0" for v in re.findall(r"\bshell\s*=\s*(\w+)", raw))  # shell=True: words[0] is shell text
    try:
        out = _shell(words[0]) if len(words) == 1 or sh else _argv(words)
    finally:
        _depth[0] -= 1
        _FROM_CODE[0] -= 1
        _CALL_DIR[0] = prev
    if "?" in out and k >= 0:
        _why(cause)
    if named:
        _move_links(made, d)
        _move_records(copied, shelled, d)
        moved = [_in_dir(d, t) for t in out]
        if any(m == "?" and t != "?" for m, t in zip(moved, out)):
            _why("subprocess cwd= is not a string literal" if lang == "py" else "subprocess folder option (cwd, chdir, proc_open cwd) is not followed")
        out = _uniq(moved)
    return out


def _call_dir(args: list[Arg], lang: str, raw: str = "") -> tuple[bool, str | None]:  # does a call name a folder, and its folder (None: not followed) (#728, #750)
    if lang != "py":
        src = _SRC[0] or ""
        if lang == "js":  # a cwd option in the call or in any object of the code (process.cwd() is a read)
            hit = re.search(r"(?<![.\w$])cwd\s*(?::|(?=[,}]))|[\"'`]cwd[\"'`]|\bprocess\s*\.\s*chdir\b", raw + "\n" + src)
        elif lang in ("rb", "pl"):
            hit = re.search(r"\bchdir\b", raw + "\n" + src)
        elif lang == "php":  # proc_open's fourth argument, or chdir()
            parts = _split_top(raw[1:-1]) if _CALL_FN[0] == "proc_open" and raw[:1] == "(" else []
            hit = (len(parts) > 3 and parts[3].strip().lower() != "null") or re.search(r"\bchdir\s*\(", src)
        else:
            hit = None
        return (True, None) if hit else (False, "")
    for k, v in args:
        if k == "cwd":
            if not isinstance(v, str) or not v or _UNK in v or v.startswith("~"):
                return True, None
            return True, v
    return False, ""


def _in_dir(d: str | None, t: str) -> str:  # target t of a call that runs in folder d (None: unknown) (#728)
    if t == "?" or _is_abs(t) or t.startswith("~") or "$" in t or "`" in t:
        return t
    if d is None:
        return "?"
    r = _join(d, t)
    return _dirp(r) if t.endswith("/") else r  # an extraction folder keeps its slash


def _a_sh_rb(args: list[Arg], raw: str) -> list[str]:
    return _a_sh(args, raw, "rb")


def _a_sh_php(args: list[Arg], raw: str) -> list[str]:
    return _a_sh(args, raw, "php")


def _a_sh_pl(args: list[Arg], raw: str) -> list[str]:
    return _a_sh(args, raw, "pl")


def _a_sh_js(args: list[Arg], raw: str) -> list[str]:
    return _a_sh(args, raw, "js")


def _a_unknown(args: list[Arg], raw: str) -> list[str]:  # a call that runs a program the code names indirectly
    return ["?"]


def _a_tick(lang: str) -> _ArgFn:  # a backtick or %x command: its text is shell
    def f(args: list[Arg], raw: str) -> list[str]:
        text = raw[1:-1] if raw[:1] == "`" and raw[-1:] == "`" else raw
        if "#{" in text or "${" in text or "$(" in text and lang != "rb":
            return ["?"]
        if _depth[0] >= 4:
            return ["?"]
        _FROM_CODE[0] += 1
        try:
            return _shell(text)
        finally:
            _FROM_CODE[0] -= 1
    return f


def _a_perl_open(args: list[Arg], raw: str) -> list[str]:  # open(FH, '>f'), open(FH, '>', 'f')
    p = _pos(args)
    if len(p) >= 3:
        mode, path = p[1], p[2]
        if mode is None or any(c in mode for c in ">+|"):
            return [_t(path)] if mode is None or "|" not in mode else ["?"]
        return []
    if len(p) == 2:
        spec = p[1]
        if spec is None:
            return ["?"]
        spec = spec.strip()
        if "|" in spec:  # a pipe to or from a command
            return ["?"]
        if spec[:1] in (">", "+"):
            return [spec.lstrip(">+<& \t") or "?"]
        return []
    return ["?"] if p and None in p else []


_RENAMES = frozenset(("rename", "renames", "replace", "move"))  # the calls whose source is written too


def _temp_call(value: ast.AST, name: str) -> str:  # the name a call of `name` or `tempfile.name` relies on ("tempfile" or `name`), "" when the node is no such call
    if not isinstance(value, ast.Call):
        return ""
    f = value.func
    if isinstance(f, ast.Attribute):
        return "tempfile" if f.attr == name and isinstance(f.value, ast.Name) and f.value.id == "tempfile" else ""
    return name if isinstance(f, ast.Name) and f.id == name else ""


@functools.lru_cache(maxsize=8)  # one parse per code text, however many renames it holds
def _bindings(code: str) -> tuple[dict[str, int] | None, frozenset[str]]:  # (how often each name is a store target, None for unreadable code; the source texts a tempfile call made: a name bound once by mkstemp or mktemp, and `F.name` of a NamedTemporaryFile bound once) (#1276)
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # nothing is exempt
        return None, frozenset()
    stores: dict[str, int] = {}  # assignment, tuple, for, with-as, walrus targets
    others: set[str] = set()  # parameters, imports, definitions, except and match names
    temps: dict[str, str] = {}  # the name a tempfile call made -> the name that call relies on
    files: dict[str, str] = {}
    good: set[str] = set()  # names bound by `import tempfile` or `from tempfile import n`
    good_alias: set[int] = set()
    renamed: set[str] = set()  # the F of an `F.name = ...`
    for x in ast.walk(tree):
        if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):
            stores[x.id] = stores.get(x.id, 0) + 1
        elif isinstance(x, ast.Attribute) and x.attr == "name" and isinstance(x.ctx, ast.Store) and isinstance(x.value, ast.Name):
            renamed.add(x.value.id)
        elif isinstance(x, ast.arg):
            others.add(x.arg)
        elif isinstance(x, (ast.Import, ast.ImportFrom)):
            for a in x.names:
                if a.asname is None and ((isinstance(x, ast.Import) and a.name == "tempfile") or (isinstance(x, ast.ImportFrom) and x.module == "tempfile" and not x.level)):
                    good.add(a.name)
                    good_alias.add(id(a))
        elif isinstance(x, ast.alias):
            if id(x) in good_alias:
                continue
            others.add(x.asname or x.name.split(".")[0])
        elif isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)) or isinstance(x, (ast.MatchAs, ast.MatchStar)):
            others.add(x.name or "")
        elif isinstance(x, ast.MatchMapping):
            others.add(x.rest or "")
        if isinstance(x, ast.Assign) and len(x.targets) == 1:
            t, v = x.targets[0], x.value
            if isinstance(t, ast.Tuple) and len(t.elts) == 2 and isinstance(t.elts[0], ast.Name) and isinstance(t.elts[1], ast.Name) and _temp_call(v, "mkstemp"):  # fd, NAME = mkstemp(...)
                temps[t.elts[1].id] = _temp_call(v, "mkstemp")
            elif isinstance(t, ast.Name):  # NAME = mkstemp(...)[1], NAME = mktemp(...), F = NamedTemporaryFile(...)
                if _temp_call(v, "mktemp"):
                    temps[t.id] = _temp_call(v, "mktemp")
                elif isinstance(v, ast.Subscript) and _temp_call(v.value, "mkstemp") and isinstance(v.slice, ast.Constant) and v.slice.value == 1:
                    temps[t.id] = _temp_call(v.value, "mkstemp")
                elif _temp_call(v, "NamedTemporaryFile"):
                    files[t.id] = _temp_call(v, "NamedTemporaryFile")
        elif isinstance(x, ast.withitem) and isinstance(x.optional_vars, ast.Name) and _temp_call(x.context_expr, "NamedTemporaryFile"):
            files[x.optional_vars.id] = _temp_call(x.context_expr, "NamedTemporaryFile")
    once = lambda n: stores.get(n) == 1 and n not in others
    real = lambda n: n in good and n not in stores and n not in others  # the tempfile name is bound by its import and nothing else
    return stores, frozenset([n for n, r in temps.items() if once(n) and real(r)] + [n + ".name" for n, r in files.items() if once(n) and n not in renamed and real(r)])


def _fresh(code: str) -> frozenset[str]:  # the source texts of a rename that a tempfile call made
    return _bindings(code)[1]


def _a_py_dest(args: list[Arg], raw: str) -> list[str]:  # a copy or link writes its destination; a rename or move its source too: literal, partial, or `?` unless a tempfile made it (#1263, #1276)
    out = _a_arg(1)(args, raw)
    if _CALL_FN[0] in _RENAMES:
        src = _py_ends(args)[0]
        if not _fresh_source(src, raw):
            out = [src] + out
    return out


def _fresh_source(src: str, raw: str) -> bool:  # is the unreadable source src of the call with argument text raw one a tempfile call made?
    if "?" not in src:
        return False
    first = (_split_top(raw[1:-1])[0] if raw[:1] == "(" and _split_top(raw[1:-1]) else "").strip()
    first = re.sub(r"^(?:src|old)\s*=\s*", "", first)
    return re.sub(r"\s+", "", first) in _fresh(_SRC[0] or "")


def _py_ends(args: list[Arg]) -> tuple[str, str]:  # the source and destination of a rename, move or copy call
    p = _pos(args)
    kw = {k: v for k, v in args if k}
    src = p[0] if p else kw.get("src", kw.get("old"))
    dst = p[1] if len(p) > 1 else kw.get("dst", kw.get("new"))
    return _t(src), _t(dst)


_PY_OPEN = r"(?<![\w.])open\s*\("
_PYP = r"(?<![\w.])(?:(?:shutil|os|os\.path|pathlib)\.)?"
_NODE_FS = (r"(?:(?<![\w$.])|\b(?:fs|fsp|promises|fse|fsExtra)\.|"
            r"require\(\s*['\"](?:node:)?(?:fs|fs/promises|fs-extra)['\"]\s*\)\.)")
_PHP = r"(?<![\w$>:.])"
_RB_FU = r"(?<![\w.])(?:FileUtils|Fileutils)(?:\.|::)"

_CALLS: dict[str, list[tuple[str, Callable[..., Iterable[str]]]]] = {
    "py": [
        (_PY_OPEN, _a_open(0, 1)),
        (r"(?<![\w$])(?:\w+\.)*(?:ZipFile|TarFile)\s*\(", _a_open(0, 1)),
        (r"\bos\.open\s*\(", _a_osopen),
        (_PYP + r"(?:copy|copy2|copyfile|copytree|move|rename|renames|replace|link|symlink)\s*\(", _a_py_dest),
        (r"(?<![\w])(?:\w+\.)*(?:copyfile|copy2|copytree)\s*\(", _a_arg(1)),
        (_PYP + r"(?:remove|removedirs|unlink|rmdir|rmtree|truncate)\s*\(", _a_arg(0)),
        (r"(?<![\w.])(?:os\.)?(?:system|popen)\s*\(", _a_sh),
        (_SP_BARE,
         lambda a, r: _a_sh(a, r) if re.match(r"\s*\(?\s*(?:\[|[rRbBuU]{0,2}['\"])", r) or _bare_list(r) is not None else _why("subprocess program is not a string literal")),
        (r"\bsubprocess\.\w+\s*\(", _a_sh),
        (r"(?<![\w.])(?:os\.)?(?:exec[lv]p?e?|spawn[lv]p?e?)\s*\(|\bpty\.spawn\s*\(", _a_unknown),
        (r"(?<![\w.])(?:fileinput\.)?(?:input|FileInput)\s*\((?=[^)]*inplace\s*=\s*(?:True|1))", _a_arg(0)),
        (_EXTRACT, lambda a, r: [_t(_pos(a)[0])] if _pos(a) else ["./"]),
        (r"(?<![\w.])(?:shutil\.)?unpack_archive\s*\(", lambda a, r: [_t(_pos(a)[1])] if len(_pos(a)) > 1 else ["./"]),
        (r"(?<![\w])(?:\w+\.)*urlretrieve\s*\(", _a_arg(1)),
    ],
    "js": [
        (r"(?<![\w$])(?:writeFile|appendFile|createWriteStream)(?:Sync)?\s*\(", _a_arg(0)),
        (r"(?<![\w$])(?:copyFile)(?:Sync)?\s*\(", _a_arg(1)),
        (_NODE_FS + r"(?:cp|rename|link|symlink|ensureSymlink|ensureLink|createSymlink|createLink)(?:Sync)?\s*\(", _a_arg(1)),
        (_NODE_FS + r"(?:rm|rmdir|unlink|truncate)(?:Sync)?\s*\(", _a_arg(0)),
        (_NODE_FS + r"open(?:Sync)?\s*\(", _a_open(0, 1, "path", "flags")),
        (r"\bBun\.write\s*\(", _a_arg(0)),
        (r"(?<![\w$])(?:exec|execSync|execFile|execFileSync|spawn|spawnSync|fork)\s*\(", _a_sh_js),
        (r"\bBun\.(?:spawn|spawnSync)\s*\(", _a_sh_js),
        (r"\bBun\.\$`", _a_unknown),
    ],
    "rb": [
        (r"\b(?:File|IO)\.(?:write|binwrite)\b", _a_arg(0)),
        (r"\bFile\.(?:open|new)\b", _a_open(0, 1)),
        (r"\bFile\.(?:rename|symlink|link)\b", _a_arg(1)),
        (r"\bFile\.(?:delete|unlink)\b", _a_all),
        (r"\bIO\.copy_stream\b", _a_arg(1)),
        (_RB_FU + r"(?:cp|cp_r|copy|copy_file|copy_entry|mv|move|install|ln|ln_s|ln_sf|link|symlink)\b", _a_last),
        (_RB_FU + r"(?:rm|rm_f|rm_r|rm_rf|remove|remove_file|remove_dir|remove_entry|remove_entry_secure|rmtree|"
                  r"rmdir|touch)\b", _a_all),
        (r"(?<![\w.:])(?:system|exec|spawn)\b", _a_sh_rb),
        (r"\b(?:IO\.popen|Open3\.\w+|Kernel\.(?:system|exec|spawn))\b", _a_sh_rb),
    ],
    "php": [
        (_PHP + r"(?:file_put_contents|unlink|rmdir|touch)\s*\(", _a_arg(0)),
        (_PHP + r"(?:fopen)\s*\(", _a_open(0, 1)),
        (_PHP + r"new\s+SplFileObject\s*\(", _a_open(0, 1)),
        (_PHP + r"(?:copy|rename|symlink|link|move_uploaded_file)\s*\(", _a_arg(1)),
        (_PHP + r"(?:system|exec|shell_exec|passthru|popen|pcntl_exec)\s*\(", _a_sh_php),
        (_PHP + r"proc_open\s*\(", _a_sh_php),
    ],
    "pl": [
        (r"(?<![\w$@%>:])(?:unlink|rmdir)\b", _a_all),
        (r"(?<![\w$@%>:])(?:rename|symlink|link)\b", _a_last),
        (r"(?<![\w$@%>:])(?:copy|move|cp|mv)\b(?=\s*\()", _a_last),
        (r"(?<![\w$@%>:])(?:remove_tree|rmtree)\b", _a_all),
        (r"(?<![\w$@%>:])(?:write_file|write_text|append_file)\b", _a_arg(0)),
        (r"(?<![\w$@%>:])truncate\b", _a_arg(0)),
        (r"(?<![\w$@%>:])(?:sys)?open\b", _a_perl_open),
        (r"(?<![\w$@%>:])(?:system|exec)\b", _a_sh_pl),
        (r"\$\^I", _a_unknown),
    ],
}
_PY_IMPORT = r"\bimport\b(?:\s*\([^()]*|[^\n;]*)\b(?:symlink|link)\b"  # an import naming a link function, a parenthesised list over several lines too
_LINKS: dict[str, str] = {  # code that makes a link: a call of a link function (readlink, unlink, islink never match)
    "py": r"(?<![\w.])(?:os\.)?(?:symlink|link)\s*\(|\.\s*(?:symlink_to|hardlink_to|link_to)\s*\(|\.\s*(?:symlink|link)\b|" + _PY_IMPORT,
    "js": r"(?<![\w$])(?:link|symlink|ensureSymlink|ensureLink|createSymlink|createLink)(?:Sync)?\s*\(",
    "rb": r"\bFile\.(?:symlink|link)\b|" + _RB_FU + r"(?:cp_lr|ln\w*|link|symlink)\b",
    "php": _PHP + r"(?:symlink|link)\s*\(",
    "pl": r"(?<![\w$@%>:])(?:symlink|link)\b",
}
_PY_LINK_CALL = r"(?<![\w.])(?:os\.)?(symlink|link)\s*\("
_JS_NAMES = r"(?:symlink(?:Sync)?|linkSync|(?:ensure|create)(?:Symlink|Link)(?:Sync)?)(?![\w$])"  # link function names no plain data goes by
_JS_REF = (r"(?<![\w$])" + _JS_NAMES + r"(?!\s*\()|(?:(?<![\w$])(?:fs|fsp|fse|promises)|"  # one of them uncalled, or `link` of an fs module
           r"\brequire\s*\(\s*['\"](?:node:)?(?:fs|fs/promises|fs-extra)['\"]\s*\))\s*\.\s*link(?![\w$])(?!\s*\()")
_JS_UNPACK = r"\{[^{}]*\}(?=\s*=(?![=>]))|\bimport\s*\{[^{}]*\}"  # a destructuring pattern or an import list
_RB_BARE = r"(?<![\w.:$@])(?:ln_sf|ln_sr|ln_s|ln|symlink)(?![\w?!:])(?=\(|[ \t]+[\w'\":$@\[*])"  # a FileUtils link called after `include FileUtils`
_TEXT = {  # comments and strings; the string a require() names is kept
    "js": r"(\brequire\s*\(\s*(?:'[^'\n]*'|\"[^\"\n]*\"))|//[^\n]*|/\*[\s\S]*?\*/|'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"|`(?:\\.|[^`\\])*`",
    "rb": r"#[^\n]*|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"",
}
_PATH_LINKS = ("symlink_to", "hardlink_to", "link_to")
_PY_PATH = r"(?:Path|PurePath|PosixPath|WindowsPath)\(\s*(['\"])((?:(?!\1).)*)\1\s*\)\s*$"
_PY_MOVE = _PYP + r"(rename|renames|replace|move|copy)\s*\(|(?<![\w])(?:\w+\.)*(copyfile|copy2|copytree)\s*\("  # the calls that give a link a new name


def _receiver(code: str, pos: int, named: bool = False) -> list[str] | None:  # the values of the Path expression ending at pos
    """The longest single atom (a name, Path(...), (a / b)) ending right before the `.method` at pos, composed; a string
    literal is no Path, a receiver that is not understood is None."""
    j = pos
    while j > 0 and code[j - 1] in " \t\r\n":
        j -= 1
    for k in range(max(0, j - 300), j):
        c = code[k]
        if not (c == "(" or c.isalpha() or c == "_") or (k > 0 and (code[k - 1].isalnum() or code[k - 1] in "_.")):
            continue
        if _STR_OPEN.match(code, k):
            continue
        r = _compose_raw(code[k:j], {**_NAMES[0], **_PARTS[0]} if named else _NAMES[0], True)
        if r is not None:  # an object this knows nothing about (gzip, a call) keeps the module-function reading
            return None if all(v == _UNK for v in r) else _uniq([_final(v, named) for v in r])
    return None


def _str_name(code: str, pos: int) -> bool:  # is the receiver ending at pos a name bound only to str values?
    """`s = 'see X'; s.replace('X', 'Y')` is str.replace, no move: the bare name's every assignment is a single string
    literal, f-string, os.path.join(...) or str(...) term; a for loop, an augmented or any other binding keeps it a Path."""
    rm = re.search(r"(?<![\w.)\]])([A-Za-z_]\w*)\s*$", code[:pos])
    if not rm:
        return False
    name = rm.group(1)
    if re.search(r"(?<![\w.])for\s+[\w\s,()]*?\b" + name + r"\b[\w\s,()]*?\s+in\s", code):
        return False
    binds = [m for m in _ASSIGN.finditer(code) if m.group(1) == name]
    if not binds:
        return False
    for m in binds:
        rhs = code[m.end():_stmt_end(code, m.end())].strip()
        if m.group(2) or not (_STR_OPEN.match(rhs) or re.match(r"(?:os\.path\.join|os\.fspath|str)\s*\(", rhs)):
            return False
        if _compose_raw(rhs, {}, True) is None:  # more than one term: `'a' / p` is a Path
            return False
    return True


_PATH_CALL = r"(?:pathlib\.)?(?:Path|PurePath|PosixPath|WindowsPath)\s*\("
_LAST_NAME = re.compile(r"(?<![\w.)\]])([A-Za-z_]\w*)$")


@functools.lru_cache(maxsize=8)
def _assigns(code: str) -> dict[str, list[tuple[str | None, int]]]:  # each assigned name's (augmented operator, where the right side starts)
    found: dict[str, list[tuple[str | None, int]]] = {}
    for m in _ASSIGN.finditer(code):
        found.setdefault(m.group(1), []).append((m.group(2), m.end()))
    return found


def _path_arg(code: str, pos: int) -> str | None:  # when the receiver ending at pos is a Path(...) call, or a name bound once to one, the text of that call's arguments, else None (#1276)
    j = pos
    while j > 0 and code[j - 1] in " \t\r\n":
        j -= 1
    call = None
    nm = _LAST_NAME.search(code, max(0, j - 200), j)
    if nm:
        binds = _assigns(code).get(nm.group(1), [])
        stores = _bindings(code)[0]
        if len(binds) == 1 and not binds[0][0] and (stores is None or stores.get(nm.group(1)) == 1):
            call = code[binds[0][1]:_stmt_end(code, binds[0][1])].strip()
    elif code[j - 1:j] == ")":
        for m in reversed(list(re.finditer(r"(?<![\w.])" + _PATH_CALL, code[:j]))):
            if _scan_close(code, m.end() - 1) == j - 1:
                call = code[m.start():j]
                break
    m = re.match(_PATH_CALL, call or "")
    if call is None or not m or _scan_close(call, m.end() - 1) != len(call) - 1:
        return None
    return call[m.end():-1].strip()


def _py_methods(code: str, scan: str | None = None, mark: Callable[[int], None] = lambda pos: None, late: list[tuple[int, str]] | None = None) -> list[str]:
    scan = code if scan is None else scan
    out: list[str] = []
    for m in re.finditer(r"\.\s*(write_text|write_bytes|touch|unlink|open|rename|replace|symlink_to|hardlink_to|link_to)\s*\(", scan):
        name = m.group(1)
        seen, first_out, held = len(_WHY), len(out), len(_LATE)
        if re.search(r"\b(?:os|shutil)\s*$", code[max(0, m.start() - 12):m.start()]):  # a module function, matched by name
            if name in _PATH_LINKS:  # no module has one: not read
                _UNREAD[0] = True
            continue
        if name == "replace" and _str_name(code, m.start()):  # str.replace on a name bound to strings is no move
            continue
        lits: list[str | None] = [None]
        writes = name in ("write_text", "write_bytes", "open")  # a content writer: its file name may be unknown (#1503)
        recv = _receiver(code, m.start(), writes)
        if recv is not None:  # a Path, a name or a parenthesised composition: its values, `?` pieces included
            lits = list(recv)
        else:
            pm = re.search(_PY_PATH, code[max(0, m.start() - 400):m.start()])
            lits = [pm.group(2) if pm else None]
        args0, end = _parse_args(code, m.end() - 1, "py", False, name == "open")  # io.open('p', 'w') names its file here
        is_os = code[max(0, m.start() - 2):m.start()].endswith("os")
        moves = False  # a Path move: copies() reports it (#1278)
        if name in ("rename", "replace"):  # a Path source is written too: its values, `?` pieces kept; an unreadable Path(...) is `?` unless a tempfile made it (#1263, #1276)
            path = re.search(_PY_PATH, code[max(0, m.start() - 400):m.start()])
            if path and "?" not in path.group(2):
                out.append(path.group(2))
            pa = _path_arg(code, m.start())
            if not (pa is not None and re.sub(r"\s+", "", pa) in _fresh(code)):
                moves = path is not None or pa is not None or recv is not None
                if recv is not None:
                    out.extend(v for v in recv if v not in out)
                elif pa is not None:
                    lits = ["?"]
                    out.append("?")
        for lit in lits:
            for args in _expand(args0):
                out.extend(_py_method(name, lit, args, is_os))
                if moves:
                    p = _pos(args)
                    _COPIED.append((lit if lit is not None else "?", _t(p[0] if p else dict(x for x in args if x[0]).get("target")), False))
        inner = [(m.start(), c) for _, c in _LATE[held:]]  # the script lines of a nested code run stand at this call
        del _LATE[held:]
        if late is not None:
            late.extend(inner)
            if not inner and "?" in out[first_out:] and len(_WHY) == seen:  # a "?" no cause explains: name the script line
                late.append((m.start(), _line_cause(code, m.start())))
        mark(m.start())
    return out


def _py_method(name: str, lit: str | None, args: list[Arg], is_os: bool) -> list[str]:
    out: list[str] = []
    if name in _PATH_LINKS:
        _path_link(name, lit, args)
    if name in ("rename", "replace"):  # str.replace has no Path receiver: judged only on a literal Path
        if lit is not None:
            out.extend(_a_arg(0)(args, ""))
    elif name == "link_to":  # Path(src).link_to(target): the argument is the link
        out.extend(_a_arg(0)(args, ""))
    elif name == "open":
        if lit is not None:  # Path('p').open('w'): the mode comes first
            p = _pos(args)
            mode = p[0] if p else dict(a for a in args if a[0]).get("mode", "")
            if mode is None or any(c in mode for c in "wax+"):
                out.append(lit)
        else:  # io.open('p', 'w'), codecs.open, gzip.open, tarfile.open, x.open('w')
            if is_os:  # os.open
                pass  # handled by the os.open pattern
            else:
                p = _pos(args)
                if p and p[0] is not None and re.fullmatch(r"[rwaxbt+U]{1,4}(:\w+)?", p[0]):
                    if any(c in p[0] for c in "wax+"):
                        out.append("?")
                else:
                    out.extend(_a_open(0, 1)(args, ""))
    else:  # write_text, write_bytes, touch, unlink
        out.append(lit if lit is not None else "?")
    return out


def _expand(args: list[Arg]) -> list[list[Arg]]:  # a name assigned only literals stands for each
    combos: list[list[Arg]] = [args]
    for k, (key, v) in enumerate(args):
        if isinstance(v, _Name):
            wider: list[list[Arg]] = [c[:k] + [(key, lit)] + c[k + 1:] for c in combos for lit in v.alts]
            combos = wider[:64]
    return combos


_RUNS_TEXT = (
    re.compile(r"(?<![\w.])(?:exec|eval|compile|execfile|__import__|getattr|system|popen)\s*\("),
    re.compile(r"\b(?:builtins|__builtins__|runpy|importlib|subprocess|pty|pickle|marshal|ctypes)\b"),
    re.compile(r"\bos\s*\.\s*(?:system|popen|exec\w*|spawn\w*|posix_spawn\w*)\b"),
    re.compile(r"\b(?:import\s+code|from\s+code\s+import)\b"),
    re.compile(r"\bfrom\s+os\s+import\b(?:[^\n(]*|\s*\([^)]*)\b(?:system|popen|exec\w*|spawn\w*|posix_spawn\w*)\b"),
    re.compile(r"\.\s*(?:exec|eval|system|popen|execl\w*|execv\w*|spawn\w*|posix_spawn\w*)\s*\("),
    re.compile(r"\b(?:timeit|cProfile|profile|pdb|doctest|operator|globals|vars|locals|create_subprocess_\w+)\b"),
    re.compile(r"\bsys\s*\.\s*modules\b|\b(?:__dict__|__globals__|__subclasses__)\b"),
    re.compile(r"\bsys\s*\.\s*path\b|\b(?:chdir|imp|zipimport|pkgutil|site)\b"),
)  # code that can run text keeps its strings visible


def _fmask(code: str, a: int, b: int, chars: list[str]) -> bool:  # blank the literal text of the f-string code[a:b] (fields stay), False when it cannot be read
    lit = code[a:b]
    m = re.match(r"[A-Za-z]*('\'\'|\"\"\"|'|\")", lit)
    if not m or not lit.endswith(m.group(1)) or len(lit) < m.end() + len(m.group(1)):
        return False
    end = len(lit) - len(m.group(1))  # the closing quote
    blank: list[int] = []
    k = m.end()
    while k < end:
        c = lit[k]
        if c in "{}" and lit[k + 1:k + 2] == c and k + 1 < end:  # an escaped brace is text
            blank += [k, k + 1]
            k += 2
        elif c == "}":
            return False
        elif c == "{":  # a replacement field ends at its matching }
            depth, j = 0, k
            while j < end:
                ch = lit[j]
                if ch in "'\"":  # a quoted string inside the field is skipped whole
                    qq = ch * 3 if lit.startswith(ch * 3, j) else ch
                    j += len(qq)
                    while j < end and not lit.startswith(qq, j):
                        j += 2 if lit[j] == "\\" else 1
                    if j >= end:
                        return False
                    j += len(qq) - 1
                elif ch in "([{":
                    depth += 1
                elif ch in ")]}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j >= end or lit[j] != "}":
                return False
            k = j + 1
        else:
            blank.append(k)
            k += 1
    for k in blank:
        if chars[a + k] != "\n":
            chars[a + k] = " "
    return True


def _mask(code: str) -> str | None:  # code with plain string literals, f-string text and comments blanked (same offsets), None if unreadable
    starts: list[int] = [0]
    for line in code.split("\n"):
        starts.append(starts[-1] + len(line) + 1)
    chars = list(code)
    opens = tuple(t for t in (getattr(tokenize, "FSTRING_START", None), getattr(tokenize, "TSTRING_START", None)) if t is not None)
    closes = tuple(t for t in (getattr(tokenize, "FSTRING_END", None), getattr(tokenize, "TSTRING_END", None)) if t is not None)
    depth, begin = 0, 0
    try:
        for tok in tokenize.generate_tokens(io.StringIO(code).readline):
            a, b = starts[tok.start[0] - 1] + tok.start[1], starts[tok.end[0] - 1] + tok.end[1]
            if tok.type in opens:
                if depth == 0:
                    begin = a
                depth += 1
            elif tok.type in closes:
                depth -= 1
                if depth == 0:
                    _fmask(code, begin, b, chars)
            elif tok.type == tokenize.STRING and re.match(r"[A-Za-z]*[fFtT]", tok.string) and not opens:  # before 3.12
                _fmask(code, a, b, chars)
            elif tok.type == tokenize.COMMENT or (tok.type == tokenize.STRING and not re.match(r"[A-Za-z]*[fF]", tok.string)):
                for k in range(a, b):
                    if chars[k] != "\n":
                        chars[k] = " "
    except Exception:
        return None
    return "".join(chars)


def _params(code: str, known: dict[str, list[str]]) -> list[tuple[int, str, list[str] | None]]:
    """(offset of the def line, parameter, the literals of its calls or None) for each parameter of a plain module-level helper."""
    try:
        tree = ast.parse(code)
    except Exception:
        return []
    lines = code.split("\n")
    starts: list[int] = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    defs: dict[str, int] = {}
    uses: dict[str, int] = {}
    calls_of: dict[str, list[ast.Call]] = {}
    for n in ast.walk(tree):  # one pass over the tree
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs[n.name] = defs.get(n.name, 0) + 1
        elif isinstance(n, ast.Name):
            uses[n.id] = uses.get(n.id, 0) + 1
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            calls_of.setdefault(n.func.id, []).append(n)

    def seg(node: ast.expr) -> str | None:  # the node's source, cut by its line and column offsets
        if node.end_lineno is None or node.end_col_offset is None or "\r" in code or "\f" in code:
            return ast.get_source_segment(code, node)
        def at(row: int, col: int) -> int:  # columns are UTF-8 bytes
            return starts[row - 1] + len(lines[row - 1].encode()[:col].decode(errors="replace"))
        return code[at(node.lineno, node.col_offset):at(node.end_lineno, node.end_col_offset)]

    out: list[tuple[int, str, list[str] | None]] = []
    for fn in tree.body:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        a = fn.args
        if fn.decorator_list:  # a decorator may call the function with other arguments
            continue
        if a.vararg or a.kwarg or a.posonlyargs or a.kwonlyargs or defs.get(fn.name, 0) != 1:
            continue
        names = [x.arg for x in a.args]
        defaults = dict(zip(names[len(names) - len(a.defaults):], a.defaults))
        calls = calls_of.get(fn.name, [])
        plain = bool(calls) and uses.get(fn.name, 0) == len(calls)  # only direct calls use the name
        plain = plain and not any(isinstance(x, ast.Starred) for c in calls for x in c.args)
        plain = plain and all(k.arg in names for c in calls for k in c.keywords)  # no ** and no unknown keyword
        values: dict[str, list[str] | None] = {n: [] for n in names}
        for c in calls if plain else []:
            kw = {k.arg: k.value for k in c.keywords}
            for i, n in enumerate(names):
                node = c.args[i] if i < len(c.args) else kw.get(n, defaults.get(n))
                vals = None
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    vals = [node.value]
                elif node is not None:
                    text = seg(node)
                    r = _compose_raw(text, known) if text is not None else None
                    vals = r if r is not None and all(_UNK not in v for v in r) else None
                cur = values[n]
                if vals is None or cur is None:
                    values[n] = None
                else:
                    values[n] = _uniq(cur + vals)
        for n in names:
            v = values[n] if plain else None
            out.append((starts[fn.lineno - 1], n, None if v is None or len(v) > 64 else v))
    return out


def temp_root(text: str | None) -> str | None:  # tempfile's temp root, unless the command text names or sets it
    if text is None or _TEMP_NAMED.search(_TEMP_ENV.sub("", text)):
        return None
    import tempfile  # lazy: only Python code that may make a temp folder needs it; the import costs every hook call ~5 ms
    root = tempfile.gettempdir().replace("\\", "/")
    if len(root) > 1:
        root = root.rstrip("/")
    return root if root.startswith("/") and "\x00" not in root else None


_PLAIN_IMPORT = re.compile(r"(?m)(?:^|[;:])[ \t]*import[ \t]+([^\n;]*)")  # the modules a plain import statement names
_MODULE_AS = re.compile(r"\s*([\w.]+)\s+as\s+(\w+)\s*")
_FROM_IMPORT = re.compile(r"(?m)(?:^|[;:])[ \t]*from[ \t]+([^\W\d][\w.]*)[ \t]+import\b[ \t]*(?:\(([^()]*)\)|([^\n;(]*))")  # an absolute module and the names a from import takes
_FROM_NAME = re.compile(r"\s*(\w+)(?:\s+as\s+(\w+))?\s*")
_LITERAL_IMPORT = re.compile(r"""(?<![\w.])(__import__|(?:importlib\s*\.\s*)?import_module)\s*\(\s*[uUrR]?(['"])([^\W\d]\w*(?:\.\w+)*)\2\s*,?\s*\)""")  # a dynamic import with one literal argument
_DYN_IMPORT = re.compile(r"(?<!\w)(?<!\bdef )(?:__import__|import_module)\s*\(")  # a dynamic import call
_BUILTIN_IMPORT = re.compile(r"(?<![\w.])__import__\s*\(")
_ALIAS_CAP = 200  # the longest dotted name an alias may stand for


def _unaliased(code: str) -> tuple[str, bool]:  # Python code with a literal dynamic import written as its module and, before `.` or `(`, each alias written as what it names (`import M as X`, `from M import f as X`, `X = M.f`; also a call inside a string: code may run it), and whether one X names two targets; strings and comments otherwise stay (#1263, #1276)
    _EDITS.clear()  # the rewrites of this call only
    if "import" not in code:
        return code, False
    loaded: set[str] = set()  # the top names of the modules loaded by a literal dynamic import
    literal: list[tuple[int, int, int]] = []  # the dynamic imports written as their module: (offset, old length, new length)

    def module(m: re.Match[str]) -> str:  # __import__ gives the top package, import_module the module
        name: str = m.group(3).split(".")[0] if m.group(1) == "__import__" else m.group(3)
        loaded.add(name.split(".")[0])
        literal.append((m.start(), m.end() - m.start(), len(name)))
        return name

    code = _LITERAL_IMPORT.sub(module, code)
    _EDITS.append(literal)
    masked = _mask(code)
    scan = code if masked is None else masked  # the same offsets
    joined = scan.replace("\\\n", "  ")
    names: dict[str, str] = {}
    plain: set[str] = set()  # the names `import M` binds
    bound = set(loaded)  # every name an import binds
    clash = False
    for m in _PLAIN_IMPORT.finditer(joined):
        for part in m.group(1).split(","):
            found = _MODULE_AS.fullmatch(part)
            if not found:
                plain.add(part.strip().split(".")[0])
                continue
            bound.add(found.group(2))
            if found.group(1) != found.group(2):
                clash = clash or names.setdefault(found.group(2), found.group(1)) != found.group(1)
    for m in _FROM_IMPORT.finditer(joined):
        for part in (m.group(2) or m.group(3) or "").split(","):
            found = _FROM_NAME.fullmatch(part)
            if not found:
                continue
            bound.add(found.group(2) or found.group(1))
            if found.group(2):
                full = m.group(1) + "." + found.group(1)
                clash = clash or names.setdefault(found.group(2), full) != full
    bound |= plain
    for name, head, rest in _rebindings(code) if bound else []:
        if head not in bound and head not in names:
            continue
        full = names.get(head, head) + rest  # chains resolve in source order
        if full == name:
            continue
        if len(full) > _ALIAS_CAP:  # each link of a chain makes the target longer, and every use is written out: unknown
            return code, True
        clash = clash or name in plain or names.setdefault(name, full) != full
    if not names:
        return code, clash
    hits = {m.start(): m for m in re.finditer(r"(?<![\w.])[^\W\d]\w*(?=\s*(?:\.\s*\w+\s*)?\()", code) if m.group(0) in names}  # a call in a string
    hits.update((m.start(), m) for m in re.finditer(r"(?<![\w.])[^\W\d]\w*(?=\s*[.(])", scan) if m.group(0) in names)
    out: list[str] = []
    last = 0
    spelled: list[tuple[int, int, int]] = []  # the aliases written out: (offset, old length, new length)
    for at in sorted(hits):
        m = hits[at]
        if re.search(r"\b(?:def|class)[ \t]+\Z", code[max(0, at - 16):at]):  # a definition binds the name
            continue
        out += [code[last:m.start()], names[m.group(0)]]  # in all
        spelled.append((m.start(), m.end() - m.start(), len(names[m.group(0)])))
        last = m.end()
    _EDITS.append(spelled)
    return "".join(out) + code[last:], clash


def _rebindings(code: str) -> list[tuple[str, str, str]]:  # (name, head, dotted rest) of each statement `name = head.rest`, in source order (#1276)
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    found: list[tuple[int, int, str, str, str]] = []
    for x in ast.walk(tree):
        if not (isinstance(x, ast.Assign) and len(x.targets) == 1 and isinstance(x.targets[0], ast.Name)):
            continue
        value, rest = x.value, []
        while isinstance(value, ast.Attribute) and len(rest) < 16:
            rest.append("." + value.attr)
            value = value.value
        if isinstance(value, ast.Name):
            found.append((x.lineno, x.col_offset, x.targets[0].id, value.id, "".join(reversed(rest))))
    return [f[2:] for f in sorted(found)]


def _code(code: str, lang: str, root: str | None = None, file: str | None = None) -> list[str]:
    loads = False  # code calling __import__ runs text and rebinds names, also once its literal calls are rewritten
    source = code
    stages: list[list[tuple[int, int, int]]] = []  # the rewrites _unaliased made of the code
    if lang == "py":  # `o.remove` after `import os as o` is read as `os.remove`
        loads = "__import__" in code and _BUILTIN_IMPORT.search(_mask(code) or code) is not None
        code, clash = _unaliased(code)
        stages = list(_EDITS)  # a nested code run rewrites _EDITS again
        if clash:  # one name for two targets: which one a call reaches is unknown
            return ["?"]
    prev, prev_t, prev_c, prev_s, prev_p, prev_o = _NAMES[0], _TEMP[0], _CODE[0], _SRC[0], _PARTS[0], _ORIGIN[0]
    _ORIGIN[0] = (source, stages)
    _SRC[0] = code
    _TEMP[0] = root
    _CODE[0] = (source if loads else code) if lang == "py" else None
    scan = code
    data = False  # strings are data, so no code can reach a helper by its name as text
    unread = False  # a dynamic import of a module the guard cannot read
    if lang == "py":  # strings and comments are data unless the code can run text
        masked = _mask(code)
        unread = _DYN_IMPORT.search(code if masked is None else masked) is not None
        if masked is not None and not loads and not any(r.search(masked) for r in _RUNS_TEXT):
            scan, data = masked, True
    _PARTS[0] = {}
    _NAMES[0] = _assigned(code, lang, scan, part_out=_PARTS[0])
    try:
        if lang == "py" and data:
            params = _params(code, _NAMES[0])
            if params:
                _PARTS[0] = {}
                _NAMES[0] = _assigned(code, lang, scan, params, _PARTS[0])
        if lang == "py" and file is not None and not re.search(r"(?<![\w.])__file__\s*(?:[-+*/%|&^@]|//|\*\*|<<|>>)?=(?!=)|\bfor\s+__file__\b|\bas\s+__file__\b", code):
            _NAMES[0] = {**_NAMES[0], "__file__": [file]}
        out = _code1(code, lang, scan)
        return _uniq(out + _why("dynamic import of a module the guard cannot read")) if unread else out
    finally:
        _NAMES[0], _TEMP[0], _CODE[0], _SRC[0], _PARTS[0], _ORIGIN[0] = prev, prev_t, prev_c, prev_s, prev_p, prev_o


def _code1(code: str, lang: str, scan: str | None = None) -> list[str]:
    scan = code if scan is None else scan
    out: list[str] = []
    first = len(_MADE)
    at: list[int] = []  # the call's offset of each link this code adds
    first_copy = len(_COPIED)
    copy_at: list[int] = []  # the call's offset of each copy this code adds
    late: list[tuple[int, str]] = []  # the script-line causes of a "?" no other cause explains (#1503)
    base = len(_LATE)  # the script lines a nested run adds start here
    first_shell = len(_SHELLED)
    shell_at: list[int] = []  # the call's offset of each shell move this code runs

    def mark(pos: int) -> None:
        shell_at.extend([pos] * (len(_SHELLED) - first_shell - len(shell_at)))
        at.extend([pos] * (len(_MADE) - first - len(at)))
        copy_at.extend([pos] * (len(_COPIED) - first_copy - len(copy_at)))

    if lang in _LINKS and re.search(_LINKS[lang], scan):
        _LINK[0] = True
        if lang == "py":  # Path methods are read by _py_methods
            _py_links(code, scan, mark)
        else:  # every match is a call of a link function
            for m in re.finditer(_LINKS[lang], scan):
                pos = m.end() - 1 if code[m.end() - 1] == "(" else m.end()
                args, end = _parse_args(code, pos, lang, lang in ("rb", "pl"))
                name, start = re.findall(r"[A-Za-z_]\w*", m.group(0))[-1], len(_MADE)
                _call_link(name, lang, args, code[pos:end])
                if name == "cp_lr":
                    _flag_unread(start)
                mark(m.start())
    if lang == "js":
        _js_refs(code)
    if lang == "rb":
        _rb_included(code, mark)
    if lang == "py" and any(re.search(r"\bsymlinks\s*=\s*(?!False\b)", scan[m.end():m.end() + 400])
                            for m in re.finditer(r"(?<![\w])(?:\w+\.)*copytree\s*\(", scan)):
        _LINK[0] = True
    own: set[str] | None = None  # the names a bare call of which is no subprocess call, read at the first bare call (#1811)
    defs: list[set[int] | None] = []  # where each def's name starts, read at the first bare call: None when the code does not parse (#1811)
    for pat, action in _CALLS[lang]:
        for m in re.finditer(pat, scan):
            if pat == _SP_BARE and not m.group(0).startswith("subprocess."):
                if not defs:
                    defs.append(_def_name_offsets(code))
                if m.start() in defs[0] if defs[0] is not None else re.search(r"\bdef[ \t]+\Z", scan[max(0, m.start() - 64):m.start()]):  # a def statement is no call
                    continue
                own = _own_names(code) if own is None else own
                if m.group(0).split("(")[0].strip() in own:
                    continue
            if pat == _EXTRACT and lang == "py" and _imported_module(code, m.start()):  # an imported module's extract() is no archive call
                continue
            pos = m.end() - 1 if code[m.end() - 1] == "(" else m.end()  # the opening ( is part of the argument list
            args, end = _parse_args(code, pos, lang, lang in ("rb", "pl"), pat in (_PY_OPEN, r"\bos\.open\s*\("))
            _CALL_FN[0] = re.sub(r"\W.*", "", m.group(0).split(".")[-1])
            seen, first_out, held = len(_WHY), len(out), len(_LATE)
            for c in _expand(args):
                out.extend(action(c, code[pos:end]))
            if not seen and _WHY:  # the first cause: this call, over any call of a code run nested in it
                _SITE[0] = _line_at(code, m.start())
            inner = [(m.start(), c) for _, c in _LATE[held:]]  # the script lines of a nested code run stand at this call
            del _LATE[held:]
            late.extend(inner)
            if not inner and "?" in out[first_out:] and len(_WHY) == seen:  # a "?" no cause explains: name the script line, after the explained ones
                late.append((m.start(), _line_cause(code, m.start())))
            mark(m.start())  # a shell command's links
    if lang == "py":
        out.extend(_py_methods(code, scan, mark, late))
        _py_copies(code, scan, mark)
    if lang in ("rb", "php", "pl"):  # backticks and qx/%x run shell text
        for m in re.finditer(r"`((?:[^`\\]|\\.)*)`|(?:\bqx|%x)\s*([({\[/'\"])", code):
            if m.group(1) is not None:
                out.extend(_a_tick(lang)([], m.group(0)))
            else:  # qx(...) and %x(...): the text is not read, the target unknown
                out.append("?")
            mark(m.start())
    shelled = sorted(zip(shell_at, _SHELLED[first_shell:]), key=lambda x: x[0])  # call order
    _SHELLED[first_shell:] = [t for _, t in shelled]  # an outer code reads them in this order
    _py_moves(code, scan, first, at, lang, shelled)  # after every call's links are known
    _MADE[first:] = [t for _, t in sorted(zip(at, _MADE[first:]), key=lambda x: x[0])]  # call order
    _COPIED[first_copy:] = [t for _, t in sorted(zip(copy_at, _COPIED[first_copy:]), key=lambda x: x[0])]  # call order
    late.extend((len(code), c) for _, c in _LATE[base:])  # from a nested run no call above claimed
    del _LATE[base:]
    if late:  # only the first script line is kept, and it never masks an explicit cause
        _LATE.append(min(late, key=lambda x: x[0]))
    return _uniq(out)


def _eval_code(cmd: str, args: list[str]) -> tuple[str, str] | None:
    """The language and the code text of an interpreter's inline-code option, joined when given several times."""
    if _PY.match(cmd):
        lang, skipv, val = "py", {"-W", "-X", "-Q"}, lambda w: (
            re.fullmatch(r"-[BEIOSbdqsuvx]*c", w) is not None)
    elif cmd in _NODE:
        lang, skipv, val = "js", {"-r", "--require", "--import", "--loader", "--experimental-loader", "--input-type",
                                  "-C", "--conditions", "--env-file", "--env-file-if-exists", "--title", "--preload"}, (
            lambda w: w in ("-e", "-p", "--eval", "--print", "-pe", "-ep"))
    elif cmd == "ruby":
        lang, skipv, val = "rb", {"-r", "-I", "-C"}, lambda w: re.fullmatch(r"-[A-Za-z0-9]*e", w) is not None
    elif cmd == "php":
        lang, skipv, val = "php", {"-d", "-c", "-z"}, lambda w: w == "-r"
    elif cmd == "perl":  # -e and -E, also in a cluster (-pe, -lne); -i and -I take the cluster's rest
        lang, skipv, val = "pl", set(), lambda w: re.fullmatch(r"-[A-HJ-Za-hj-z0-9]*[eE]", w) is not None
    else:
        return None
    chunks: list[str] = []
    i = 0
    while i < len(args):
        w = args[i]
        if val(w):
            if i + 1 < len(args):
                chunks.append(args[i + 1])
            i += 2
            continue
        if lang == "py" and w.startswith("-c") and len(w) > 2:  # -cCODE
            chunks.append(w[2:])
        elif lang == "js" and re.match(r"--(eval|print)=", w):
            chunks.append(w.split("=", 1)[1])
        elif w in skipv:
            i += 2
            continue
        elif not w.startswith("-"):  # a script file or module: the rest are its arguments
            break
        i += 1
    return (lang, "\n".join(chunks)) if chunks else None


# ---------------------------------------------------------------- PowerShell cmdlets

_PS_PATHS = ("path", "literalpath", "filepath", "pspath", "destination", "name", "newname", "outfile")
_PS_SWITCH = frozenset({"force", "recurse", "append", "noclobber", "whatif", "confirm", "passthru", "nonewline",
                        "asbytestream", "container", "usetransaction", "verbose", "debug", "wildcard", "r", "f"})


def _ps(cmd: str, args: list[str]) -> list[str]:
    cmdexe = cmd in ("del", "erase", "rd", "copy", "move", "ren")  # cmd.exe style /q /s switches
    cmd = _PS_ALIAS.get(cmd, cmd)
    named: dict[str, list[str]] = {}
    pos: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if len(a) > 1 and a[0] == "-" and (a[1].isalpha()):  # a parameter
            name, sep, val = a[1:].partition(":")
            low = name.lower()
            cands = [p for p in _PS_PATHS if p.startswith(low)] if len(low) >= 2 else []
            key = low if low in _PS_PATHS else (cands[0] if len(cands) == 1 else low)
            if low == "destinationpath" or (len(low) >= 2 and "destination".startswith(low)):
                key = "destination"
            if sep:  # -Path:a
                named.setdefault(key, []).append(val)
            elif low in _PS_SWITCH:
                pass
            elif i + 1 < len(args):
                named.setdefault(key, []).append(args[i + 1])
                i += 1
        elif not (cmdexe and re.fullmatch(r"/[A-Za-z?](?::\S*)?", a)):
            pos.append(a)
        i += 1

    def split(vals: list[str]) -> list[str]:  # an array argument
        return [("?" if "$" in p else p) for v in vals for p in v.split(",") if p]

    if cmd == "expand-archive":  # the folder the archive is extracted into (default: the current one)
        return _uniq([_dirp(d) for d in split(named.get("destination", [])) or ["."]])
    if cmd == "invoke-webrequest":  # only -OutFile writes
        return _uniq(split(named.get("outfile", [])))
    xfer = cmd in ("copy-item", "move-item")
    srcs = named.get("path", []) + named.get("literalpath", []) + named.get("pspath", [])
    if cmd == "out-file":
        srcs = named.get("filepath", []) + srcs
    if cmd in ("tee-object", "export-csv", "export-clixml"):
        srcs = named.get("filepath", []) + srcs
    if cmd == "remove-item":  # every positional word is a path (cmd.exe's del a b too)
        srcs = srcs + pos
    elif not srcs and pos:
        srcs = [pos[0]]
    if xfer:
        dest = named.get("destination", []) or (pos[1:2] if len(pos) >= 2 and not named.get("path") else
                                                  pos[0:1] if named.get("path") and pos else [])
        return _uniq(split(dest) or ["."])
    paths = split(srcs)
    if cmd == "rename-item":  # the new name lands in the same folder
        nn = split(named.get("newname", []) or pos[1:2])
        paths = paths + [_join(os.path.dirname(p.replace("\\", "/")), n) if n != "?" and p != "?" else "?"
                         for p in paths for n in nn]
    if cmd == "new-item" and named.get("name"):  # -Path dir -Name f
        nm = split(named["name"])
        paths = [_join(p, n) for p in (paths or ["."]) for n in nm]
    return _uniq(paths)


# ---------------------------------------------------------------- entry point


def why(words: list[str], cwd: str | None = None, env: Mapping[str, str | None] | None = None, top: str | None = None,
        text: str | None = None) -> str:
    """The reason targets() names "?" for these words when it is git's, else "" (same arguments as targets)."""
    if not words or _cmd(words[0]) != "git":
        return ""
    reasons: list[str] = []
    found = _git(words, cwd, env, top, text, reasons)
    return reasons[-1] if "?" in found and reasons else ""


def targets(words: list[str], cwd: str | None = None, env: Mapping[str, str | None] | None = None, top: str | None = None,
            text: str | None = None, file: str | None = None) -> list[str]:
    """The paths one simple command writes. The optional context only sharpens git: cwd is the directory the shell sits
    in (an operand of `git checkout` counts as a path when it exists there; None: the process's), env the shell
    variables in force for the command (GIT_WORK_TREE; a None value is unknown), top the directory a `!` alias runs in
    (the project root), text the whole command line (a git config or git dir named anywhere makes the config unknown),
    file the path of the script whose text a Python `-c` argument is (`__file__`; None: unknown)."""
    _WHY.clear()  # the reasons of this call only (#705)
    _LATE.clear()
    _SITE[0] = None
    _LINK[0] = False
    _MADE.clear()
    _COPIED.clear()
    _SHELLED.clear()
    _UNREAD[0] = False
    out = _targets(words, cwd, env, top, text, file)
    if _UNREAD[0]:
        _MADE.append(("?", "?", True))
    return out


def _targets(words: list[str], cwd: str | None = None, env: Mapping[str, str | None] | None = None, top: str | None = None,
             text: str | None = None, file: str | None = None) -> list[str]:
    if not words:
        return []
    cmd = _cmd(words[0])
    args = words[1:]
    if cmd == "git":
        return _git(words, cwd, env, top, text)
    if cmd in _TARS:
        return _tar(args)
    if cmd == "unzip":
        return _unzip(args)
    if cmd in _SEVENZ:
        return _sevenz(args)
    if cmd == "cpio":
        return _cpio(args)
    if cmd == "pax":
        return _pax(args)
    if cmd in _PS_CMDLETS:
        return _ps(cmd, args)
    found = _eval_code(cmd, args)
    if found and "?" in found[1].split("\n"):  # inline code that is not a literal (#705)
        return ["?"]
    if found:
        return _code(found[1], found[0], temp_root(text), file)
    return []


def _subst_text(cmd: str, start: int, backtick: bool) -> str:
    """The text of a command substitution whose body begins at cmd[start]; "" when it never closes."""
    if backtick:
        i = start
        while i < len(cmd):
            if cmd[i] == "\\":
                i += 2
                continue
            if cmd[i] == "`":
                return cmd[start:i]
            i += 1
        return ""
    stack = ["p"]  # open contexts: "p" a paren, "d" a double quote
    i = start
    while i < len(cmd):
        c = cmd[i]
        if c == "\\":
            i += 2
            continue
        if stack[-1] != "d" and c == "'":  # a single-quoted run holds no syntax
            j = cmd.find("'", i + 1)
            if j < 0:
                return ""
            i = j + 1
            continue
        if c == '"':
            if stack[-1] == "d":
                stack.pop()
            else:
                stack.append("d")
        elif c == "(" and (stack[-1] != "d" or cmd[i - 1] == "$"):
            stack.append("p")
        elif c == ")" and stack[-1] == "p":
            stack.pop()
            if not stack:
                return cmd[start:i]
        i += 1
    return ""


def _capture_sources(cmd: str, name: str) -> list[str]:
    """The substitution texts NAME=$(...), NAME="$(...)", NAME=`...` and `for NAME in $(...)` assign to NAME."""
    n = re.escape(name)
    pats = (rf'(?<![\w$]){n}="?(\$\(|`)', rf'\bfor\s+{n}\s+in\s+"?(\$\(|`)')
    out = []
    for pat in pats:
        for m in re.finditer(pat, cmd):
            text = _subst_text(cmd, m.end(), m.group(1) == "`")
            if text:
                out.append(text)
    return out


def _sl_tool(text: str) -> str:
    """The sl tool a substitution text calls ("findings route" for the route subcommand), "" when it calls none."""
    words: list[str] = [w.strip("\"'") for w in _CAP_WORD.findall(text)]
    for i, w in enumerate(words[:-1]):
        if w != "sl" and not w.endswith("/sl") and w not in ("$SL", "${SL}"):
            continue
        tool = words[i + 1]
        if not re.fullmatch(r"[\w.-]+", tool):
            continue
        if tool == "findings" and i + 2 < len(words) and words[i + 2] == "route":
            return "findings route"
        return tool
    return ""


def capture_hint(cmd: str, word: str) -> str:
    """The no-capture hint when a variable `word` reads was captured from sl tool output in `cmd`, else ""."""
    try:
        names = [a or b for a, b in _VAR_READ.findall(word)]
        seen: set[str] = set()
        for _ in range(_CAPTURE_STEPS + 1):
            nxt = []
            for name in names:
                if name in seen:
                    continue
                seen.add(name)
                for text in _capture_sources(cmd, name):
                    tool = _sl_tool(text)
                    if tool == "run_tests":
                        return RUN_TESTS_CAPTURE_HINT
                    if tool == "findings route":
                        return ROUTE_CAPTURE_HINT
                    if tool:
                        return SL_CAPTURE_HINT.format(tool=tool)
                    nxt.extend(a or b for a, b in _VAR_READ.findall(text))
            names = nxt
    except Exception:  # any parse doubt: no hint
        return ""
    return ""
