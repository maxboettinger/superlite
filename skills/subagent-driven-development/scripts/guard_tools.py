"""Tools and interpreters: name the paths a simple command writes.

targets(words) takes the already-decoded words of one simple command (the lexer did the quoting) and returns the
paths it writes, as written: "." for a whole-tree discard (git reset --hard), "?" for a write whose target is not
literal, a directory with a trailing "/" for an extraction into it. COMMANDS holds the lower-case command names this
module reads (a path and ".exe" are stripped from the command word first).
"""

from __future__ import annotations  # O(1)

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

import guard_files
import guard_lex

_PY = re.compile(r"^(python|pypy|py)[\d.]*$")  # O(1)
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
_CAPTURE_STEPS = 4  # variable-to-variable hops capture_hint follows | O(1)
_VAR_READ = re.compile(r"\$(\w+)|\$\{(\w+)\}")  # O(1)
_CAP_WORD = re.compile(r"[^\s|;&()<>]+")  # O(1)


def _cmd(word: str) -> str:  # O(len(word))
    base: str = re.split(r"[/\\]", word)[-1].lower()  # O(len(word))
    return base[:-4] if base.endswith(".exe") else base  # O(1)


def _join(base: str, p: str) -> str:  # O(len(base) + len(p))
    """p below the directory base; base "" or "." leaves p alone."""
    if not base or base == "." or p == "?" or p.startswith("/") or re.match(r"^[A-Za-z]:[/\\]", p):  # O(1)
        return p  # O(1)
    if p in (".", "./", ""):  # O(1)
        return base  # O(1)
    while p.startswith("./"):  # O(len(p))
        p = p[2:]  # O(len(p))
    return base.rstrip("/") + "/" + p  # O(len(base) + len(p))


def _dirp(d: str) -> str:  # O(len(d))
    return d if d.endswith(("/", "\\")) else d + "/"  # O(len(d))


def _uniq(items: list[str]) -> list[str]:  # O(n)
    out: list[str] = []  # O(1)
    for i in items:  # O(n)
        if i not in out:  # O(n)
            out.append(i)  # O(1)
    return out  # O(1)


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


def _git_flag(args: list[str], short: str, long: str, sub: str) -> bool:  # O(len(args))
    """args hold --LONG (also shortened to a prefix) or -SHORT in a cluster, read up to the first value letter."""
    vals = _GIT_VALLETTERS.get(sub, "")  # O(1)
    for a in args:  # O(len(args))
        if a == "--":  # O(1)
            return False  # O(1)
        if a.startswith("--"):  # O(1)
            o = a[2:].split("=", 1)[0]  # O(len(a))
            if long and o and long.startswith(o):  # O(len(o))
                return True  # O(1)
        elif a.startswith("-") and short:  # O(1)
            for ch in a[1:]:  # O(len(a))
                if ch == short:  # O(1)
                    return True  # O(1)
                if ch in vals:  # O(1)
                    break  # O(1)
    return False  # O(1)


_GIT_OUT = frozenset({"diff", "log", "show", "format-patch", "archive", "diff-tree", "diff-index", "diff-files",
                      "range-diff", "whatchanged", "show-branch"})


def _git_out(sub: str, args: list[str], base: str) -> list[str]:  # O(len(args))
    """--output=FILE (also shortened), format-patch -o DIR, archive -o FILE: the file or folder written."""
    out: list[str] = []  # O(1)
    names = ("output", "output-directory") if sub == "format-patch" else ("output",)  # O(1)
    i = 0  # O(1)
    while i < len(args):  # O(len(args))
        a = args[i]  # O(1)
        i += 1  # O(1)
        if a == "--":  # O(1)
            break  # O(1)
        v = None  # O(1)
        if a.startswith("--"):  # O(1)
            o, eq, val = a[2:].partition("=")  # O(len(a))
            if o in names or (len(o) >= 3 and any(n.startswith(o) for n in names)):  # O(1)
                v = val if eq else (args[i] if i < len(args) else "?")  # O(1)
                i += 0 if eq else 1  # O(1)
        elif a.startswith("-o") and sub in ("format-patch", "archive"):  # O(1)
            v = a[2:] if len(a) > 2 else (args[i] if i < len(args) else "?")  # O(1)
            i += 0 if len(a) > 2 else 1  # O(1)
        if v is not None:  # O(1)
            out.append(_join(base, v))  # O(len(v))
    return _uniq(out)  # O(len(out))


_GIT_CONFIG_WRITTEN = re.compile(r"(?:^|[^\w./-])git(?:\s+-\S+(?:\s+[^-\s]\S*)?)*\s+config(?:\s|$)")  # O(1)
_UNKNOWN_TREE = "$GIT_WORK_TREE"  # a work tree the guard cannot name
_READ_ONLY = frozenset({"grep", "egrep", "fgrep", "rg", "echo", "printf", "test", "[", "true", "false", ":", "cat", "head",
                        "tail", "wc", "ls", "pwd", "date"})  # commands whose words never run | O(1)


_LIVE_DEPTH = 8  # nesting levels re-lexed by _live_text; deeper bodies count as raw text (the judge's MAX_DEPTH) | O(1)


def _live_text(text: str) -> str:  # O(_LIVE_DEPTH * len(text)) | the text of `text` that can run; unreadable: the raw text
    try:  # O(1)
        return _live(text, 0, False)  # O(_LIVE_DEPTH * len(text))
    except (RecursionError, Exception):  # a lexer error or a nest too deep to walk: the conservative reading, all of it  # O(1)
        return text  # O(1)


@functools.lru_cache(maxsize=64)  # O(1)
def _live(text: str, depth: int, consumed: bool) -> str:  # O(len(text)) per level | `text` without a read-only command's words, unless its output is consumed
    if depth >= _LIVE_DEPTH:  # too deep to read: the raw text, the conservative reading  # O(1)
        return text  # O(1)
    out: list[str] = []  # O(1)
    for sg in guard_lex.split(text):  # O(segments)
        k = 0  # O(1)
        while k < len(sg.words) and (sg.words[k] in guard_lex._CONTROL or guard_lex._ASSIGN.match(sg.words[k])):  # O(words)
            k += 1  # O(1)
        runs = _cmd(sg.words[k]) == "rg" and any(w.startswith(("--pre", "--hostname-bin")) for w in sg.words[k:]) if k < len(sg.words) else False  # rg runs the command these options name | O(words)
        piped = consumed or sg.sep in ("|", "|&")  # the output feeds a substitution or the next stage, which can run it | O(1)
        if k >= len(sg.words) or runs or piped or _cmd(sg.words[k]) not in _READ_ONLY:  # O(1)
            out.extend(sg.words)  # O(words)
        else:  # the assignments before it still run  # O(1)
            out.extend(sg.words[:k])  # O(words)
        out.extend(sg.heredocs)  # O(1)
        out.extend(r.target for r in sg.redirects)  # O(redirects)
        out.extend(_live(b, depth + 1, True) for b in sg.bodies)  # O(bodies)
        if sg.subshell:  # O(1)
            out.append(_live(sg.subshell, depth + 1, consumed))  # O(1)
    return "\n".join(out)  # O(len(text))


def _is_abs(p: str) -> bool:  # O(1)
    return p.startswith("/") or re.match(r"^[A-Za-z]:[/\\]", p) is not None  # O(1)


def _dyn(w: str) -> bool:  # O(len(w)) | a word whose value the guard cannot read: "?" (a non-literal argument), a $ or a backtick (#726)
    return w == "?" or "$" in w or "`" in w  # O(len(w))


_CALL_DIR: list[str | None] = [""]  # the folder the subprocess call being read runs in, from the shell's folder ("": the shell's own, None: unknown) (#728)


def _exists(cwd: str | None, base: str, p: str) -> bool:  # O(len(base) + len(p)) | does p exist below base (from cwd)?
    if "$" in base or "$" in p or base.startswith("~") or p.startswith("~"):  # an unknown folder: nothing to look at  # O(1)
        return False  # O(1)
    full = _join(base, p)  # O(len(base) + len(p))
    if not _is_abs(full):  # a subprocess call's cwd= folder (#728)  # O(1)
        if _CALL_DIR[0] is None:  # O(1)
            return False  # O(1)
        full = _join(_CALL_DIR[0], full)  # O(len(full))
    return os.path.exists(full if _is_abs(full) or cwd is None else os.path.join(cwd, full))  # O(1)


def _inside(cwd: str | None, top: str) -> bool:  # O(len(cwd) + len(top)) | does the shell sit in top (unknown: yes)?
    if cwd is None:  # O(1)
        return True  # O(1)
    a, b = os.path.realpath(cwd), os.path.realpath(top)  # O(1)
    return a == b or a.startswith(b.rstrip("/") + "/")  # O(1)


def _alias(words: list[str], i: int, al: str, cfg: dict[str, str], cwd: str | None, env: Mapping[str, str | None] | None, top: str | None, text: str | None, cflag: bool,
           why: list[str] | None = None) -> list[str]:  # O(len(words))
    """A -c alias of a subcommand that is no git command, judged as what it runs (one level deep)."""
    rest = words[i:]  # O(len(words))
    if al.startswith("!"):  # git runs a shell alias at the work tree's top  # O(len(al))
        paths = _shell(al[1:] + "".join(" " + shlex.quote(a) for a in rest))  # O(len(al))
        if top and (cflag or _inside(cwd, top)):  # O(1)
            paths = [_join(top, p) for p in paths]  # O(len(paths))
        return paths  # O(len(paths))
    try:  # O(1)
        aw = shlex.split(al)  # O(len(al))
    except ValueError:  # O(1)
        if why is not None:  # O(1)
            why.append(f"{words[i - 1]}: an alias the guard cannot split")  # O(len(words))
        return ["?"]  # O(1)
    if not aw or aw[0].lower() in {k[6:] for k in cfg if k.startswith("alias.")}:  # an alias of another alias: not followed  # O(len(cfg))
        if why is not None:  # O(1)
            why.append(f"{words[i - 1]}: an alias of another alias")  # O(len(words))
        return ["?"]  # O(len(cfg))
    return _git(words[:i - 1] + aw + rest, cwd, env, top, text, why)  # O(len(words))


def _git(words: list[str], cwd: str | None = None, env: Mapping[str, str | None] | None = None, top: str | None = None,
         text: str | None = None, why: list[str] | None = None) -> list[str]:  # O(len(words))
    base, sub, i, cflag, wt, cfg = "", "", 1, False, None, {}  # O(1)
    toks: list[str] = []  # what makes the config unreadable, in the order why() names it | O(1)
    unk = False  # a config the guard cannot read (include, --config-env, GIT_CONFIG*, a git dir, git config in the command)  # O(1)
    n = len(words)  # O(1)
    while i < n:  # O(len(words))
        a = words[i]  # O(1)
        if a in _GIT_VALOPTS:  # O(1)
            v = words[i + 1] if i + 1 < n else ""  # O(1)
            if a == "-C":  # O(1)
                base = _join(base, v) if base else v  # O(len(v))
                cflag = True  # O(1)
            elif a == "--work-tree":  # O(1)
                wt = v  # O(1)
                cflag = True  # O(1)
            elif a == "-c":  # O(1)
                k, _, val = v.partition("=")  # O(len(v))
                cfg[k.lower()] = val  # O(1)
                if k.lower().startswith(("include.", "includeif.")):  # O(1)
                    toks.append("-c include.")  # O(1)
            elif a == "--config-env":  # O(1)
                toks.append("--config-env")  # O(1)
            elif a == "--git-dir":  # O(1)
                cflag = True  # O(1)
            i += 2  # O(1)
            continue  # O(1)
        if a.startswith("--work-tree="):  # O(1)
            wt = a.split("=", 1)[1]  # O(len(a))
            cflag = True  # O(1)
        elif a.startswith("--config-env="):  # O(1)
            toks.append("--config-env")  # O(1)
        elif a.startswith("--git-dir="):  # O(1)
            cflag = True  # O(1)
        elif a.startswith("-C") and len(a) > 2:  # O(1)
            base = _join(base, a[2:]) if base else a[2:]  # O(len(a))
            cflag = True  # O(1)
        elif a.startswith("-"):  # O(1)
            pass  # O(1)
        else:  # O(1)
            sub = a  # O(1)
            i += 1  # O(1)
            break  # O(1)
        i += 1  # O(1)
    if not sub:  # O(1)
        return []  # O(1)
    if _dyn(sub):  # a subcommand that is not a literal may be checkout, restore, apply or clean (#726)  # O(len(sub))
        if why is not None:  # O(1)
            why.append(f"subcommand {sub} is not a literal")  # O(len(sub))
        return ["?"]  # O(1)
    blob = _live_text(text) if text is not None else " ".join(words)  # O(len(blob))
    low = blob.lower()  # O(len(blob))
    for tok, hit in (("GIT_CONFIG", "GIT_CONFIG" in blob), ("GIT_DIR", "GIT_DIR" in blob), ("--git-dir", "--git-dir" in low),
                     ("git config", _GIT_CONFIG_WRITTEN.search(low) is not None)):  # O(1)
        if hit:  # O(1)
            toks.append(tok)  # O(1)
    rank = ["-c include.", "--config-env", "GIT_CONFIG", "GIT_DIR", "--git-dir", "git config"]  # O(1)
    toks.sort(key=rank.index)  # O(1)
    unk = bool(toks)  # O(1)
    env = env or {}  # O(1)
    if wt is None:  # not given on the command line: GIT_WORK_TREE (precise from env, else named elsewhere), core.worktree  # O(1)
        if "GIT_WORK_TREE" in env:  # O(1)
            wt = env["GIT_WORK_TREE"] or _UNKNOWN_TREE  # O(1)
        elif "GIT_WORK_TREE" in blob:  # O(1)
            wt = _UNKNOWN_TREE  # O(1)
        elif "core.worktree" in cfg:  # O(1)
            wt = cfg["core.worktree"]  # O(1)
        elif unk:  # O(1)
            wt = _UNKNOWN_TREE  # O(1)
    if wt is not None:  # O(1)
        if not wt or wt.startswith("~") or "$" in wt or "`" in wt:  # an unknown tree  # O(len(wt))
            base = _UNKNOWN_TREE  # O(1)
        else:  # O(1)
            base = wt if _is_abs(wt) or not base else _join(base, wt)  # O(len(wt))
    if sub not in _GIT_CMDS:  # O(1)
        al = [v for k, v in cfg.items() if k.startswith("alias.") and k[6:] == sub.lower()]  # O(len(cfg))
        if al:  # O(1)
            return _alias(words, i, al[-1], cfg, cwd, env, top, text, cflag, why)  # O(len(words))
        if unk and why is not None:  # O(1)
            why.append(f"{sub}: no git command, read as an alias while the command names {toks[0]}")  # O(1)
        return ["?"] if unk else []  # an alias from a config this cannot read  # O(1)
    args = words[i:]  # O(len(words))
    out = _git_args(sub, args, base, cwd, why)  # O(len(args))
    if "?" in out or any(t == "?" or t.endswith("/?") or "$" in t or "`" in t for t in out):  # the targets already hold an unknown word: its cause stays (#749)  # O(len(out))
        return out  # O(1)
    return _uniq(out + _git_unknown_opts(sub, args, base, cwd))  # O(len(args))


_GIT_MAYBE = {"reset": "--hard", "switch": "-f", "checkout": "-f", "restore": "-W", "read-tree": "-u", "checkout-index": "-a"}
_GIT_SWITCH_NEW = frozenset({"-c", "-C", "--create", "--force-create", "--orphan", "--detach", "-d"})


def _git_unknown_opts(sub: str, args: list[str], base: str, cwd: str | None) -> list[str]:  # O(len(args)^2)
    """An unknown word where an option may stand is read once as the subcommand's writing flag (#749)."""
    flag = _GIT_MAYBE.get(sub)  # O(1)
    if not flag or (sub in ("reset", "checkout") and "--" in args):  # git refuses words after -- there  # O(len(args))
        return []  # O(1)
    skips = _GIT_SKIP | {"-c", "-C", "--create", "--force-create"} if sub == "switch" else _GIT_SKIP  # O(1)
    pos: list[int] = []  # O(1)
    nops = 0  # O(1)
    k = 0  # O(1)
    while k < len(args):  # O(len(args))
        a = args[k]  # O(1)
        k += 1  # O(1)
        if a == "--":  # O(1)
            break  # O(1)
        if a in skips:  # O(1)
            k += 1  # O(1)
        elif guard_files._unknown(a, True):  # O(len(a))
            pos.append(k - 1)  # O(1)
        elif not a.startswith("-"):  # O(1)
            nops += 1  # O(1)
    out: list[str] = []  # O(1)
    for j in pos:  # O(len(pos))
        if sub == "switch" and nops == 0 and not any(a in _GIT_SWITCH_NEW for a in args):  # git needs a branch operand  # O(len(args))
            continue  # O(1)
        if sub == "reset" and any(a in ("--soft", "--mixed") for a in args):  # one mode  # O(len(args))
            continue  # O(1)
        out += _git_args(sub, args[:j] + [flag] + args[j + 1:], base, cwd, None)  # O(len(args))
    return out  # O(len(out))


def _git_args(sub: str, args: list[str], base: str, cwd: str | None, why: list[str] | None) -> list[str]:  # O(len(args))
    paths: list[str] = []  # O(1)
    ops: list[str] = []  # O(1)
    dd, skip = False, False  # O(1)
    for a in args:  # the operands after the subcommand; -- ends the options  # O(len(args))
        if skip:  # O(1)
            skip = False  # O(1)
            continue  # O(1)
        if dd:  # O(1)
            paths.append(a)  # O(1)
        elif a == "--":  # O(1)
            dd = True  # O(1)
        elif a in _GIT_SKIP:  # O(1)
            skip = True  # O(1)
        elif not a.startswith("-"):  # O(1)
            ops.append(a)  # O(1)
    for a in args:  # O(len(args))
        if a == "--":  # O(1)
            break  # O(1)
        if a.startswith("--") and len(a) > 2 and "pathspec-from-file".startswith(a[2:].split("=", 1)[0]):  # O(len(a))
            if why is not None:  # O(1)
                why.append("--pathspec-from-file")  # O(1)
            return ["?"]  # O(1)
    root = base or "."  # O(1)

    def whole() -> list[str]:  # O(1)
        return [root if base else "."]  # O(1)

    if sub == "apply" and any(a in ("--check", "--stat", "--numstat", "--summary") for a in args) \
            and not any(a in ("--apply", "--index", "--cached", "-3", "--3way") for a in args):  # reads only  # O(len(args))
        return []  # O(1)
    if sub in ("apply", "am"):  # the patch may touch any file below the directory git runs in  # O(1)
        return whole()  # O(1)
    if sub in _GIT_OUT:  # a command that writes its output to a named file or folder  # O(len(args))
        return _git_out(sub, args, base)  # O(len(args))
    if sub == "stash":  # the first word that is not an option or an option's value is the subcommand; an unknown one may rewrite the tree (#750)  # O(1)
        first, skip = None, False  # O(1)
        for a in args:  # O(len(args))
            if skip:  # O(1)
                skip = False  # O(1)
            elif a in ("-m", "--message", "--pathspec-from-file"):  # O(1)
                skip = True  # O(1)
            elif a == "--":  # O(1)
                break  # O(1)
            elif not a.startswith("-"):  # O(1)
                first = a  # O(1)
                break  # O(1)
        if first is None or first in ("push", "save", "list", "show", "create", "store", "drop", "clear"):  # O(1)
            return []  # O(1)
        return whole()  # pop, apply, branch and a word that is not known  # O(1)
    if sub == "reset":  # O(1)
        for a in args:  # also shortened (--har); an unclear --m counts as --merge  # O(len(args))
            if a == "--":  # O(1)
                break  # O(1)
            if a.startswith("--") and len(a) > 2:  # O(1)
                o = a[2:].split("=", 1)[0]  # O(len(a))
                if any(w.startswith(o) for w in ("hard", "merge", "keep")):  # O(1)
                    return whole()  # O(1)
        return []  # O(1)
    if sub == "switch":  # O(1)
        return whole() if _git_flag(args, "f", "force", sub) or _git_flag(args, "", "discard-changes", sub) else []  # O(len(args))
    if sub == "checkout-index":  # O(1)
        pre = [_join(base, a.split("=", 1)[1]) for a in args if a.startswith("--prefix=")]  # files land under the prefix  # O(len(args))
        if _git_flag(args, "f", "force", sub) or _git_flag(args, "a", "all", sub):  # O(len(args))
            return pre or whole()  # O(1)
        return pre  # O(1)
    if sub == "read-tree":  # O(1)
        return whole() if _git_flag(args, "u", "", sub) else []  # O(len(args))
    if sub not in ("checkout", "restore", "rm", "mv", "clean"):  # O(1)
        return []  # O(1)
    if sub not in ("restore", "checkout") and _git_flag(args, "n", "dry-run", sub):  # O(len(args))
        return []  # O(1)
    if sub == "restore":  # O(1)
        if _git_flag(args, "S", "staged", sub) and not _git_flag(args, "W", "worktree", sub):  # O(len(args))
            return []  # O(1)
        paths = ops + paths  # O(len(ops))
    elif sub == "rm":  # O(1)
        if _git_flag(args, "", "cached", sub):  # O(len(args))
            return []  # O(1)
        paths = ops + paths  # O(len(ops))
    elif sub == "mv":  # O(1)
        paths = ops + paths  # O(len(ops))
    elif sub == "clean":  # O(1)
        paths = ops + paths or ["./?"]  # O(len(ops)) no path: any file below the directory, its own folder is no target
    else:  # checkout: without --, <tree-ish> <path>..., or one operand that names an existing path  # O(1)
        if _git_flag(args, "f", "force", sub):  # O(len(args))
            return whole()  # O(1)
        if not dd:  # O(1)
            if len(ops) >= 2:  # O(1)
                paths = ops[1:]  # O(len(ops))
            start = any(_git_flag(args, s, lg, sub) for s, lg in (("b", ""), ("B", ""), ("", "orphan"), ("", "detach")))  # the operand is a commit  # O(len(args))
            if ops and (ops[0].startswith("~") or _exists(cwd, base, ops[0]) or any(  # --ours/--theirs/--conflict take only paths
                    _git_flag([x], "", "ours", sub) or _git_flag([x], "", "theirs", sub)
                    or _git_flag([x], "", "conflict", sub) for x in args)):  # O(len(args))
                paths.append(ops[0])  # O(1)
            elif ops and _dyn(ops[0]) and not start:  # an operand that is not a literal may be a path (#726)  # O(len(ops[0]))
                if why is not None:  # O(1)
                    why.append(f"checkout operand {ops[0]} may be a path; git switch takes only a branch")  # O(len(ops[0]))
                paths.append("?")  # O(1)
        if _git_flag(args, "p", "patch", sub) and not paths:  # O(len(args))
            paths = ["."]  # O(1)
    out: list[str] = []  # O(1)
    for p in paths:  # O(len(paths))
        out.append("?" if p.startswith(":") else _join(base, p))  # pathspec magic  # O(len(p))
    return _uniq(out)  # O(len(out))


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


def _tar(args: list[str]) -> list[str]:  # O(len(args) * |options|)
    x = absn = False  # O(1)
    unk = other = False  # an unknown word where an option may stand; a literal mode other than extract (#727)  # O(1)
    d, explicit, first, dd = ".", False, True, False  # O(1)
    oq = ""  # O(1)
    members: list[tuple[str, str]] = []  # O(1)

    def cd(new: str) -> str:  # tar joins a relative -C onto the one before it  # O(len(new))
        if new.startswith("/") or re.match(r"^[A-Za-z]:[/\\]", new):  # O(1)
            return new  # O(1)
        return new if d == "." else d.rstrip("/") + "/" + new  # O(len(d) + len(new))

    for a in args:  # O(len(args))
        if oq:  # a value  # O(1)
            ch, oq = oq[0], oq[1:]  # O(1)
            if ch == "C":  # O(1)
                d, explicit = cd(a), True  # O(1)
            first = False  # O(1)
            continue  # O(1)
        r = ""  # O(1)
        if dd:  # O(1)
            members.append((d, a))  # O(1)
            continue  # O(1)
        if a != "--" and guard_files._unknown(a, True):  # it may be -x or -xP (#727)  # O(len(a))
            unk = True  # O(1)
        if a == "--":  # O(1)
            dd = True  # O(1)
        elif a.startswith("--"):  # a long option, also shortened to a prefix; an unclear prefix is the riskier option  # O(1)
            o = a[2:].split("=", 1)[0]  # O(len(a))
            other = other or o in _TAR_MODES  # O(1)
            if "extract".startswith(o) or "get".startswith(o):  # O(1)
                x = True  # O(1)
            if "absolute-names".startswith(o):  # O(1)
                absn = True  # O(1)
            if "to-stdout".startswith(o) and len(o) >= 4:  # --to and --to- may be --to-command  # O(1)
                return []  # O(1)
            if "directory".startswith(o) or "cd".startswith(o):  # --cd: bsdtar's name for -C  # O(1)
                if "=" in a:  # O(1)
                    d, explicit = cd(a.split("=", 1)[1]), True  # O(len(a))
                else:  # O(1)
                    oq = "C"  # O(1)
            elif "=" not in a:  # --file X, --older-than D: the next word is the value, no member name  # O(1)
                names = [n for n in _TAR_ALL if n.startswith(o)]  # O(|options|)
                if o in _TAR_ALL:  # O(1)
                    names = [o]  # O(1)
                if names and all(n in _TAR_VAL for n in names):  # O(len(names))
                    oq = "V"  # O(1)
        elif a.startswith("-") and len(a) > 1:  # O(1)
            r = a[1:]  # O(1)
        elif first and a.isalpha() and a.isascii():  # old style: tar xf  # O(len(a))
            r = a  # O(1)
        else:  # O(1)
            members.append((d, a))  # O(1)
        for i, ch in enumerate(r):  # O(len(r))
            if ch == "s" and a.startswith("-") and r[i + 1:i + 2] and not r[i + 1].isalnum():  # bsdtar -s,old,new, : the rest is a value  # O(1)
                break  # O(1)
            if ch in "ctruAd":  # a mode other than extract: tar takes one mode (#727)  # O(1)
                other = True  # O(1)
            if ch == "x":  # O(1)
                x = True  # O(1)
            elif ch == "P":  # O(1)
                absn = True  # O(1)
            elif ch == "O":  # members go to stdout  # O(1)
                return []  # O(1)
            elif ch in "CfTXbKNgVHLFI":  # O(1)
                if a.startswith("-"):  # O(1)
                    rest = r[i + 1:]  # O(len(r))
                    if rest:  # O(1)
                        if ch == "C":  # O(1)
                            d, explicit = cd(rest), True  # O(len(rest))
                    else:  # O(1)
                        oq = ch  # O(1)
                    break  # O(1)
                oq += ch  # O(1)
        first = False  # O(1)
    if unk and not other:  # an unknown word may be -x and -P: members land anywhere (#727)  # O(1)
        return ["?"]  # O(1)
    if not x:  # O(1)
        return []  # O(1)
    if absn:  # absolute member names land anywhere  # O(1)
        return ["?"]  # O(1)
    out = [_join(md, m) for md, m in members]  # a member lands in the directory in force, the shell's by default  # O(len(members))
    if explicit or not members:  # O(1)
        out.append(_dirp(d))  # O(1)
    return _uniq(out)  # O(len(out))


def _unzip(args: list[str]) -> list[str]:  # O(sum of len(args))
    d, oq, absn = ".", "", False  # O(1)
    for a in args:  # O(len(args))
        if oq:  # O(1)
            if oq == "C":  # O(1)
                d = a  # O(1)
            oq = ""  # O(1)
            continue  # O(1)
        if a.startswith("--") or not a.startswith("-") or len(a) < 2:  # O(1)
            continue  # O(1)
        r = a[1:]  # O(1)
        for i, ch in enumerate(r):  # O(len(r))
            if ch in "ltvZzpc":  # listing, testing, piping: nothing is written  # O(1)
                return []  # O(1)
            if ch == ":":  # O(1)
                absn = True  # O(1)
            elif ch == "d":  # O(1)
                if i + 1 < len(r):  # O(1)
                    d = r[i + 1:]  # O(len(r))
                else:  # O(1)
                    oq = "C"  # O(1)
                break  # O(1)
            elif ch == "P":  # -P PASSWORD  # O(1)
                if i + 1 >= len(r):  # O(1)
                    oq = "P"  # O(1)
                break  # O(1)
            elif ch == "x":  # the member names to leave out follow  # O(1)
                break  # O(1)
    return ["?"] if absn else [_dirp(d)]  # O(1)


def _sevenz(args: list[str]) -> list[str]:  # O(len(args))
    sub = next((a.lower() for a in args if not a.startswith("-")), "")  # O(len(args))
    if sub not in ("x", "e"):  # O(1)
        return []  # O(1)
    d = "."  # O(1)
    for a in args:  # O(len(args))
        if a.startswith("-o") and len(a) > 2:  # -ooutdir (-ao... is the overwrite mode)  # O(1)
            d = a[2:]  # O(len(a))
    return [_dirp(d)]  # O(1)


def _cpio(args: list[str]) -> list[str]:  # O(len(args))
    for a in args:  # O(len(args))
        if a in ("--extract", "--pass-through"):  # O(1)
            return ["?"]  # O(1)
        if a.startswith("-") and not a.startswith("--"):  # O(1)
            for ch in a[1:]:  # O(len(a))
                if ch in "HFIORCEM":  # an option with a value ends the cluster  # O(1)
                    break  # O(1)
                if ch in "ip":  # O(1)
                    return ["?"]  # O(1)
    return []  # O(1)


_PAX_VALUE = frozenset("bfopsxBEGTU")  # O(1) | pax option letters that take a value


def _pax(args: list[str]) -> list[str]:  # O(sum of len(args)) | -r (read, copy) writes names the guard cannot see; -w writes its -f archive (#1263)
    write, archive, take = False, "-", ""  # O(1)
    for a in args:  # O(len(args))
        if take:  # O(1)
            if take == "f":  # O(1)
                archive = "?" if guard_files._unknown(a, True) else a  # O(len(a))
            take = ""  # O(1)
            continue  # O(1)
        if a == "--":  # O(1)
            break  # O(1)
        if guard_files._unknown(a, True):  # it may be -r  # O(len(a))
            return ["?"]  # O(1)
        if not a.startswith("-"):  # O(1)
            continue  # O(1)
        for i, ch in enumerate(a[1:], 1):  # O(len(a))
            if ch == "r":  # O(1)
                return _why("pax read mode extracts names the archive holds")  # O(1)
            if ch == "w":  # O(1)
                write = True  # O(1)
            elif ch in _PAX_VALUE:  # the rest of the cluster, or the next word  # O(1)
                if i + 1 == len(a):  # O(1)
                    take = ch  # O(1)
                elif ch == "f":  # O(1)
                    archive = a[i + 1:]  # O(len(a))
                break  # O(1)
    return [archive] if write and archive != "-" else []  # O(1)


# ---------------------------------------------------------------- interpreter code

class _Name(str):  # O(1) | an argument that stands for several literals (a name assigned or looped over several)
    alts: list[str] = []  # O(1)


_NAMES: list[dict[str, list[str]]] = [{}]  # O(1) | the names of the code in hand that are assigned only literals
_PARTS: list[dict[str, list[str]]] = [{}]  # O(1) | the names whose value has an unknown piece (_UNK): read only by a content writer's file name (#1503)
_ASSIGN = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*([-+*/%|&^@]|//|\*\*|<<|>>)?=(?![=>])\s*")  # O(1)
_TUP = re.compile(r"(?m)^[ \t]*([A-Za-z_]\w*(?:[ \t]*,[ \t]*[A-Za-z_]\w*)+)[ \t]*=(?![=>])[ \t]*")  # O(1) | a, b = x, y
_FOR = re.compile(r"(?<![\w.])for\s+([A-Za-z_][\w\s,()]*?)\s+in\s+")  # O(1)
_UNK = "\x00"  # an unknown piece inside a composed path
_TEMP: list[str | None] = [None]  # O(1) | the temp root of the code in hand (None: unknown)
_TEMP_ENV = re.compile(r"\$(?:TMPDIR|TEMP|TMP)\b|\$\{(?:TMPDIR|TEMP|TMP)\}")  # O(1)
_TEMP_NAMED = re.compile(r"\b(?:TMPDIR|TEMP|TMP|tempdir)\b")  # O(1)
_PATH_CTORS = frozenset({"Path", "PurePath", "PosixPath", "WindowsPath", "PurePosixPath", "PureWindowsPath"})
_JOINS = frozenset({"os.path.join", "posixpath.join", "ntpath.join", "path.join", "join"})
_IDENT = re.compile(r"[A-Za-z_]\w*")
_WALRUS = re.compile(r"(?<![\w$.])([A-Za-z_]\w*)\s*:=()(?!=)\s*")  # O(1) | NAME := value; group 2 is empty: a plain binding (#750)
_ATTR_STORE = re.compile(r"\.\s*([A-Za-z_]\w*)\s*(?:[-+*/%|&^@]|//|\*\*|<<|>>)?=(?![=>])")  # O(1) | OBJ.NAME = v: the name may be a module's global (#750)
_TEXT_STORE = re.compile(r"\bsetattr\s*\([^,()]*(?:\([^()]*\))?[^,()]*,\s*['\"](\w+)['\"]|\b(?:globals|vars|locals)\s*\(\s*\)\s*\[\s*['\"](\w+)['\"]|__dict__\s*\[\s*['\"](\w+)['\"]")  # O(1) | a name rebound through its text (#750)
_IMPORT = re.compile(r"(?m)(?:^|[;:])[ \t]*(?:from\s+[\w.]+\s+)?import\s+(\([^)]*\)|[^\n;]*)")  # O(1) | the names an import statement binds (#750)
_STR_OPEN = re.compile(r"([rRbBuUfF]{0,2})('''|\"\"\"|'|\")")


def _final(v: str, named: bool = False) -> str:  # O(len(v)) | an unknown piece becomes a `?` component below an absolute literal prefix (or an f-string's), else all is unknown; named: a content writer takes the path
    if _UNK not in v:  # O(len(v))
        return v  # O(1)
    pre = v[:v.index(_UNK)]  # O(len(v))
    cut = max(pre.rfind("/"), pre.rfind("\\"))  # O(len(pre))
    folder = pre[:cut + 1]  # O(len(pre))
    if pre and cut >= 0 and _is_abs(pre):  # O(len(pre))
        return folder + "?"  # O(1)
    parts = [x for x in folder.replace("\\", "/").split("/") if x not in ("", ".")]  # O(len(folder))
    if named and len(parts) >= 2 and parts[0] == ".superlite" and parts[1] in ("briefs", "scratch") and ".." not in parts and not _is_abs(pre) and "/" not in v[v.index(_UNK) + 1:].replace("\\", "/"):  # a brief or scratch file whose name is the only unknown part (#1503)  # O(len(v))
        return folder + "?"  # O(1)
    return "?"  # O(1)


def _scan_close(code: str, i: int) -> int:  # O(len(code)) | index of the bracket closing the one at i (len(code) if none)
    depth, q, n = 0, "", len(code)  # O(1)
    while i < n:  # O(len(code))
        c = code[i]  # O(1)
        if q:  # O(1)
            if c == "\\":  # O(1)
                i += 1  # O(1)
            elif c == q:  # O(1)
                q = ""  # O(1)
        elif c in "'\"":  # O(1)
            q = c  # O(1)
        elif c in "([{":  # O(1)
            depth += 1  # O(1)
        elif c in ")]}":  # O(1)
            depth -= 1  # O(1)
            if depth == 0:  # O(1)
                return i  # O(1)
        i += 1  # O(1)
    return n  # O(1)


def _stmt_end(code: str, i: int, commas: bool = False) -> int:  # O(len(code)) | end of the statement or argument starting at i
    depth, q, n = 0, "", len(code)  # O(1)
    while i < n:  # O(len(code))
        c = code[i]  # O(1)
        if q:  # O(1)
            if c == "\\":  # O(1)
                i += 1  # O(1)
            elif c == q:  # O(1)
                q = ""  # O(1)
        elif c in "'\"":  # O(1)
            q = c  # O(1)
        elif c in "([{":  # O(1)
            depth += 1  # O(1)
        elif c in ")]}":  # O(1)
            if depth == 0:  # O(1)
                return i  # O(1)
            depth -= 1  # O(1)
        elif depth == 0 and c in (";\n" if commas else ";\n,"):  # O(1)
            return i  # O(1)
        i += 1  # O(1)
    return n  # O(1)


_OSPATH = frozenset({"dirname", "abspath", "realpath", "normpath"})  # O(1)


def _parent(x: str) -> str:  # O(len(x)) | Path(x).parent, no file system; an unknown piece makes it unknown
    if _UNK in x:  # O(len(x))
        return _UNK  # O(1)
    d = posixpath.dirname(x.rstrip("/") or x)  # O(len(x))
    return d or "."  # O(1)


def _ospath(fn: str, x: str) -> str:  # O(len(x)) | os.path.dirname / abspath / realpath / normpath of a value, no file system
    if _UNK in x:  # O(len(x))
        return _UNK  # O(1)
    if fn == "dirname":  # O(1)
        return posixpath.dirname(x)  # O(len(x))
    if fn == "normpath":  # O(1)
        return posixpath.normpath(x)  # O(len(x))
    return posixpath.normpath(x) if _is_abs(x) else _UNK  # abspath, realpath: a relative value needs the process directory  # O(len(x))


def _join1(x: str, y: str) -> str:  # O(len(x) + len(y)) | os.path.join / Path division of two literals
    if _UNK in x:  # what follows an unknown piece stays visible to _final; a wholly unknown value stays one  # O(len(x))
        return x if x == _UNK else x + "/" + y  # O(len(x) + len(y))
    if _is_abs(y) or not x:  # an absolute part starts over  # O(1)
        return y  # O(1)
    return x + y if x.endswith("/") else x + "/" + y  # O(len(x) + len(y))


class _Comp:  # O(len(text)) | a Python path expression: literals, f-strings, names, Path(...), os.path.join(...), `/`
    def __init__(self, s: str, names: dict[str, list[str]]) -> None:  # O(1)
        self.s, self.i, self.names, self.ctor = s, 0, names, False  # O(1)

    def ws(self) -> None:  # O(len(s))
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":  # O(len(s))
            self.i += 1  # O(1)

    def top(self, atom_only: bool) -> list[str] | None:  # O(len(s))
        r = self.term() if atom_only else self.expr()  # O(len(s))
        self.ws()  # O(len(s))
        return r if r is not None and self.i == len(self.s) else None  # O(1)

    @staticmethod
    def _cap(vals: list[str]) -> list[str]:  # O(64) | a name's values, or unknown when more than 64
        return list(vals) if len(vals) <= 64 else [_UNK]  # O(64)

    @staticmethod
    def _cross(left: list[str], right: list[str], f: Callable[[str, str], str]) -> list[str]:  # O(64) | every pair joined by f, or unknown when more than 64 pairs
        if len(left) * len(right) > 64:  # O(1)
            return [_UNK]  # O(1)
        return [f(x, y) for x in left for y in right]  # O(64)

    def expr(self) -> list[str] | None:  # O(len(s)) | values of a sum: `prod` results joined by a string `+`
        left = self.prod()  # O(len(s))
        while left is not None:  # O(len(s))
            self.ws()  # O(len(s))
            if self.s[self.i:self.i + 1] == "+" and self.s[self.i + 1:self.i + 2] != "=":  # O(1)
                self.i += 1  # O(1)
                right = self.prod()  # O(len(s))
                if right is None:  # O(1)
                    return None  # O(1)
                left = self._cross(left, right, lambda x, y: (x + y if "/" in y or "\\" in y else x) if _UNK in x else x + y)  # plain concatenation, a suffix with a folder (either separator) stays visible to _final  # O(64)
            else:  # O(1)
                break  # O(1)
        return left  # O(1)

    def prod(self) -> list[str] | None:  # O(len(s)) | terms joined by `/` (`//` excluded); binds tighter than `+`
        left = self.term()  # O(len(s))
        while left is not None:  # O(len(s))
            self.ws()  # O(len(s))
            c = self.s[self.i:self.i + 1]  # O(1)
            if c == "/" and self.s[self.i:self.i + 2] != "//":  # O(1)
                self.i += 1  # O(1)
                right = self.term()  # O(len(s))
                if right is None:  # O(1)
                    return None  # O(1)
                left = self._cross(left, right, _join1)  # O(64)
            else:  # O(1)
                break  # O(1)
        return left  # O(1)

    def term(self) -> list[str] | None:  # O(len(s)) | an atom and its attribute, call and subscript tails
        self.ws()  # O(len(s))
        v = self.atom()  # O(len(s))
        while v is not None:  # O(len(s))
            c = self.s[self.i:self.i + 1]  # O(1)
            if c == ".":  # O(1)
                self.i += 1  # O(1)
                m = _IDENT.match(self.s, self.i)  # O(1)
                if not m:  # O(1)
                    return None  # O(1)
                self.i = m.end()  # O(1)
                if self.s[self.i:self.i + 1] == "(":  # O(1)
                    a = self.args()  # O(len(s))
                    if a is None:  # O(1)
                        return None  # O(1)
                    v = self._method(m.group(0), v, a)  # O(64)
                else:  # O(1)
                    v = [_parent(x) for x in v] if m.group(0) == "parent" else [_UNK]  # O(64)
            elif c == "[":  # O(1)
                self.i = min(_scan_close(self.s, self.i) + 1, len(self.s))  # O(len(s))
                v = [_UNK]  # O(1)
            else:  # O(1)
                break  # O(1)
        return v  # O(1)

    @staticmethod
    def _method(name: str, v: list[str], a: list[list[str]]) -> list[str]:  # O(64) | the values after `.name(args)` on a Path value
        if name in ("resolve", "absolute"):  # an absolute value is its normalised path; a relative one stays as written  # O(64)
            return [posixpath.normpath(x) if _is_abs(x) and _UNK not in x else x for x in v]  # O(64)
        if name == "as_posix":  # O(1)
            return v  # O(1)
        if name == "with_name" and len(a) == 1:  # O(1)
            return _Comp._cross(v, a[0], lambda x, y: _join1(_parent(x), y))  # O(64)
        if name == "joinpath":  # O(1)
            for x in a:  # O(len(a))
                v = _Comp._cross(v, x, _join1)  # O(64)
            return v  # O(64)
        return [_UNK]  # O(1)

    def args(self) -> list[list[str]] | None:  # O(len(s)) | the positional arguments of the call at self.i (a `(`)
        self.i += 1  # O(1)
        out: list[list[str]] = []  # O(1)
        while True:  # O(len(s))
            self.ws()  # O(len(s))
            if self.s[self.i:self.i + 1] == ")":  # O(1)
                self.i += 1  # O(1)
                return out  # O(1)
            kw = re.match(r"[A-Za-z_]\w*\s*=(?!=)", self.s[self.i:self.i + 80])  # O(1)
            if kw:  # O(1)
                self.i += kw.end()  # O(1)
            v = self.expr()  # O(len(s))
            if v is None:  # O(1)
                return None  # O(1)
            if not kw:  # O(1)
                out.append(v)  # O(1)
            self.ws()  # O(len(s))
            if self.s[self.i:self.i + 1] == ",":  # O(1)
                self.i += 1  # O(1)
            elif self.s[self.i:self.i + 1] != ")":  # O(1)
                return None  # O(1)

    def atom(self) -> list[str] | None:  # O(len(s))
        s, i = self.s, self.i  # O(1)
        c = s[i:i + 1]  # O(1)
        if c == "(":  # O(1)
            self.i += 1  # O(1)
            v = self.expr()  # O(len(s))
            self.ws()  # O(len(s))
            if v is None or self.s[self.i:self.i + 1] != ")":  # a tuple or something else  # O(1)
                return None  # O(1)
            self.i += 1  # O(1)
            return v  # O(1)
        sm = _STR_OPEN.match(s, i)  # O(1)
        if sm:  # O(1)
            return self.string(sm)  # O(len(s))
        m = _IDENT.match(s, i)  # O(1)
        if not m:  # O(1)
            return None  # O(1)
        j = m.end()  # O(1)
        while True:  # a dotted name  # O(len(s))
            d = re.compile(r"\.[A-Za-z_]\w*").match(s, j)  # O(1)
            if not d:  # O(1)
                break  # O(1)
            j = d.end()  # O(1)
        name = s[i:j]  # O(1)
        self.i = j  # O(1)
        if s[j:j + 1] != "(":  # O(1)
            return self._cap(self.names[name]) if name in self.names else [_UNK]  # O(64)
        a0 = self.i  # O(1)
        args = self.args()  # O(len(s))
        if args is None:  # O(1)
            return None  # O(1)
        if name in ("tempfile.gettempdir", "tempfile.mkdtemp"):  # O(1)
            return self._temp(name, s[a0 + 1:self.i - 1])  # O(len(s))
        if name == "tempfile.TemporaryDirectory":  # its .name is the folder; the object itself is no path  # O(1)
            dn = _DOT_NAME.match(s, self.i)  # O(1)
            if not dn:  # O(1)
                return [_UNK]  # O(1)
            self.i = dn.end()  # O(1)
            return self._temp(name, s[a0 + 1:dn.start() - 1])  # O(len(s))
        last = name.rsplit(".", 1)[-1]  # O(1)
        if last in _PATH_CTORS or name in _JOINS:  # O(1)
            acc = args[0] if args else ["."]  # O(1)
            self.ctor = True  # O(1)
            for a in args[1:]:  # O(len(args))
                acc = self._cross(acc, a, _join1)  # O(64)
            return acc  # O(1)
        if name in ("str", "os.fspath", "fspath") and len(args) == 1:  # O(1)
            return args[0]  # O(1)
        if last in _OSPATH and name.rsplit(".", 1)[0] in ("os.path", "posixpath", "path", name) and len(args) == 1:  # O(1)
            return [_ospath(last, x) for x in args[0]]  # O(64)
        return [_UNK]  # O(1)

    @staticmethod
    def _temp(name: str, raw: str) -> list[str]:  # O(len(raw)) | tempfile's root, or a fresh folder below it
        root = _TEMP[0]  # O(1)
        if root is None:  # O(1)
            return [_UNK]  # O(1)
        if name == "tempfile.gettempdir":  # O(1)
            return [root] if not raw.strip() else [_UNK]  # O(1)
        try:  # O(len(raw))
            call = ast.parse("f(" + raw + ")", mode="eval").body  # O(len(raw))
        except Exception:  # noqa: BLE001  any doubt is unknown | O(1)
            return [_UNK]  # O(1)
        if not isinstance(call, ast.Call) or len(call.args) > 2:  # O(1)
            return [_UNK]  # O(1)
        vals = list(call.args) + [k.value for k in call.keywords if k.arg in ("prefix", "suffix")]  # O(1)
        extra = [k.value for k in call.keywords if k.arg in ("ignore_cleanup_errors", "delete") and name == "tempfile.TemporaryDirectory"]  # O(1)
        if len(vals) + len(extra) != len(call.args) + len(call.keywords) or not all(isinstance(v, ast.Constant) for v in extra):  # O(1)
            return [_UNK]  # O(1)
        for v in vals:  # O(1)
            if not (isinstance(v, ast.Constant) and isinstance(v.value, str)) or any(x in v.value for x in ("/", "\\", "..")):  # O(len(v))
                return [_UNK]  # O(1)
        return [root + "/?"]  # O(1)

    def string(self, sm: re.Match[str]) -> list[str] | None:  # O(len(s)) | a string or f-string literal
        s = self.s  # O(1)
        pre, q = sm.group(1).lower(), sm.group(2)  # O(1)
        j = sm.end()  # O(1)
        start = j  # O(1)
        while j < len(s) and not s.startswith(q, j):  # O(len(s))
            j += 2 if s[j] == "\\" else 1  # O(1)
        if j >= len(s):  # unterminated  # O(1)
            return None  # O(1)
        body = s[start:j]  # O(len(s))
        self.i = j + len(q)  # O(1)
        if "f" not in pre:  # O(1)
            return [body if "r" in pre else re.sub(r"\\(.)", r"\1", body, flags=re.S)]  # O(len(body))
        out = [""]  # O(1)
        k = 0  # O(1)
        while k < len(body):  # O(len(body))
            c = body[k]  # O(1)
            if c in "{}" and body[k + 1:k + 2] == c:  # O(1)
                piece, k = [c], k + 2  # O(1)
            elif c == "{":  # O(1)
                e = _scan_close(body, k)  # O(len(body))
                expr = body[k + 1:e].strip()  # O(len(body))
                piece = self._cap(self.names[expr]) if _IDENT.fullmatch(expr) and expr in self.names else [_UNK]  # O(64)
                k = e + 1  # O(1)
            else:  # O(1)
                m = re.compile(r"[^{}\\]+|\\.?", re.S).match(body, k)  # O(len(body))
                text = m.group(0) if m else c  # O(1)
                k += len(text) if m else 1  # O(1)
                piece = [text if "r" in pre else re.sub(r"\\(.)", r"\1", text, flags=re.S)]  # O(len(text))
            out = self._cross(out, piece, lambda x, y: x + y)  # O(64)
        return out  # O(64)


def _compose_raw(text: str, names: dict[str, list[str]], atom_only: bool = False) -> list[str] | None:  # O(len(text))
    """The values a Python path expression can take (an unknown piece is _UNK), None when it is not understood."""
    return _Comp(text.strip(), names).top(atom_only)  # O(len(text))


def _compose(text: str, names: dict[str, list[str]], atom_only: bool = False, named: bool = False) -> list[str] | None:  # O(len(text))
    """_compose_raw with each value finalised: "/tmp/s/?" for an unknown piece below an absolute prefix, else "?"."""
    r = _compose_raw(text, names, atom_only)  # O(len(text))
    return _uniq([_final(v, named) for v in r]) if r is not None else None  # O(len(r))


_DOT_NAME = re.compile(r"\.name(?![\w(])")  # O(1)
_TD_CALL = re.compile(r"tempfile\.TemporaryDirectory\(")  # O(1)
_WITH = re.compile(r"(?<![\w.])(?:async\s+)?with\s+")  # O(1)
_AUG = r"\s*(?:[-+*/%|&^@]|//|\*\*|<<|>>)?=(?!=)"  # O(1)


def _td_name_ok(code: str, n: str) -> bool:  # O(len(code)) | NAME.name stands only when NAME has one binding, every NAME.name is a read and every other use is .cleanup()
    try:  # O(len(code))
        tree = ast.parse(code)  # O(len(code))
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # O(1)
        return False  # O(1)
    parent = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}  # O(nodes)
    stores = 0  # O(1)
    for node in ast.walk(tree):  # O(nodes)
        if isinstance(node, (ast.Global, ast.Nonlocal)) and n in node.names:  # O(len(names))
            return False  # O(1)
        if any(isinstance(getattr(node, f, None), str) and getattr(node, f) == n for f in ("name", "asname", "arg", "rest")):  # def, class, import-as, except, parameter, match capture  # O(1)
            return False  # O(1)
        if isinstance(node, ast.Attribute) and node.attr == "name" and isinstance(node.value, ast.Name) and node.value.id == n and not isinstance(node.ctx, ast.Load):  # O(1)
            return False  # O(1)
        if not (isinstance(node, ast.Name) and node.id == n):  # O(1)
            continue  # O(1)
        up = parent.get(id(node))  # O(1)
        if not isinstance(node.ctx, ast.Load):  # O(1)
            stores += 1  # O(1)
            if not (isinstance(up, ast.Assign) and len(up.targets) == 1 and up.targets[0] is node):  # O(1)
                return False  # O(1)
        elif not (isinstance(up, ast.Attribute) and up.value is node and up.attr in ("name", "cleanup")):  # O(1)
            return False  # O(1)
        elif up.attr == "cleanup" and not (isinstance(cp := parent.get(id(up)), ast.Call) and cp.func is up):  # O(1)
            return False  # O(1)
    return stores == 1  # O(1)


def _td_value(expr: str) -> list[str] | None:  # O(len(expr)) | the folder of an expression that is exactly one tempfile.TemporaryDirectory(...) call, else None
    expr = expr.strip()  # O(len(expr))
    m = _TD_CALL.match(expr)  # O(1)
    if not m or _scan_close(expr, m.end() - 1) != len(expr) - 1:  # O(len(expr))
        return None  # O(1)
    return _Comp._temp("tempfile.TemporaryDirectory", expr[m.end():-1])  # O(len(expr))


def _with_header(code: str, i: int) -> str:  # O(len(code)) | the text of a `with` header: up to the first `:` at bracket depth 0
    depth, q, j = 0, "", i  # O(1)
    while j < len(code):  # O(len(code))
        c = code[j]  # O(1)
        if q:  # O(1)
            if c == "\\":  # O(1)
                j += 1  # O(1)
            elif c == q:  # O(1)
                q = ""  # O(1)
        elif c in "'\"":  # O(1)
            q = c  # O(1)
        elif c in "([{":  # O(1)
            depth += 1  # O(1)
        elif c in ")]}":  # O(1)
            depth -= 1  # O(1)
        elif c == ":" and depth <= 0:  # O(1)
            break  # O(1)
        j += 1  # O(1)
    return code[i:j]  # O(len(code))


def _split_top(text: str) -> list[str]:  # O(len(text)) | the top-level comma-separated parts
    out: list[str] = []  # O(1)
    q, depth = "", 0  # O(1)
    cur: list[str] = []  # O(1)
    i = 0  # O(1)
    while i < len(text):  # O(len(text))
        c = text[i]  # O(1)
        if q:  # O(1)
            if c == "\\":  # O(1)
                cur.append(c)  # O(1)
                i += 1  # O(1)
                c = text[i] if i < len(text) else ""  # O(1)
            elif c == q:  # O(1)
                q = ""  # O(1)
        elif c in "'\"":  # O(1)
            q = c  # O(1)
        elif c in "([{":  # O(1)
            depth += 1  # O(1)
        elif c in ")]}":  # O(1)
            depth -= 1  # O(1)
        elif c == "," and depth == 0:  # O(1)
            out.append("".join(cur))  # O(len(text))
            cur = []  # O(1)
            i += 1  # O(1)
            continue  # O(1)
        cur.append(c)  # O(1)
        i += 1  # O(1)
    if "".join(cur).strip():  # O(len(text))
        out.append("".join(cur))  # O(len(text))
    return out  # O(len(out))


def _assigned(code: str, lang: str, scan: str | None = None,
              params: list[tuple[int, str, list[str] | None]] | None = None,
              part_out: dict[str, list[str]] | None = None) -> dict[str, list[str]]:  # O(len(code)) | name -> its literals; any other assignment drops it
    scan = code if scan is None else scan  # the text the events are found in (strings and comments masked)  # O(1)
    lits: dict[str, list[str]] = {}  # O(1)
    bad: set[str] = set()  # O(1)
    partial: dict[str, list[str]] = {}  # a name assigned a value with an unknown piece: the values, for a writer's file name only  # O(1)
    events: list[Any] = [(m.start(), _ASSIGN.match(code, m.start())) for m in _ASSIGN.finditer(scan)]  # found in scan, read in code  # O(len(code))
    events += [(m.start(), _FOR.match(code, m.start())) for m in _FOR.finditer(scan)] if lang == "py" else []  # O(len(code))
    tups = [(m.start(), m) for m in _TUP.finditer(scan)] if lang == "py" else []  # tuple unpacking at a statement start  # O(len(code))
    tup_ends = {t[1].end() for t in tups}  # O(len(tups))
    events = [e for e in events if e[1] is not None and not (e[1].re is _ASSIGN and e[1].end() in tup_ends)]  # O(len(events))
    events += [(off, _TUP.match(code, off)) for off, _ in tups]  # found in scan, read in code  # O(len(tups))
    events += [(off, (name, vals)) for off, name, vals in params or []]  # a helper's parameter, at its def line  # O(len(params))
    events += [(m.start(), (m.end(), None, None)) for m in _WITH.finditer(scan)] if lang == "py" else []  # a `with` header, read in code  # O(len(code))
    other: set[str] = set()  # names bound by something other than `NAME = tempfile.TemporaryDirectory()`  # O(1)
    if lang == "py":  # a walrus binds like `=`; an attribute store, an import and a text rebinding make the name unknown (#750)  # O(len(code))
        events += [(m.start(), _WALRUS.match(code, m.start())) for m in _WALRUS.finditer(scan)]  # O(len(code))
        for m in _ATTR_STORE.finditer(scan):  # O(len(code))
            bad.add(m.group(1))  # O(1)
        for m in _TEXT_STORE.finditer(code):  # O(len(code))
            bad.add(next(g for g in m.groups() if g))  # O(1)
        for m in _IMPORT.finditer(scan):  # O(len(code))
            bad.update(_IDENT.findall(m.group(1)))  # O(len(m))
            if "*" in m.group(1):  # any name may be bound  # O(len(m))
                return {}  # O(1)
    events.sort(key=lambda e: e[0])  # O(events * log events)
    for _, m in events:  # O(events)
        known = {k: v for k, v in lits.items() if k not in bad and k not in partial}  # O(len(lits))
        if isinstance(m, tuple) and len(m) == 3:  # a `with` header: `EXPR as NAME` items  # O(1)
            head = _with_header(code, m[0])  # O(len(code))
            if head.lstrip().startswith("("):  # O(1)
                items = [head]  # O(1)
            else:  # O(1)
                items = _split_top(head)  # O(len(head))
            for item in items:  # O(len(items))
                am = re.fullmatch(r"(.*)\s+as\s+([A-Za-z_]\w*)\s*", item, re.S) if not head.lstrip().startswith("(") else None  # O(len(item))
                if am is None:  # no `as`, a tuple target or a parenthesised header: every name after `as` is unknown  # O(1)
                    for t in re.findall(r"\bas\s*\(?\s*([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)", item):  # O(len(item))
                        bad.update(_IDENT.findall(t))  # O(1)
                        other.update(_IDENT.findall(t))  # O(1)
                    continue  # O(1)
                other.add(am.group(2))  # O(1)
                v = _td_value(am.group(1))  # O(len(item))
                if v is None or any(_UNK in x for x in v):  # O(len(v))
                    bad.add(am.group(2))  # O(1)
                else:  # O(1)
                    lits.setdefault(am.group(2), []).extend(x for x in v if x not in lits.get(am.group(2), []))  # O(len(v))
            continue  # O(1)
        if isinstance(m, tuple):  # a helper parameter: the literals of its calls, or unknown  # O(1)
            other.add(m[0])  # O(1)
            if m[1] is None:  # O(1)
                bad.add(m[0])  # O(1)
            else:  # O(1)
                lits.setdefault(m[0], []).extend(v for v in m[1] if v not in lits.get(m[0], []))  # O(len(m[1]))
            continue  # O(1)
        if m.re is _TUP:  # a, b = x, y: each name takes its own value when the counts match, else all are unknown  # O(1)
            names = _IDENT.findall(m.group(1))  # O(1)
            other.update(names)  # O(1)
            parts = _split_top(code[m.end():_stmt_end(code, m.end(), True)])  # O(len(code))
            raws = [_compose_raw(x, known) for x in parts] if len(parts) == len(names) else []  # O(len(parts))
            for n, r in zip(names, raws):  # O(len(names))
                if r is None or any(_UNK in v for v in r):  # O(len(r))
                    bad.add(n)  # O(1)
                else:  # O(1)
                    lits.setdefault(n, []).extend(v for v in r if v not in lits.get(n, []))  # O(len(r))
            bad.update(names[len(raws):])  # O(len(names))
            continue  # O(1)
        if m.re is _FOR:  # for NAME in (literal, ...): the name takes every value  # O(1)
            names = _IDENT.findall(m.group(1))  # O(1)
            other.update(names)  # O(1)
            vals = None  # O(1)
            if len(names) == 1 and _IDENT.fullmatch(m.group(1).strip()) and code[m.end():m.end() + 1] in ("[", "("):  # O(1)
                close = _scan_close(code, m.end())  # O(len(code))
                parts = _split_top(code[m.end() + 1:close])  # O(len(code))
                raws = [_compose_raw(x, known) for x in parts]  # O(len(parts))
                if parts and all(r is not None and all(_UNK not in v for v in r) for r in raws):  # O(len(parts))
                    vals = [v for r in raws if r is not None for v in r]  # O(len(parts))
            if vals is None:  # O(1)
                bad.update(names)  # O(1)
            else:  # O(1)
                lits.setdefault(names[0], []).extend(v for v in vals if v not in lits.get(names[0], []))  # O(len(vals))
            continue  # O(1)
        name = m.group(1)  # O(1)
        td = _td_value(code[m.end():_stmt_end(code, m.end())]) if lang == "py" and not m.group(2) else None  # NAME = tempfile.TemporaryDirectory(...)  # O(len(code))
        if td is not None and not any(_UNK in x for x in td):  # NAME.name is the folder; NAME itself is no path  # O(len(td))
            lits.setdefault(name + ".name", []).extend(x for x in td if x not in lits.get(name + ".name", []))  # O(len(td))
        else:  # O(1)
            other.add(name)  # O(1)
        pp = re.compile(r"(?:pathlib\.)?(?:Path|PurePath)\(").match(code, m.end()) if lang == "py" else None  # O(1)
        pm = _LIT.match(code, pp.end() if pp else m.end())  # O(1)
        vals = None  # O(1)
        if pm and not m.group(2):  # O(1)
            end = pm.end()  # O(1)
            if pp:  # Path('lit') then the closing parenthesis  # O(1)
                cm = re.compile(r"[ \t]*\)").match(code, end)  # O(1)
                end = cm.end() if cm else -1  # O(1)
            tail = code[end:].lstrip(" \t") if end >= 0 else "x"  # O(len(code))
            if not tail or tail[0] in ";\n,)":  # the statement ends here  # O(1)
                vals = [_unq(pm, lang)]  # type: ignore[list-item]  # O(1)
        pv = None  # O(1)
        if vals is None and lang == "py" and not m.group(2):  # a composition of literals and known names  # O(len(code))
            raw = _compose_raw(code[m.end():_stmt_end(code, m.end())], known)  # O(len(code))
            if raw is not None and all(_UNK not in v for v in raw):  # O(len(raw))
                vals = raw  # O(1)
            elif raw is not None and name not in bad:  # a partly known value  # O(1)
                pv = raw  # O(1)
        if pv is not None:  # O(1)
            partial.setdefault(name, []).extend(v for v in pv if v not in partial.get(name, []))  # O(len(pv))
        elif vals is None or None in vals:  # O(1)
            bad.add(name)  # O(1)
        else:  # O(1)
            lits.setdefault(name, []).extend(v for v in vals if v is not None and v not in lits.get(name, []))  # O(len(vals))
    for k in [k for k in lits if k.endswith(".name")]:  # NAME.name holds only while NAME is bound once, never set and no setattr  # O(len(lits) * len(scan))
        n = k[:-5]  # O(1)
        e = re.escape(n)  # O(len(n))
        uses = len(re.findall(r"(?<![\w.])" + e + r"(?!\w)", scan))  # every mention of the object  # O(len(scan))
        plain = len(re.findall(r"(?<![\w.])" + e + r"(?:\s*=\s*tempfile\.TemporaryDirectory\(|\.name(?![\w(])|\.cleanup\()", scan))  # its binding, a read of .name, cleanup()  # O(len(scan))
        if n in other or uses != plain or not _td_name_ok(code, n) or re.search(r"(?<![\w.])" + e + r"\.name(?:" + _AUG + r"|\s*(?:,[^\n()=]*)+=(?!=))|\bfor\s[^\n:]*(?<![\w.])" + e + r"\.name\b|\bas\s+" + e + r"\.name", scan) or re.search(r"\bsetattr\b", scan):  # O(len(scan))
            del lits[k]  # O(1)
    if part_out is not None:  # O(len(partial))
        part_out.update({k: v if _UNK in v else _uniq(lits.get(k, []) + v) for k, v in partial.items() if k not in bad})  # a writer judges every value the name may hold, literals bound before or after too; a wholly unknown one blocks alone  # O(len(partial) * values)
    return {k: v for k, v in lits.items() if k not in bad and k not in partial}  # O(len(lits))


# A call's arguments are parsed from the literal code: (keyword or None, literal text or None when not literal).
Arg = tuple[str | None, str | None]  # O(1)
_ArgFn = Callable[[list[Arg], str], list[str]]  # O(1)


def _parse_args(code: str, pos: int, lang: str, bare: bool, named: bool = False) -> tuple[list[Arg], int]:  # O(len(code) - pos)
    n = len(code)  # O(1)
    i = pos  # O(1)
    while i < n and code[i] in " \t":  # O(n)
        i += 1  # O(1)
    paren = i < n and code[i] == "("  # O(1)
    if paren:  # O(1)
        i += 1  # O(1)
    elif not bare:  # O(1)
        return [], pos  # O(1)
    args: list[Arg] = []  # O(1)

    def at_end(j: int) -> bool:  # O(1)
        if j >= n:  # O(1)
            return True  # O(1)
        return code[j] == ")" if paren else code[j] in ";\n"  # O(1)

    while True:  # O(n)
        while i < n and (code[i] in " \t\r\n" if paren else code[i] in " \t"):  # O(n)
            i += 1  # O(1)
        if at_end(i):  # O(1)
            return args, min(i + 1, n)  # O(1)
        key = None  # O(1)
        m = re.match(r"([A-Za-z_]\w*)\s*(?:=(?!=)|:(?!:))\s*", code[i:i + 80])  # keyword argument  # O(1)
        if m and lang != "js":  # O(1)
            key, i = m.group(1), i + m.end()  # O(1)
        val: str | None = None  # O(1)
        start = i  # O(1)
        j = i  # O(1)
        pm = re.match(r"[rRbBuU]{0,2}(?=['\"])", code[i:i + 3]) if lang == "py" else None  # O(1)
        if pm:  # O(1)
            j = i + pm.end()  # O(1)
        if j < n and code[j] in "'\"`":  # O(1)
            q = code[j]  # O(1)
            k, buf = j + 1, []  # O(1)
            while k < n and code[k] != q:  # O(n)
                if code[k] == "\\" and k + 1 < n:  # O(1)
                    buf.append(code[k + 1])  # O(1)
                    k += 2  # O(1)
                else:  # O(1)
                    buf.append(code[k])  # O(1)
                    k += 1  # O(1)
            text = "".join(buf)  # O(len(buf))
            k += 1  # O(1)
            e = k  # O(1)
            while e < n and code[e] in " \t":  # O(n)
                e += 1  # O(1)
            dyn = (q == "`" and "${" in text) or (q == '"' and lang == "php" and "$" in text) or (
                q == '"' and lang == "pl" and ("$" in text or "@" in text)) or (
                q == '"' and lang == "rb" and "#{" in text)  # O(len(text))
            if (e >= n or code[e] == "," or at_end(e)) and not dyn:  # O(1)
                val, i = text, k  # O(1)
        if val is None:  # not a literal: skip to the next top-level comma  # O(1)
            depth, q = 0, ""  # O(1)
            while i < n:  # O(n)
                c = code[i]  # O(1)
                if q:  # O(1)
                    if c == "\\":  # O(1)
                        i += 1  # O(1)
                    elif c == q:  # O(1)
                        q = ""  # O(1)
                elif c in "'\"`":  # O(1)
                    q = c  # O(1)
                elif c in "([{":  # O(1)
                    depth += 1  # O(1)
                elif c in ")]}":  # O(1)
                    if depth == 0:  # O(1)
                        break  # O(1)
                    depth -= 1  # O(1)
                elif depth == 0 and (c == "," or (not paren and c in ";\n")):  # O(1)
                    break  # O(1)
                i += 1  # O(1)
        if val is None and lang != "py" and _NAMES[0]:  # a bare name: the caller may resolve it to the literals it was assigned  # O(n)
            ident = code[start:i].strip()  # O(n)
            if ident in _NAMES[0]:  # O(1)
                val = _Name(ident)  # O(1)
                val.alts = _NAMES[0][ident]  # O(1)
        if val is None and lang == "py":  # a composition of literals and names: the path, or one with a `?` component  # O(n)
            alts = _compose(code[start:i], {**_NAMES[0], **_PARTS[0]} if named else _NAMES[0], named=named)  # O(n)
            if alts and len(alts) == 1:  # O(1)
                val = None if alts[0] == "?" else alts[0]  # O(1)
            elif alts:  # O(1)
                val = _Name(code[start:i].strip())  # O(1)
                val.alts = alts  # O(1)
        args.append((key, val))  # O(1)
        while i < n and code[i] in " \t":  # O(n)
            i += 1  # O(1)
        if i < n and code[i] == ",":  # O(1)
            i += 1  # O(1)
            continue  # O(1)
        return args, min(i + 1, n) if paren else i  # O(1)


def _pos(args: list[Arg]) -> list[str | None]:  # O(len(args))
    return [v for k, v in args if k is None]  # O(len(args))


def _t(v: str | None) -> str:  # O(1)
    return "?" if not v else v  # O(1)


def _a_arg(i: int) -> _ArgFn:  # O(1)
    def f(args: list[Arg], raw: str) -> list[str]:  # O(len(args))
        p = _pos(args)  # O(len(args))
        return [_t(p[i])] if i < len(p) else ["?"]  # O(1)
    return f  # O(1)


def _a_last(args: list[Arg], raw: str) -> list[str]:  # O(len(args))
    p = _pos(args)  # O(len(args))
    return [_t(p[-1])] if len(p) >= 2 else ["?"]  # O(1)


def _a_all(args: list[Arg], raw: str) -> list[str]:  # O(len(args))
    p = _pos(args)  # O(len(args))
    return [_t(v) for v in p] if p else ["?"]  # O(len(p))


def _a_open(pi: int, mi: int, pk: str = "file", mk: str = "mode") -> _ArgFn:  # O(1)
    def f(args: list[Arg], raw: str) -> list[str]:  # O(len(args))
        p = _pos(args)  # O(len(args))
        kw = {k: v for k, v in args if k}  # O(len(args))
        mode = p[mi] if mi < len(p) else kw.get(mk, "")  # O(1)
        path = p[pi] if pi < len(p) else kw.get(pk)  # O(1)
        if mode is None or any(c in mode for c in "wax+"):  # a mode that is not literal counts as a write  # O(len(mode))
            return [_t(path)]  # O(1)
        return []  # O(1)
    return f  # O(1)


def _a_osopen(args: list[Arg], raw: str) -> list[str]:  # O(len(raw))
    if re.search(r"O_WRONLY|O_RDWR|O_CREAT|O_APPEND|O_TRUNC", raw):  # O(len(raw))
        return [_t((_pos(args) or [None])[0])]  # O(1)
    return []  # O(1)


# ---- a shell command inside interpreter code (os.system, subprocess, child_process, system, backticks)

_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "ash", "fish"})
_PSHELLS = frozenset({"powershell", "pwsh"})
_WRAP = frozenset({"env", "sudo", "doas", "nohup", "time", "command", "exec", "nice", "ionice", "stdbuf", "setsid",
                   "builtin", "timeout", "chroot", "unbuffer", "caffeinate"})
_FIND_W = frozenset({"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"})
_depth = [0]
_LIT = re.compile(r"""[ \t\r\n]*(?:[rRbBuU]{0,2}'((?:[^'\\]|\\.)*)'|[rRbBuU]{0,2}"((?:[^"\\]|\\.)*)"|`((?:[^`\\]|\\.)*)`)""",
                  re.S)  # O(1)


def _unq(m: re.Match[str], lang: str) -> str | None:  # O(len(text)) | a literal's text, None when it interpolates
    text: str = next(g for g in m.groups() if g is not None)  # O(1)
    q = m.group(0).lstrip(" \t\r\n").rstrip()[-1]  # O(1)
    if (q == "`" and "${" in text) or (q == '"' and lang in ("php", "pl") and ("$" in text or "@" in text)) or (
            q == '"' and lang == "rb" and "#{" in text):  # O(len(text))
        return None  # O(1)
    pre = m.group(0).lstrip(" \t\r\n")[:-len(text) - 2].lower() if q != "`" else ""  # the string prefix (r, b, u)  # O(len(text))
    if "r" in pre and lang == "py":  # a raw string keeps its backslashes  # O(1)
        return text  # O(1)
    return _decode_esc(text, lang, q, "b" in pre)  # O(len(text))


_ESC_COMMON = {"n": "\n", "t": "\t", "r": "\r", "f": "\f", "\\": "\\", '"': '"'}  # O(1)
_ESC_NUM = {  # the numeric escapes each language decodes (octal first; a bare \0 only where the language has just that)  # O(1)
    "py": re.compile(r"[0-7]{1,3}|x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}"),
    "pyb": re.compile(r"[0-7]{1,3}|x[0-9A-Fa-f]{2}"),
    "js": re.compile(r"0(?![0-9])|x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|u\{[0-9A-Fa-f]{1,6}\}"),
    "rb": re.compile(r"[0-7]{1,3}|x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}"),
    "php": re.compile(r"[0-7]{1,3}|x[0-9A-Fa-f]{2}|u\{[0-9A-Fa-f]{1,6}\}"),
    "pl": re.compile(r"[0-7]{1,3}|x[0-9A-Fa-f]{2}"),
}
_ESC_TAB = {  # the letter and sign escapes each language decodes to a known character; any other alphanumeric escape is unknown  # O(1)
    "py": {**_ESC_COMMON, "'": "'", "a": "\a", "b": "\b", "v": "\v"},
    "pyb": {**_ESC_COMMON, "'": "'", "a": "\a", "b": "\b", "v": "\v"},
    "js": {**_ESC_COMMON, "'": "'", "b": "\b", "v": "\v", "`": "`"},
    "rb": {**_ESC_COMMON, "s": " ", "a": "\a", "b": "\b", "e": "\x1b", "v": "\v", "`": "`"},
    "php": {**_ESC_COMMON, "v": "\v", "e": "\x1b", "$": "$", "`": "`"},
    "pl": {**_ESC_COMMON, "a": "\a", "b": "\b", "e": "\x1b", "$": "$", "@": "@", "`": "`"},
}


def _decode_esc(text: str, lang: str, q: str, byt: bool = False) -> str | None:  # O(len(text)) | the value of a string literal's text: its escapes decoded (None: an escape that language does not decode to a known character)
    key = "pyb" if byt and lang == "py" else lang  # O(1)
    tab, num = _ESC_TAB.get(key, _ESC_TAB["py"]), _ESC_NUM.get(key, _ESC_NUM["py"])  # O(1)
    out: list[str] = []  # O(1)
    i = 0  # O(1)
    while i < len(text):  # O(len(text))
        c = text[i]  # O(1)
        if c != "\\":  # O(1)
            out.append(c)  # O(1)
            i += 1  # O(1)
            continue  # O(1)
        e = text[i + 1] if i + 1 < len(text) else ""  # O(1)
        if lang in ("rb", "php", "pl") and q == "'":  # a single-quoted string reads only \\ and \'  # O(1)
            out.append(e if e in ("\\", "'") else "\\" + e)  # O(1)
            i += 2  # O(1)
            continue  # O(1)
        m = num.match(text, i + 1)  # O(1)
        if m:  # O(1)
            g = m.group(0)  # O(1)
            if g[0] == "u" and g[1:2] == "{":  # O(1)
                v = int(g[2:-1], 16)  # O(1)
            elif g[0] in "xuU":  # O(1)
                v = int(g[1:], 16)  # O(1)
            else:  # O(1)
                v = int(g, 8)  # O(1)
            if v > 0x10FFFF or (v > 255 and key != "py" and g[0] not in "uU"):  # O(1)
                return None  # O(1)
            out.append(chr(v))  # O(1)
            i = m.end()  # O(1)
        elif e in tab:  # O(1)
            out.append(tab[e])  # O(1)
            i += 2  # O(1)
        elif e == "\n" and lang in ("py", "js", "rb"):  # a line continuation  # O(1)
            i += 2  # O(1)
        elif e and not e.isalnum() and e != "\n":  # an escaped sign: python and php keep the backslash, the others drop it  # O(1)
            out.append(("\\" + e) if lang in ("py", "php") and e not in "$\"'\\" else e)  # O(1)
            i += 2  # O(1)
        else:  # a letter or digit this language does not decode (\a in JS, \u in PHP, \N{..}, \u in bytes)  # O(1)
            return None  # O(1)
    return "".join(out)  # O(len(text))


_WHY: list[str] = []  # O(1) | the reasons the last targets() call recorded for a subprocess call it names "?" (#705)


def _why(reason: str) -> list[str]:  # O(|_WHY|) | record why a subprocess call is unknown; its "?" target
    if reason not in _WHY:  # O(|_WHY|)
        _WHY.append(reason)  # O(1)
    return ["?"]  # O(1)


_ORIGIN: list[tuple[str, list[list[tuple[int, int, int]]]] | None] = [None]  # O(1) | the code the guard received and the rewrites _unaliased made of it, as stages of (old start, old length, new length) (#1503)
_EDITS: list[list[tuple[int, int, int]]] = []  # O(1) | the rewrite stages of the last _unaliased call
_LATE: list[tuple[int, str]] = []  # O(1) | the script-line causes of the last targets() call, kept apart from the explicit _WHY causes: (offset in the code that holds the call, cause)


def _unedit(stages: list[list[tuple[int, int, int]]], pos: int) -> int:  # O(|edits|) | the offset in the code before the rewrites that an offset after them stands for
    for edits in reversed(stages):  # O(stages)
        shift = 0  # O(1)
        for start, old, new in edits:  # O(|edits|)
            at = start + shift  # O(1)
            if pos < at:  # O(1)
                break  # O(1)
            if pos < at + new:  # inside a rewritten word: its start  # O(1)
                pos, shift = at, at - start  # O(1)
                break  # O(1)
            shift += new - old  # O(1)
        pos -= shift  # O(1)
    return pos  # O(1)


def _line_at(code: str, pos: int) -> tuple[int, str]:  # O(len(code)) | the script line a call starts on and its number, counted and quoted in the code targets() received, before the guard's own rewrites (#1503)
    if _ORIGIN[0] is not None:  # O(1)
        code, pos = _ORIGIN[0][0], _unedit(_ORIGIN[0][1], pos)  # O(|edits|)
    start = code.rfind("\n", 0, pos) + 1  # O(len(code))
    end = code.find("\n", pos)  # O(len(code))
    return code.count("\n", 0, pos) + 1, code[start:len(code) if end < 0 else end].strip()  # O(len(code))


def _line_cause(code: str, pos: int) -> str:  # O(len(code)) | the script line of a call, as the cause of its "?" (#1503)
    n, line = _line_at(code, pos)  # O(len(code))
    return f"script line {n}: " + (line[:80] + "..." if len(line) > 80 else line)  # O(len(line))


_EXTRACT = r"\.(?:extractall|extract)\s*\("  # O(1)
_SP_BARE = r"(?<![\w.])(?:subprocess\.)?(?:run|call|check_call|check_output|Popen|getoutput|getstatusoutput)\s*\("  # O(1)
_SITE: list[tuple[int, str] | None] = [None]  # O(1) | (script line number, line) of the call that recorded the first _WHY cause of the last targets() call (#1811)


def _imported_module(code: str, pos: int) -> bool:  # O(len(code)) | the receiver before .extract is a plain name (or the full path of a module) an import binds and no other binding form of the code names (#1503)
    m = re.search(r"(?<![\w.)\]])([^\W\d]\w*(?:\.\w+)*)\s*$", code[max(0, pos - 200):pos])  # O(200)
    if m is None:  # a call or subscript receiver is an archive  # O(1)
        return False  # O(1)
    recv = m.group(1)  # the guard has spelled an alias out as its module path: both readings count  # O(1)
    try:  # O(1)
        tree = ast.parse(code)  # O(len(code))
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # any doubt keeps the archive reading  # O(1)
        return False  # O(1)
    stands: dict[str, set[str]] = {}  # the modules each imported name stands for  # O(1)
    spelled: dict[str, set[str]] = {}  # the paths each imported name can be written as  # O(1)
    others: set[str] = set()  # the names another binding form names  # O(1)
    for x in ast.walk(tree):  # O(|tree|)
        if isinstance(x, ast.Import):  # O(1)
            for a in x.names:  # O(|names|)
                bound = a.asname or a.name.split(".")[0]  # `import a.b` binds a  # O(len(a.name))
                stands.setdefault(bound, set()).add(a.name if a.asname else bound)  # O(1)
                spelled.setdefault(bound, set()).add(a.name)  # O(1)
        elif isinstance(x, ast.ImportFrom):  # O(1)
            pre = "." * x.level + (x.module or "")  # O(len(module))
            for a in x.names:  # O(|names|)
                full = pre + ("." if x.module else "") + a.name  # O(len(full))
                stands.setdefault(a.asname or a.name, set()).add(full)  # O(1)
                spelled.setdefault(a.asname or a.name, set()).add(full)  # O(1)
        elif isinstance(x, ast.Name) and not isinstance(x.ctx, ast.Load):  # O(1)
            others.add(x.id)  # O(1)
        elif isinstance(x, ast.arg):  # O(1)
            others.add(x.arg)  # O(1)
        elif isinstance(x, (ast.Global, ast.Nonlocal)):  # O(1)
            others.update(x.names)  # O(len(names))
        elif not isinstance(x, ast.alias):  # a def, class, except or match target  # O(1)
            others.update(v for v in (getattr(x, "name", None), getattr(x, "rest", None)) if isinstance(v, str))  # O(1)
    names = {b for b in stands if recv == b or recv in spelled[b]}  # O(|stands|)
    return bool(names) and not any(len(stands[n]) > 1 or n in others for n in names) and recv.split(".")[0] not in others  # O(|names|)


_LINK: list[bool] = [False]  # O(1) | did the last targets() call read code or shell text that makes a link (#883)


def makes_link() -> bool:  # O(1) | True when the last targets() call read code or shell text that makes a link
    return _LINK[0]  # O(1)


_MADE: list[tuple[str, str, bool]] = []  # O(1) | the links the last targets() call read: (source, destination, symbolic) (#1242)
_UNREAD: list[bool] = [False]  # O(1) | a link the last targets() call flagged but could not read
_LINK_KEYS = {"py": ("src", "dst"), "php": ("target", "link")}  # O(1) | the keyword names of a link function's source and destination


def links() -> list[tuple[str, str, bool]]:  # O(n) | the links of the last targets() call, in call order; an unreadable one is ("?", "?", True)
    return list(dict.fromkeys(_MADE))  # two patterns may read one call  # O(n)


_COPIED: list[tuple[str, str, bool]] = []  # O(1) | the Python moves and link-keeping copies the last targets() call read: (source, destination, into: a destination folder receives the source) (#1278)
_SHELLED: list[tuple[str, str, str]] = []  # O(1) | the shell moves and link-keeping copies code ran: ("move" or "copy", source, destination) (#1286)
_FROM_CODE: list[int] = [0]  # O(1) | above 0 while shell text or argv run from code is read (#1286)


def copies() -> list[tuple[str, str, bool]]:  # O(n) | the moves and link-keeping copies of the last targets() call, in call order; more than _MOVED_CAP: one unread record
    found = list(dict.fromkeys(_COPIED))  # O(n)
    return [("?", "?", False)] if len(found) > _MOVED_CAP else found  # O(1)


def _move_links(start: int, d: str | None) -> None:  # O(links * len(d)) | the links from `start` on were made in folder d (None: unknown)
    for i in range(start, len(_MADE)):  # O(links)
        src, dst, sym = _MADE[i]  # O(1)
        if not sym or d is None:  # a relative symbolic source is read from the link's folder  # O(1)
            src = _in_dir(d, src)  # O(len(d) + len(src))
        _MADE[i] = (src, _in_dir(d, dst), sym)  # O(len(d) + len(dst))


def _move_records(copy_start: int, start: int, d: str | None) -> None:  # O(copies * len(d)) | the shell moves from those two starts on ran in folder d (None: unknown) (#1286)
    for i in range(copy_start, len(_COPIED)):  # O(copies)
        a, b, into = _COPIED[i]  # O(1)
        _COPIED[i] = (_in_dir(d, a), _in_dir(d, b), into)  # O(len(d) + len(a) + len(b))
    for i in range(start, len(_SHELLED)):  # O(moves)
        name, a, b = _SHELLED[i]  # O(1)
        _SHELLED[i] = (name, _in_dir(d, a), _in_dir(d, b))  # O(len(d) + len(a) + len(b))


def _argv_moves(c: str, w: list[str]) -> None:  # O(len(w) * |options| + sources) | record a mv, or a cp/rsync that keeps links, that code runs: each source and the destination (#1286)
    if c not in ("mv", "cp", "rsync"):  # O(1)
        return  # O(1)
    opts, ops = guard_files._parse([c] + w[1:], c)  # O(len(w) * |options|)
    if c != "mv":  # a move always keeps links  # O(1)
        long, short = (("--recursive", "--archive", "--no-dereference"), "rRaPd") if c == "cp" else (("--archive", "--links"), "al")  # O(1)
        if not any(k in long or (len(k) == 1 and k in short) for k, _ in opts):  # O(len(opts))
            return  # O(1)
    dest = None if c == "rsync" else guard_files._val(opts, "t", "--target-directory")  # rsync -t keeps times  # O(len(opts))
    if dest is None:  # the last operand is the destination  # O(1)
        if len(ops) < 2:  # O(1)
            return  # O(1)
        ops, dest = ops[:-1], ops[-1]  # O(len(ops))
    name = "move" if c == "mv" else "copy"  # O(1)
    for src in ops:  # O(sources)
        _SHELLED.append((name, src, dest))  # O(1)
        _COPIED.append((src, dest, True))  # O(1)


def _argv_links(c: str, w: list[str]) -> bool:  # O(len(w) * |options| + sources * destinations) | record the links of ln, link or cp; True when it names any
    if c not in ("ln", "link", "cp"):  # O(1)
        return False  # O(1)
    words = ["cp" if c == "cp" else "ln"] + w[1:]  # `link A B` is `ln A B`  # O(len(w))
    sym = any(a in ("--symbolic", "--symbolic-link") or (a.startswith("-") and not a.startswith("--") and "s" in a) for a in w[1:])  # O(len(w))
    srcs = guard_files.link_sources(words)  # O(len(w) * |options|)
    dests = guard_files.targets(words) if srcs else []  # O(len(w) * |options|)
    made = [(s, d, sym) for s in srcs for d in dests]  # O(sources * destinations)
    _MADE.extend(made)  # O(len(made))
    return bool(made)  # O(1)


def _call_link(name: str, lang: str, args: list[Arg], raw: str) -> None:  # O(64 * len(args) + len(raw)) | record the link a call of a link function makes: (source, destination, ...)
    sym = "ymlink" in name or name.startswith("ln_s")  # symlink, ensureSymlink, createSymlink, FileUtils.ln_s*  # O(len(name))
    inner = raw.strip()  # O(len(raw))
    inner = inner[1:-1] if inner.startswith("(") else inner  # O(len(raw))
    splat = any(x.lstrip().startswith(("*", "...", "@")) for x in _split_top(inner))  # a splat or a list moves the positions  # O(len(raw))
    for combo in _expand(args):  # O(64)
        p = _pos(combo)  # O(len(args))
        kw = {k: v for k, v in combo if k}  # O(len(args))
        ks, kd = _LINK_KEYS.get(lang, (None, None))  # O(1)
        src = _t(kw[ks] if ks in kw else (p[0] if p else None))  # O(1)
        dst = _t(kw[kd] if kd in kw else (p[1] if len(p) > 1 else None))  # O(1)
        if splat:  # O(1)
            src = dst = "?"  # O(1)
        if ("src_dir_fd" in kw or "relative" in kw or name == "ln_sr") and not _is_abs(src):  # read from another folder  # O(1)
            src = "?"  # O(1)
        if ("dir_fd" in kw or "dst_dir_fd" in kw) and not _is_abs(dst):  # O(1)
            dst = "?"  # O(1)
        _MADE.append((src, dst, sym))  # O(1)


def _path_link(name: str, lit: str | None, args: list[Arg]) -> None:  # O(len(args)) | Path.symlink_to, hardlink_to: the receiver is the link; link_to: the argument is
    p = _pos(args)  # O(len(args))
    other = _t(p[0] if p else dict(a for a in args if a[0]).get("target"))  # O(len(args))
    here = lit if lit is not None else "?"  # O(1)
    _MADE.append((here, other, False) if name == "link_to" else (other, here, name == "symlink_to"))  # O(1)


_PY_COPIES = frozenset(("copy", "copy2", "copyfile", "copytree"))  # O(1) | they keep a symbolic link only when told, a hard link never
_PY_INTO = frozenset(("move", "copy", "copy2"))  # O(1) | a destination folder receives the source under its own name
_MOVED_CAP = 256  # links moves may add in one code text; more: unreadable | O(1)


def _third_arg(call: str) -> str | None:  # O(len(call)) | the text of the third top-level argument of a call's argument text "(a, b, c)", else None
    depth, cur = 0, ""  # O(1)
    parts: list[str] = []  # O(1)
    for ch in call[1:]:  # O(len(call))
        if ch in "([{":  # O(1)
            depth += 1  # O(1)
        elif ch in ")]}":  # O(1)
            depth -= 1  # O(1)
            if depth < 0:  # O(1)
                break  # O(1)
        if ch == "," and depth == 0:  # O(1)
            parts.append(cur)  # O(1)
            cur = ""  # O(1)
        else:  # O(1)
            cur += ch  # O(1)
    parts.append(cur)  # O(1)
    return parts[2].strip() if len(parts) > 2 and parts[2].strip() else None  # O(1)


def _keeps_links(name: str, call: str) -> bool:  # O(len(call)) | does this copy call (its argument text) copy a symbolic link as a link?
    key, follows = ("symlinks", "False|0") if name == "copytree" else ("follow_symlinks", "True|1")  # O(1)
    kw = re.search(r"(?<![\w.])" + key + r"\s*=(?!=)\s*", call)  # O(len(call))
    if not kw:  # the defaults: copytree follows links, so do copy, copy2 and copyfile; a third positional argument of copytree is symlinks  # O(1)
        third = _third_arg(call) if name == "copytree" else None  # O(len(call))
        return third is not None and not re.match(r"\s*\w+\s*=(?!=)", third) and not re.fullmatch(r"(?:False|0)", third)  # O(len(third))
    return not re.match(r"(?:" + follows + r")\s*(?:[,)]|$)", call[kw.end():])  # O(len(call))


def _as_named(old: str, d: str) -> str:  # O(parts * len(d) + parts * len(old)) | the absolute move source `old` as the relative link path `d` spells it: the longest of d, or of a folder of d, that old ends with (the shell's folder is not known here); else old (#1286)
    if not _is_abs(old) or _is_abs(d):  # O(1)
        return old  # O(1)
    parts, low = d.split("/"), old.lower()  # O(len(d) + len(old))
    lead = next((i for i, p in enumerate(parts) if p not in ("", ".", "..")), len(parts))  # leading '..' and '.' parts name no folder of old  # O(parts)
    heads = ("/".join(parts[:k]) for k in range(len(parts), lead, -1))  # O(parts * len(d))
    return next((h for h in heads if low.endswith("/" + "/".join(parts[lead:len(h.split("/"))]).lower())), old)  # O(parts * len(old))


def _globbed(made: list[tuple[str, str, bool]], a: str) -> list[str]:  # O(links * parts^2) | the shell move source `a`, and each link path or folder of one that it matches as a glob (#1286)
    if "*" not in a and "[" not in a:  # O(len(a))
        return [a]  # O(1)
    pat = posixpath.normpath(a.replace(os.sep, "/")).split("/")  # O(len(a))
    found = [a]  # a name may hold a bracket  # O(1)
    for _, dst, _ in made:  # O(links)
        d = posixpath.normpath(dst.replace(os.sep, "/"))  # O(len(d))
        parts = d.split("/")  # O(len(d))
        for k in range(1, len(parts) + 1):  # O(parts)
            n = min(k, len(pat))  # O(1)
            tail = pat[len(pat) - n:]  # O(parts)
            if k > len(pat) and (_is_abs(a) or not _is_abs(d)):  # only a relative glob names the end of a longer, absolute link path  # O(1)
                continue  # O(1)
            if k < len(pat) and (not _is_abs(a) or _is_abs(d) or all(not p.strip("*") for p in tail)):  # an absolute glob over a relative link must share more than bare stars  # O(parts)
                continue  # O(1)
            if all(fnmatch.fnmatchcase(x.lower(), p.lower()) for x, p in zip(parts[k - n:k], tail)):  # O(len(d) + len(a))
                found.append("/".join(parts[:k]))  # O(len(d))
    return _uniq(found)  # O(len(found))


def _renamed(made: list[tuple[str, str, bool]], name: str, a: str, b: str) -> list[tuple[str, str, bool]]:  # O(links * parts * (len(a) + len(b) + len(d))) | the links `made` again under their new names after `name` takes a to b
    copy = name in _PY_COPIES  # O(1)
    kept = [t for t in made if t[2] or not copy]  # O(links)
    if "?" in a or "?" in b:  # O(len(a) + len(b))
        return [("?", b, sym) for _, _, sym in kept]  # O(links)
    old = posixpath.normpath(a.replace(os.sep, "/"))  # O(len(a))
    base = posixpath.basename(old)  # O(len(a))
    into = _join(b, base) if name in _PY_INTO and base not in ("", ".", "..") else None  # O(len(a) + len(b))
    out: list[tuple[str, str, bool]] = []  # O(1)
    for src, dst, sym in kept:  # O(links)
        d = posixpath.normpath(dst.replace(os.sep, "/"))  # O(len(d))
        here = _as_named(old, d)  # O(parts * (len(d) + len(old)))
        if _is_abs(d) and not _is_abs(here):  # a relative source spelled with leading '..' or '.' parts still ends the absolute link path  # O(1)
            here = "/".join(here.split("/")[next((i for i, p in enumerate(here.split("/")) if p not in ("", ".", "..")), 0):])  # O(len(here))
        low, o = d.lower(), here.lower()  # a file system may ignore case, as the judge's alias keys do  # O(len(d) + len(old))
        rel = not _is_abs(here) and _is_abs(d)  # O(1)
        folder = o.rstrip("/") + "/"  # O(len(old))
        if low == o or (rel and low.endswith("/" + o)):  # O(len(d))
            out.append((src, b, sym))  # O(1)
            if into is not None:  # O(1)
                out.append((src, into, sym))  # O(1)
        elif low.startswith(folder) or (rel and "/" + folder in low):  # a link below the folder  # O(len(d))
            cut = low.find("/" + folder) + 1 if not low.startswith(folder) else 0  # O(len(d))
            rest = d[cut + len(folder):]  # O(len(d))
            out.append((src, _join(b, rest), sym))  # O(len(b) + len(rest))
            if into is not None:  # O(1)
                out.append((src, _join(into, rest), sym))  # O(len(into) + len(rest))
    return out  # O(len(out))


def _py_moves(code: str, scan: str, first: int, at: list[int], lang: str, shelled: list[tuple[int, tuple[str, str, str]]]) -> None:  # O(calls * (len(code) + 64 * links)) | a link this code made, then renamed, moved or copied as a link (by a Python call, or a shell move it runs: `shelled`, with the call's offset), is made again at its new name (#1263, #1286)
    if len(_MADE) == first:  # O(1)
        return  # O(1)
    calls: list[tuple[Any, ...]] = []  # (offset, name, the ( of a Python call, its Path receiver, the ends of a shell move)  # O(1)
    if lang == "py":  # O(1)
        calls = [(m.start(), m.group(1) or m.group(2), m.end() - 1, None, None) for m in re.finditer(_PY_MOVE, scan)]  # O(len(code))
        for m in re.finditer(r"\.\s*(rename|replace)\s*\(", scan):  # O(len(code))
            path = re.search(_PY_PATH, code[max(0, m.start() - 400):m.start()])  # O(1)
            if path:  # O(1)
                calls.append((m.start(), "Path." + m.group(1), m.end() - 1, path.group(2), None))  # O(1)
    calls.extend((pos, name, None, None, (a, b)) for pos, (name, a, b) in shelled)  # O(moves)
    added = 0  # O(1)
    for pos, name, paren, recv, ends in sorted(calls, key=lambda c: c[0]):  # a later move sees an earlier one's names  # O(calls * log calls)
        args: list[Arg] = []  # O(1)
        if ends is None:  # O(1)
            args, end = _parse_args(code, paren, "py", False)  # O(len(code))
            if name in _PY_COPIES and not _keeps_links(name, scan[paren:end]):  # O(len(code))
                continue  # O(1)
        links = list(zip(at, _MADE[first:]))  # O(links)
        made = list(dict.fromkeys(t for o, t in links if o < pos or (ends is not None and o == pos)))  # only links made before this call; one shell text makes and moves  # O(links)
        seen = {t for o, t in links if o <= pos}  # O(links)
        for combo in _expand(args) if ends is None else [args]:  # O(64)
            if ends is not None:  # O(1)
                a, b = ends  # O(1)
            elif recv is None:  # O(1)
                a, b = _py_ends(combo)  # O(len(args))
            else:  # Path(a).rename(b)  # O(1)
                p = _pos(combo)  # O(len(args))
                a, b = recv, _t(p[0] if p else dict(x for x in combo if x[0]).get("target"))  # O(len(args))
            sources = [a] if ends is None else _globbed(made, a)  # the shell expands a glob  # O(links * parts^2)
            for t in [t for s in sources for t in _renamed(made, name, s, b)]:  # O(sources * links)
                if t in seen:  # O(1)
                    continue  # O(1)
                if added >= _MOVED_CAP:  # O(1)
                    _UNREAD[0] = True  # O(1)
                    return  # O(1)
                seen.add(t)  # O(1)
                _MADE.append(t)  # O(1)
                at.append(pos)  # O(1)
                added += 1  # O(1)


def _py_copies(code: str, scan: str, mark: Callable[[int], None]) -> None:  # O(calls * len(code)) | record each module call that moves, or copies with links kept; Path.rename and replace are recorded by _py_methods (#1278)
    for m in re.finditer(_PY_MOVE, scan):  # O(len(code))
        name, paren = m.group(1) or m.group(2), m.end() - 1  # O(1)
        args, end = _parse_args(code, paren, "py", False)  # O(len(code))
        if name in _PY_COPIES and not _keeps_links(name, scan[paren:end]):  # O(len(code))
            continue  # O(1)
        for combo in _expand(args):  # O(64)
            a, b = _py_ends(combo)  # O(len(args))
            if not _fresh_source(a, code[paren:end]):  # a file tempfile made holds no link  # O(len(code))
                _COPIED.append((a, b, name in _PY_INTO))  # O(1)
        mark(m.start())  # O(links)


def _py_links(code: str, scan: str, mark: Callable[[int], None]) -> None:  # O(len(code) * calls) | record os.symlink / os.link calls; any other use of those names is unreadable
    read: set[int] = set()  # where the name of a read call ends  # O(1)
    for m in re.finditer(_PY_LINK_CALL, scan):  # O(len(code))
        args, end = _parse_args(code, m.end() - 1, "py", False)  # O(len(code))
        _call_link(m.group(1), "py", args, code[m.end() - 1:end])  # O(len(code))
        read.add(m.end(1))  # O(1)
        mark(m.start())  # O(links)
    if any(m.end() not in read for m in re.finditer(r"\bos\s*\.\s*(?:symlink|link)\b|\.\s*(?:symlink|link)\b(?=\s*\()", scan)):  # o.symlink(...), l = os.link; x.link as an attribute read is no link  # O(len(code))
        _UNREAD[0] = True  # O(1)
    imports = list(re.finditer(_PY_IMPORT + r"(?:\s+as\b)?", scan))  # O(len(code))
    inside = {m.start() + n.start() for m in imports for n in re.finditer(r"\b(?:symlink|link)\b", m.group(0))}  # O(len(code))
    names: set[str] = set()  # O(1)
    for m in imports:  # O(imports)
        for n in re.finditer(r"\b(symlink|link)\b(\s+as\b)?", m.group(0)):  # O(len(m))
            if n.group(2):  # another name stands for it  # O(1)
                _UNREAD[0] = True  # O(1)
            else:  # O(1)
                names.add(n.group(1))  # O(1)
    for name in names:  # an imported name: every other use is a read call, and there is one  # O(2)
        uses = [m.end() for m in re.finditer(r"(?<![\w.])" + name + r"(?!\w)", scan) if m.start() not in inside]  # O(len(code))
        if not uses or any(u not in read for u in uses):  # O(uses)
            _UNREAD[0] = True  # O(1)


def _unquoted(code: str, lang: str) -> str:  # O(len(code)) | JS or Ruby code with comments and strings blanked (same offsets)
    def blank(m: re.Match[str]) -> str:  # O(len(m)) | a string keeps its quotes
        t = m.group(0)  # O(len(m))
        if m.lastindex:  # O(1)
            return t  # O(1)
        q = t[0] if t[0] in "'\"`" else ""  # O(1)
        return q + re.sub(r"[^\n]", " ", t[len(q):len(t) - len(q)]) + q  # O(len(m))

    return re.sub(_TEXT[lang], blank, code)  # O(len(code))


def _js_refs(code: str) -> None:  # O(len(code) * names) | a link function passed on uncalled, or renamed, is an unread link
    scan = _unquoted(code, "js")  # O(len(code))
    spans = [m.span() for m in re.finditer(_JS_UNPACK, scan)]  # O(len(code))
    unread = False  # O(1)
    for m in re.finditer(_JS_REF, scan):  # O(len(code))
        key = re.match(r"\s*:", scan[m.end():])  # O(len(code))
        if any(a <= m.start() < b for a, b in spans):  # O(spans)
            called = re.search(r"(?<![\w$])" + re.escape(m.group(0)) + r"\s*\(", scan)  # O(len(code))
            unread |= bool(key or re.match(r"\s+as\b", scan[m.end():])) or not called  # O(len(code))
        elif not (key and scan[:m.start()].rstrip().endswith(("{", ","))):  # `{ symlink: true }` is a key  # O(len(code))
            unread = True  # O(1)
    if unread:  # O(1)
        _LINK[0] = _UNREAD[0] = True  # O(1)


def _flag_unread(start: int) -> None:  # O(links) | the links from `start` on with neither end read are unknown
    for i in range(start, len(_MADE)):  # O(links)
        if _MADE[i][:2] == ("?", "?"):  # O(1)
            _MADE[i] = ("?", "?", True)  # O(1)


def _rb_included(code: str, mark: Callable[[int], None]) -> None:  # O(len(code) * calls) | after `include FileUtils`, bare ln / ln_s / symlink calls make links
    scan = _unquoted(code, "rb")  # O(len(code))
    inc = re.search(r"(?<![\w.:])include\b[ \t(]*(?:::)?FileUtils\b", scan)  # O(len(code))
    if inc is None:  # O(1)
        return  # O(1)
    for m in re.finditer(_RB_BARE, scan):  # O(len(code))
        if m.start() < inc.end() or re.search(r"\bdef\s+$", scan[:m.start()]):  # O(len(code))
            continue  # O(1)
        args, end = _parse_args(code, m.end(), "rb", True)  # O(len(code))
        start = len(_MADE)  # O(1)
        _call_link(m.group(0), "rb", args, code[m.end():end])  # O(len(code))
        _flag_unread(start)  # O(links)
        _LINK[0] = True  # O(1)
        mark(m.start())  # O(links)


def unresolved() -> str:  # O(1) | the first explicit reason the last targets() call recorded for a "?", else the script line of the first code run that has one (its earliest call), "" when none
    return _WHY[0] if _WHY else _LATE[0][1] if _LATE else ""  # O(1)


def call_site() -> tuple[int, str] | None:  # O(1) | (line number, line) of the call that recorded unresolved()'s explicit cause in the last targets() call, else None
    return _SITE[0]  # O(1)


_CODE: list[str | None] = [None]  # O(1) | the Python code in hand, for the list names and sys.executable it reads (#780)
_SP_FUNCS = frozenset(("run", "call", "check_call", "check_output", "Popen", "getoutput", "getstatusoutput"))  # O(1)
_DYN_NAMES = frozenset(("globals", "locals", "vars", "exec", "eval", "setattr", "__import__", "compile", "getattr", "delattr"))  # O(1)


def _bound(tree: ast.AST) -> dict[str, int]:  # O(|tree|) | how often each name is bound anywhere in the code
    n: dict[str, int] = {}  # O(1)
    for x in ast.walk(tree):  # O(|tree|)
        names: list[str] = []  # O(1)
        if isinstance(x, ast.Name) and not isinstance(x.ctx, ast.Load):  # O(1)
            names = [x.id]  # O(1)
        elif isinstance(x, ast.arg):  # O(1)
            names = [x.arg]  # O(1)
        elif isinstance(x, ast.alias):  # O(1)
            names = [(x.asname or x.name).split(".")[0]]  # O(1)
        elif isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):  # O(1)
            names = [x.name]  # O(1)
        elif isinstance(x, ast.ExceptHandler) and x.name:  # O(1)
            names = [x.name]  # O(1)
        elif isinstance(x, (ast.MatchAs, ast.MatchStar)) and x.name:  # O(1)
            names = [x.name]  # O(1)
        elif isinstance(x, ast.MatchMapping) and x.rest:  # O(1)
            names = [x.rest]  # O(1)
        elif isinstance(x, (ast.Global, ast.Nonlocal)):  # O(1)
            names = list(x.names)  # O(1)
        for i in names:  # O(1)
            n[i] = n.get(i, 0) + 1  # O(1)
    return n  # O(|tree|)


def _sp_trust(tree: ast.AST, bound: dict[str, int]) -> set[str]:  # O(|tree|) | the names that stand for subprocess or one of its functions: bound once, by an import
    ok: set[str] = set()  # O(1)
    for x in ast.walk(tree):  # O(|tree|)
        if isinstance(x, ast.Import):  # O(1)
            ok.update(a.name for a in x.names if a.name == "subprocess" and a.asname is None and bound.get("subprocess") == 1)  # O(1)
        elif isinstance(x, ast.ImportFrom) and x.module == "subprocess" and not x.level:  # O(1)
            ok.update(a.name for a in x.names if a.asname is None and a.name in _SP_FUNCS and bound.get(a.name) == 1)  # O(1)
    return ok  # O(|tree|)


def _own_names(code: str) -> set[str]:  # O(|tree|) | in code that names no subprocess, the names it binds exactly once, by a module-level def, async def or class, and no other way: a bare call of one is no subprocess call (#1811)
    if any(w in code for w in ("subprocess", "importlib", "__import__")):  # a base, a default value or a string may run one with no call spelled out  # O(len(code))
        return set()  # O(1)
    try:  # O(1)
        tree = ast.parse(code)  # O(len(code))
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # any doubt keeps the call a subprocess call  # O(1)
        return set()  # O(1)
    for x in ast.walk(tree):  # O(|tree|)
        if isinstance(x, ast.Name) and x.id in _DYN_NAMES or isinstance(x, ast.Attribute) and x.attr in _DYN_NAMES:  # code that binds or runs names by text  # O(1)
            return set()  # O(1)
        if isinstance(x, ast.ImportFrom) and any(a.name == "*" for a in x.names):  # a star import may bind any name  # O(|names|)
            return set()  # O(1)
        if isinstance(x, ast.Attribute) and (x.attr in _REBIND_ATTRS or x.attr.startswith("__") and x.attr.endswith("__")):  # module objects rebind names by text  # O(1)
            return set()  # O(1)
        if isinstance(x, ast.Import) and any(a.name.split(".")[0] in _REBIND_MODS for a in x.names):  # O(|names|)
            return set()  # O(1)
        if isinstance(x, ast.ImportFrom) and (x.module or "").split(".")[0] in _REBIND_MODS:  # O(1)
            return set()  # O(1)
    top = [x.name for x in tree.body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not x.decorator_list]  # a decorator may return any function  # O(|body|)
    bound = _bound(tree)  # O(|tree|)
    return {i for i in top if bound.get(i) == 1}  # O(|body|)


def _def_name_offsets(code: str) -> set[int] | None:  # O(len(code)) | where each def's name starts, however wide the space after def; None when the code does not parse (#1811)
    try:  # O(1)
        tree = ast.parse(code)  # O(len(code))
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # O(1)
        return None  # O(1)
    starts = [0] + [m.end() for m in re.finditer(r"\r\n|\r|\n", code)]  # where each line starts, as the parser counts lines  # O(len(code))
    head = re.compile(r"(?:async(?:[ \t\f]|\\\r?\n|\\\r)+)?def(?:[ \t\f]|\\\r?\n|\\\r)+")  # O(1)
    out: set[int] = set()  # O(1)
    for x in ast.walk(tree):  # O(|tree|)
        if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)):  # O(1)
            line = code[starts[x.lineno - 1]:starts[x.lineno] if x.lineno < len(starts) else len(code)]  # O(len(line))
            at = starts[x.lineno - 1] + len(line.encode()[:x.col_offset].decode(errors="ignore"))  # col_offset counts UTF-8 bytes  # O(len(line))
            m = head.match(code, at)  # O(1)
            if m is not None:  # O(1)
                out.add(m.end())  # O(1)
    return out  # O(|tree|)


def _sp_call(x: ast.AST | None, trust: set[str]) -> bool:  # O(1) | is x a call of a subprocess function?
    if not isinstance(x, ast.Call):  # O(1)
        return False  # O(1)
    f = x.func  # O(1)
    if isinstance(f, ast.Attribute):  # O(1)
        return isinstance(f.value, ast.Name) and f.value.id == "subprocess" and f.attr in _SP_FUNCS and "subprocess" in trust  # O(1)
    return isinstance(f, ast.Name) and f.id in _SP_FUNCS and f.id in trust  # O(1)


_REBIND_ATTRS = frozenset(("getattr", "setattr", "modules", "f_globals", "f_locals"))  # O(1)
_REBIND_MODS = frozenset(("__main__", "builtins", "inspect", "gc", "importlib", "ctypes"))  # O(1)


@functools.lru_cache(maxsize=32)
def _py_facts(code: str) -> tuple[dict[str, list[str]], bool]:  # O(|tree|) | (list names bound once to a literal list or tuple of strings, sys.executable readable) (#780)
    try:  # O(len(code))
        tree = ast.parse(code)  # O(len(code))
    except (SyntaxError, ValueError, RecursionError):  # O(1)
        return {}, False  # O(1)
    parent: dict[int, ast.AST] = {}  # O(1)
    for x in ast.walk(tree):  # O(|tree|)
        if isinstance(x, ast.Name) and x.id in _DYN_NAMES:  # code that binds or runs names by text: nothing is readable  # O(1)
            return {}, False  # O(1)
        if isinstance(x, ast.ImportFrom) and any(a.name == "*" for a in x.names):  # O(1)
            return {}, False  # O(1)
        if isinstance(x, ast.Attribute) and x.attr.startswith("__") and x.attr.endswith("__"):  # sys.__dict__[...] = ... rebinds by text  # O(1)
            return {}, False  # O(1)
        if isinstance(x, ast.Attribute) and (x.attr in _DYN_NAMES or x.attr in _REBIND_ATTRS):  # module objects rebind names by text  # O(1)
            return {}, False  # O(1)
        if isinstance(x, ast.Import) and any(a.name.split(".")[0] in _REBIND_MODS for a in x.names):  # O(|names|)
            return {}, False  # O(|names|)
        if isinstance(x, ast.ImportFrom) and (x.module or "").split(".")[0] in _REBIND_MODS:  # O(1)
            return {}, False  # O(1)
        for c in ast.iter_child_nodes(x):  # O(1)
            parent[id(c)] = x  # O(1)
    bound = _bound(tree)  # O(|tree|)
    trust = _sp_trust(tree, bound)  # O(|tree|)
    lists: dict[str, list[str]] = {}  # O(1)
    for x in ast.walk(tree):  # O(|tree|)
        if (isinstance(x, ast.Assign) and len(x.targets) == 1 and isinstance(x.targets[0], ast.Name)
                and isinstance(x.value, (ast.List, ast.Tuple)) and bound.get(x.targets[0].id) == 1
                and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in x.value.elts)):  # O(|elts|)
            lists[x.targets[0].id] = [e.value for e in x.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]  # O(|elts|)
    for x in ast.walk(tree):  # every other use is a subprocess call's first argument or a `*` splat in a list  # O(|tree|)
        if isinstance(x, ast.Name) and x.id in lists and isinstance(x.ctx, ast.Load):  # O(1)
            p = parent.get(id(x))  # O(1)
            ok = (isinstance(p, ast.Starred) and isinstance(parent.get(id(p)), (ast.List, ast.Tuple))) or (
                isinstance(p, ast.Call) and _sp_call(p, trust) and p.args and p.args[0] is x)  # O(1)
            if not ok:  # O(1)
                del lists[x.id]  # O(1)
    for x in ast.walk(tree):  # an attribute name or a string equal to a list name may reach it through a module object  # O(|tree|)
        if (isinstance(x, ast.Attribute) and x.attr in lists) or (isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value in lists):  # O(1)
            return {}, False  # O(1)
    sysok = False  # O(1)
    if bound.get("sys") == 1:  # O(1)
        sysok = any(isinstance(x, ast.Import) and any(a.name == "sys" and a.asname is None for a in x.names) for x in ast.walk(tree))  # O(|tree|)
        sysok = sysok and not any(isinstance(x, ast.Attribute) and x.attr == "executable" and not isinstance(x.ctx, ast.Load)
                                  for x in ast.walk(tree))  # O(|tree|)
    return lists, sysok  # O(1)


def _facts() -> tuple[dict[str, list[str]], bool]:  # O(|tree|) | _py_facts of the Python code in hand
    return _py_facts(_CODE[0]) if _CODE[0] is not None else ({}, False)  # O(|tree|)


def _bare_list(raw: str) -> list[str] | None:  # O(len(raw)) | the list a subprocess call's first argument names, when it is a readable list name
    m = re.match(r"\s*\(?\s*([A-Za-z_]\w*)\s*(?=[,)\n]|$)", raw)  # O(len(raw))
    return _facts()[0].get(m.group(1)) if m else None  # O(len(raw))


def _elem(part: str, lang: str) -> str | None:  # O(len(part)) | one argv element's literal value, None when it is not a literal
    if lang == "py" and part.strip() == "sys.executable" and _facts()[1]:  # O(len(part))
        return "python3"  # O(1)
    m = _LIT.match(part)  # O(len(part))
    if m and not part[m.end():].strip():  # O(len(part))
        return _unq(m, lang)  # O(len(part))
    if lang == "py":  # a name bound only to one literal, or a composition of literals (#705)  # O(1)
        r = _compose_raw(part.strip(), _NAMES[0])  # O(len(part))
        if r is not None and len(r) == 1 and _UNK not in r[0]:  # O(len(r[0]))
            return r[0]  # O(1)
    return None  # O(1)


def _cmd_words(raw: str, lang: str) -> tuple[list[str], list[int]] | None:  # O(len(raw)) | the command words and their kinds: 0 a literal, 1 one word that is not a literal ("?"), 2 any number of words; None when unreadable
    s = raw.lstrip(" \t\r\n")  # O(len(raw))
    if s.startswith("("):  # O(1)
        s = s[1:]  # O(len(raw))
    words: list[str] = []  # O(1)
    kinds: list[int] = []  # O(1)
    if lang == "py":  # a list name bound once stands for its list (#780)  # O(len(raw))
        nm = re.match(r"([A-Za-z_]\w*)\s*(?=[,)\n]|$)", s)  # O(len(s))
        known = _facts()[0].get(nm.group(1)) if nm else None  # O(len(s))
        if nm and known is not None:  # O(1)
            words, kinds = list(known), [0] * len(known)  # O(len(known))
            s = s[nm.end():].lstrip(" \t")  # O(len(s))
            if s.startswith(","):  # O(1)
                s = s[1:]  # O(len(s))
            elif s and s[0] not in ");\n":  # O(1)
                return None  # O(1)
            return (words, kinds) if words else None  # the rest are options  # O(1)
    while True:  # O(len(raw))
        s = s.lstrip(" \t\r\n")  # O(len(s))
        if not s or s[0] in ");":  # O(1)
            break  # O(1)
        if s[0] == "[":  # the argv list  # O(1)
            j = _scan_close(s, 0)  # O(len(s))
            if j >= len(s):  # O(1)
                return None  # O(1)
            parts = _split_top(s[1:j])  # O(len(s))
            if parts and not parts[-1].strip():  # a trailing comma  # O(1)
                parts.pop()  # O(1)
            for part in parts:  # O(len(s))
                p = part.strip()  # O(len(part))
                if not p:  # O(1)
                    return None  # O(1)
                if p.startswith("*") and lang == "py":  # a splat of a readable list is its words (#780)  # O(len(p))
                    inner = p[1:].strip()  # O(len(p))
                    flat = _facts()[0].get(inner) if re.fullmatch(r"[A-Za-z_]\w*", inner) else None  # O(len(p))
                    if flat is None and inner.startswith("[") and _scan_close(inner, 0) == len(inner) - 1:  # O(len(p))
                        sub = [q.strip() for q in _split_top(inner[1:-1])]  # O(len(p))
                        if sub and not sub[-1]:  # O(1)
                            sub.pop()  # O(1)
                        vals = [None if (not q or q.startswith("*")) else _elem(q, lang) for q in sub]  # O(len(p))
                        flat = None if any(x is None for x in vals) else [x for x in vals if x is not None]  # O(len(p))
                    if flat is not None:  # O(1)
                        words.extend(flat)  # O(len(flat))
                        kinds.extend([0] * len(flat))  # O(len(flat))
                        continue  # O(1)
                v = None if p.startswith("*") else _elem(p, lang)  # O(len(p))
                words.append("?" if v is None else v)  # O(1)
                kinds.append(2 if p.startswith("*") else int(v is None))  # an unpacked list: any number of words  # O(1)
            s = s[j + 1:].lstrip(" \t")  # O(len(s))
            if s.startswith("+"):  # the list + more words: any number of words  # O(1)
                words.append("?")  # O(1)
                kinds.append(2)  # O(1)
                break  # O(1)
            if s and s[0] not in ",);\n":  # the list is part of another expression (a slice, a method call)  # O(1)
                return None  # O(1)
        else:  # O(1)
            m = _LIT.match(s)  # O(len(s))
            nxt = s[m.end():].lstrip(" \t") if m else ""  # O(len(s))
            v = _unq(m, lang) if m and (not nxt or nxt[0] in ",);\n") else None  # O(len(s))
            if v is not None and m:  # O(1)
                words.append(v)  # O(1)
                kinds.append(0)  # O(1)
                s = s[m.end():]  # O(len(s))
            elif words and re.match(r"\{|\w+\s*(?:=(?!=)|:(?!:))|function\b|async\b|\(|\w+\s*=>|\)", s):  # options  # O(1)
                break  # O(1)
            elif not words:  # the program, or the shell string, is not a literal (#705)  # O(1)
                return ["?"], [1]  # O(1)
            else:  # O(1)
                return None  # O(1)
        s = s.lstrip(" \t")  # O(len(s))
        if s.startswith(","):  # O(1)
            s = s[1:]  # O(len(s))
        else:  # O(1)
            break  # O(1)
    return (words, kinds) if words else None  # O(1)


def _runs_code(c: str) -> bool:  # O(1) | an interpreter whose inline code _eval_code reads
    return _PY.match(c) is not None or c in _NODE or c in ("ruby", "php", "perl")  # O(1)


def _known(w: str) -> bool:  # O(len(w))
    c = _cmd(w)  # O(len(w))
    return (c in guard_files.COMMANDS or c in COMMANDS or c in _SHELLS or c in _PSHELLS or c in ("find", "xargs", "eval")
            or _PY.match(c) is not None)  # O(1)


def _shell(text: str, cd: bool = True) -> list[str]:  # O(len(text) * |commands|) | the paths shell text writes; cd: a later relative target after cd, pushd or popd is unknown (#750)
    out, moved = _shell1(text, False, cd)  # O(len(text) * |commands|)
    return out  # O(1)


def _is_cd(words: list[str]) -> bool:  # O(len(words)) | does the command change the shell's folder?
    k = 0  # O(1)
    while k < len(words) and (_cmd(words[k]) in ("command", "builtin", "{") or words[k] in guard_lex._CONTROL or re.match(r"[A-Za-z_]\w*=", words[k])):  # O(w)
        k += 1  # O(1)
    if k < len(words) and _cmd(words[k]) == "eval":  # eval text that holds a cd moves the folder  # O(len(words))
        n, nc, ns = len(_MADE), len(_COPIED), len(_SHELLED)  # O(1)
        moved = _shell1(" ".join(words[k + 1:]), False, True)[1]  # O(len(words))
        del (_MADE[n:], _COPIED[nc:], _SHELLED[ns:])  # _argv already recorded the eval text's links and moves  # O(links)
        return moved  # O(1)
    return k < len(words) and _cmd(words[k]) in ("cd", "pushd", "popd", "chdir")  # O(1)


def _shell1(text: str, moved: bool, cd: bool) -> tuple[list[str], bool]:  # O(len(text) * |commands|) | (the paths, whether a folder change came before the end)
    out: list[str] = []  # O(1)

    def add(items: list[str]) -> None:  # O(len(items))
        for t in items:  # O(len(items))
            m = _in_dir(None, t) if moved else t  # O(len(t))
            if m == "?" and t != "?":  # O(1)
                _why("shell text changes folder (cd, pushd, popd)")  # O(1)
            out.append(m)  # O(1)

    for seg in guard_lex.split(text):  # O(len(text))
        words = ["?" if d else w for w, d in zip(seg.words, seg.dyn)]  # O(w)
        if words and seg.dyn[0]:  # a command that is not literal  # O(1)
            out.append("?")  # O(1)
        n, nc, ns = len(_MADE), len(_COPIED), len(_SHELLED)  # O(1)
        add(_argv(words))  # O(w)
        if moved:  # O(1)
            _move_links(n, None)  # O(links)
            _move_records(nc, ns, None)  # O(copies)
        for r in seg.redirects:  # O(redirects)
            if r.op.startswith(("<<", "<")) and r.op != "<>":  # O(1)
                continue  # O(1)
            if r.op == ">&" and (r.target.isdigit() or r.target == "-"):  # an fd duplicate  # O(1)
                continue  # O(1)
            t = r.target  # O(1)
            if any(c in t for c in "$`") or t.startswith("~"):  # O(len(t))
                out.append("?")  # O(1)
            elif guard_files._real(t):  # O(len(t))
                add([t])  # O(1)
        for body in list(seg.bodies) + ([seg.subshell] if seg.subshell else []):  # O(bodies)
            sub, m2 = _shell1(body, moved, cd)  # O(len(body))
            out.extend(sub)  # O(len(sub))
            moved = moved or m2  # a folder change inside ( ) or { } is not undone  # O(1)
        if cd and _is_cd(words):  # O(w)
            moved = True  # O(1)
    return _uniq(out), moved  # O(len(out))


def _argv(words: list[str]) -> list[str]:  # O(len(words) * |options|) | the paths one command (decoded words) writes
    while words and words[0] in guard_lex._CONTROL:  # a control word (then, do, !, ...) before the command word  # O(w)
        words = words[1:]  # O(w)
    if not words:  # O(1)
        return []  # O(1)
    k = 0  # O(1)
    if _cmd(words[0]) in _WRAP or re.match(r"[A-Za-z_]\w*=", words[0]):  # skip a wrapper and its options  # O(1)
        k = next((i for i in range(1, len(words)) if _known(words[i]) and not words[i].startswith("-")), len(words))  # O(w)
        if k == len(words):  # O(1)
            first = next((x for x in words[1:] if not x.startswith("-") and not re.match(r"[A-Za-z_]\w*=", x)), None)  # O(w)
            return ["?"] if first == "?" else []  # a wrapper whose program is not a literal (#705)  # O(1)
    w = words[k:]  # O(w)
    c = _cmd(w[0])  # O(1)
    if _FROM_CODE[0]:  # O(1)
        _argv_moves(c, w)  # O(len(w) * |options|)
    maker = c in ("ln", "link") or (c in ("cp", "install", "rsync") and any(  # a link maker  # O(w)
            re.fullmatch(r"--(?:link(?:-dest.*|s)?|symbolic-link)|-[A-Za-z]*l[A-Za-z]*" + ("|-[A-Za-z]*s[A-Za-z]*|-[A-Za-z]*[rRaPd][A-Za-z]*|--(?:recursive|archive|no-dereference)" if c == "cp" else "|-[A-Za-z]*a[A-Za-z]*|--archive" if c == "rsync" else ""), a)
            for a in w[1:]))  # O(w)
    if maker:  # O(1)
        _LINK[0] = True  # O(1)
    if not _argv_links(c, w) and maker and not (c == "rsync" and any(a.startswith("--link-dest") for a in w[1:])):  # O(w * |options|)
        _UNREAD[0] = True  # O(1)
    if c == "xargs" or (c == "find" and any(a in _FIND_W or a == "?" for a in w)):  # find: a word that is not a literal may be an action (#705)  # O(w)
        return ["?"]  # O(1)
    if "?" in w[1:-1] and (c in _SHELLS or c in _PSHELLS or _runs_code(c)):  # such a word before the last may be -c and its code (#705)  # O(w)
        return ["?"]  # O(1)
    if c == "eval":  # O(1)
        return _shell(" ".join(w[1:]))  # O(w)
    if c in _SHELLS or c in _PSHELLS:  # O(1)
        for i, a in enumerate(w[1:], 1):  # O(w)
            if a.lower() in ("-c", "-command", "-lc", "-ec", "-ic", "-cl") and i + 1 < len(w):  # O(1)
                return _shell(w[i + 1])  # O(len(w[i + 1]))
        return []  # O(1)
    out: list[str] = []  # O(1)
    if c in guard_files.COMMANDS:  # O(1)
        out.extend(guard_files.targets(w))  # O(w)
    out.extend(_targets(w))  # O(w)
    return _uniq(out)  # O(len(out))


_SRC: list[str | None] = [None]  # O(1) | the code in hand, any language (#750)
_CALL_FN: list[str] = [""]  # O(1) | the function name of the call being read


def _a_sh(args: list[Arg], raw: str, lang: str = "py") -> list[str]:  # O(len(raw)) | os.system, subprocess.run, ...
    whole = raw  # O(1)
    if lang == "php" and _CALL_FN[0] == "proc_open" and raw[:1] == "(":  # the command is its first argument; the others are descriptors and the folder  # O(len(raw))
        raw = "(" + _split_top(raw[1:-1])[0] + ")"  # O(len(raw))
    found = _cmd_words(raw, lang)  # O(len(raw))
    if found is None or _depth[0] >= 4:  # O(1)
        if lang != "py" and _call_dir(args, lang, whole)[0]:  # O(len(raw))
            return _why("subprocess folder option (cwd, chdir, proc_open cwd) is not followed")  # O(1)
        return ["?"]  # O(1)
    words, kinds = found  # O(1)
    if kinds[0]:  # the program, or the shell string, is not a literal (#705)  # O(1)
        return _why("subprocess program is not a string literal")  # O(1)
    k = next((i for i, x in enumerate(kinds) if x), -1)  # the first argument that is not a literal  # O(w)
    cause = f"subprocess argument {k + 1} is not a string literal"  # the program is argument 1  # O(1)
    if 2 in kinds:  # an unpacked list or a `+` tail: any words, -c CODE too  # O(w)
        return _why(cause)  # O(1)
    named, d = _call_dir(args, lang, whole)  # O(len(args))
    prev = _CALL_DIR[0]  # O(1)
    if named:  # O(1)
        _CALL_DIR[0] = None if prev is None or d is None else _join(prev, d)  # O(len(d))
    _depth[0] += 1  # O(1)
    _FROM_CODE[0] += 1  # O(1)
    made, copied, shelled = len(_MADE), len(_COPIED), len(_SHELLED)  # O(1)
    sh = _CALL_FN[0] in ("getoutput", "getstatusoutput") or any(
        v != "False" and v != "0" for v in re.findall(r"\bshell\s*=\s*(\w+)", raw))  # shell=True: words[0] is shell text  # O(len(raw))
    try:  # O(1)
        out = _shell(words[0]) if len(words) == 1 or sh else _argv(words)  # O(len(raw))
    finally:  # O(1)
        _depth[0] -= 1  # O(1)
        _FROM_CODE[0] -= 1  # O(1)
        _CALL_DIR[0] = prev  # O(1)
    if "?" in out and k >= 0:  # O(len(out))
        _why(cause)  # O(1)
    if named:  # O(len(out))
        _move_links(made, d)  # O(links)
        _move_records(copied, shelled, d)  # O(copies)
        moved = [_in_dir(d, t) for t in out]  # O(len(out))
        if any(m == "?" and t != "?" for m, t in zip(moved, out)):  # O(len(out))
            _why("subprocess cwd= is not a string literal" if lang == "py" else "subprocess folder option (cwd, chdir, proc_open cwd) is not followed")  # O(1)
        out = _uniq(moved)  # O(len(out))
    return out  # O(1)


def _call_dir(args: list[Arg], lang: str, raw: str = "") -> tuple[bool, str | None]:  # O(len(args) + len(raw)) | does a call name a folder, and its folder (None: not followed) (#728, #750)
    if lang != "py":  # O(1)
        src = _SRC[0] or ""  # O(1)
        if lang == "js":  # a cwd option in the call or in any object of the code (process.cwd() is a read)  # O(len(src))
            hit = re.search(r"(?<![.\w$])cwd\s*(?::|(?=[,}]))|[\"'`]cwd[\"'`]|\bprocess\s*\.\s*chdir\b", raw + "\n" + src)  # O(len(src))
        elif lang in ("rb", "pl"):  # O(1)
            hit = re.search(r"\bchdir\b", raw + "\n" + src)  # O(len(src))
        elif lang == "php":  # proc_open's fourth argument, or chdir()  # O(len(src))
            parts = _split_top(raw[1:-1]) if _CALL_FN[0] == "proc_open" and raw[:1] == "(" else []  # O(len(raw))
            hit = (len(parts) > 3 and parts[3].strip().lower() != "null") or re.search(r"\bchdir\s*\(", src)  # O(len(src))
        else:  # O(1)
            hit = None  # O(1)
        return (True, None) if hit else (False, "")  # O(1)
    for k, v in args:  # O(len(args))
        if k == "cwd":  # O(1)
            if not isinstance(v, str) or not v or _UNK in v or v.startswith("~"):  # O(len(v))
                return True, None  # O(1)
            return True, v  # O(1)
    return False, ""  # O(1)


def _in_dir(d: str | None, t: str) -> str:  # O(len(d) + len(t)) | target t of a call that runs in folder d (None: unknown) (#728)
    if t == "?" or _is_abs(t) or t.startswith("~") or "$" in t or "`" in t:  # O(len(t))
        return t  # O(1)
    if d is None:  # O(1)
        return "?"  # O(1)
    r = _join(d, t)  # O(len(d) + len(t))
    return _dirp(r) if t.endswith("/") else r  # an extraction folder keeps its slash  # O(len(r))


def _a_sh_rb(args: list[Arg], raw: str) -> list[str]:  # O(len(raw))
    return _a_sh(args, raw, "rb")  # O(len(raw))


def _a_sh_php(args: list[Arg], raw: str) -> list[str]:  # O(len(raw))
    return _a_sh(args, raw, "php")  # O(len(raw))


def _a_sh_pl(args: list[Arg], raw: str) -> list[str]:  # O(len(raw))
    return _a_sh(args, raw, "pl")  # O(len(raw))


def _a_sh_js(args: list[Arg], raw: str) -> list[str]:  # O(len(raw))
    return _a_sh(args, raw, "js")  # O(len(raw))


def _a_unknown(args: list[Arg], raw: str) -> list[str]:  # O(1) | a call that runs a program the code names indirectly
    return ["?"]  # O(1)


def _a_tick(lang: str) -> _ArgFn:  # O(1) | a backtick or %x command: its text is shell
    def f(args: list[Arg], raw: str) -> list[str]:  # O(len(raw))
        text = raw[1:-1] if raw[:1] == "`" and raw[-1:] == "`" else raw  # O(1)
        if "#{" in text or "${" in text or "$(" in text and lang != "rb":  # O(len(text))
            return ["?"]  # O(1)
        if _depth[0] >= 4:  # O(1)
            return ["?"]  # O(1)
        _FROM_CODE[0] += 1  # O(1)
        try:  # O(1)
            return _shell(text)  # O(len(text))
        finally:  # O(1)
            _FROM_CODE[0] -= 1  # O(1)
    return f  # O(1)


def _a_perl_open(args: list[Arg], raw: str) -> list[str]:  # O(len(args)) | open(FH, '>f'), open(FH, '>', 'f')
    p = _pos(args)  # O(len(args))
    if len(p) >= 3:  # O(1)
        mode, path = p[1], p[2]  # O(1)
        if mode is None or any(c in mode for c in ">+|"):  # O(len(mode))
            return [_t(path)] if mode is None or "|" not in mode else ["?"]  # O(1)
        return []  # O(1)
    if len(p) == 2:  # O(1)
        spec = p[1]  # O(1)
        if spec is None:  # O(1)
            return ["?"]  # O(1)
        spec = spec.strip()  # O(len(spec))
        if "|" in spec:  # a pipe to or from a command  # O(len(spec))
            return ["?"]  # O(1)
        if spec[:1] in (">", "+"):  # O(1)
            return [spec.lstrip(">+<& \t") or "?"]  # O(len(spec))
        return []  # O(1)
    return ["?"] if p and None in p else []  # O(1)


_RENAMES = frozenset(("rename", "renames", "replace", "move"))  # O(1) | the calls whose source is written too


def _temp_call(value: ast.AST, name: str) -> str:  # O(1) | the name a call of `name` or `tempfile.name` relies on ("tempfile" or `name`), "" when the node is no such call
    if not isinstance(value, ast.Call):  # O(1)
        return ""  # O(1)
    f = value.func  # O(1)
    if isinstance(f, ast.Attribute):  # O(1)
        return "tempfile" if f.attr == name and isinstance(f.value, ast.Name) and f.value.id == "tempfile" else ""  # O(1)
    return name if isinstance(f, ast.Name) and f.id == name else ""  # O(1)


@functools.lru_cache(maxsize=8)  # one parse per code text, however many renames it holds  # O(1)
def _bindings(code: str) -> tuple[dict[str, int] | None, frozenset[str]]:  # O(|tree|) | (how often each name is a store target, None for unreadable code; the source texts a tempfile call made: a name bound once by mkstemp or mktemp, and `F.name` of a NamedTemporaryFile bound once) (#1276)
    try:  # O(1)
        tree = ast.parse(code)  # O(len(code))
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # nothing is exempt  # O(1)
        return None, frozenset()  # O(1)
    stores: dict[str, int] = {}  # assignment, tuple, for, with-as, walrus targets  # O(1)
    others: set[str] = set()  # parameters, imports, definitions, except and match names  # O(1)
    temps: dict[str, str] = {}  # the name a tempfile call made -> the name that call relies on  # O(1)
    files: dict[str, str] = {}  # O(1)
    good: set[str] = set()  # names bound by `import tempfile` or `from tempfile import n`  # O(1)
    good_alias: set[int] = set()  # O(1)
    renamed: set[str] = set()  # the F of an `F.name = ...`  # O(1)
    for x in ast.walk(tree):  # O(|tree|)
        if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):  # O(1)
            stores[x.id] = stores.get(x.id, 0) + 1  # O(1)
        elif isinstance(x, ast.Attribute) and x.attr == "name" and isinstance(x.ctx, ast.Store) and isinstance(x.value, ast.Name):  # O(1)
            renamed.add(x.value.id)  # O(1)
        elif isinstance(x, ast.arg):  # O(1)
            others.add(x.arg)  # O(1)
        elif isinstance(x, (ast.Import, ast.ImportFrom)):  # O(len(names))
            for a in x.names:  # O(len(names))
                if a.asname is None and ((isinstance(x, ast.Import) and a.name == "tempfile") or (isinstance(x, ast.ImportFrom) and x.module == "tempfile" and not x.level)):  # O(1)
                    good.add(a.name)  # O(1)
                    good_alias.add(id(a))  # O(1)
        elif isinstance(x, ast.alias):  # O(1)
            if id(x) in good_alias:  # O(1)
                continue  # O(1)
            others.add(x.asname or x.name.split(".")[0])  # O(len(name))
        elif isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)) or isinstance(x, (ast.MatchAs, ast.MatchStar)):  # O(1)
            others.add(x.name or "")  # O(1)
        elif isinstance(x, ast.MatchMapping):  # O(1)
            others.add(x.rest or "")  # O(1)
        if isinstance(x, ast.Assign) and len(x.targets) == 1:  # O(1)
            t, v = x.targets[0], x.value  # O(1)
            if isinstance(t, ast.Tuple) and len(t.elts) == 2 and isinstance(t.elts[0], ast.Name) and isinstance(t.elts[1], ast.Name) and _temp_call(v, "mkstemp"):  # fd, NAME = mkstemp(...)  # O(1)
                temps[t.elts[1].id] = _temp_call(v, "mkstemp")  # O(1)
            elif isinstance(t, ast.Name):  # NAME = mkstemp(...)[1], NAME = mktemp(...), F = NamedTemporaryFile(...)  # O(1)
                if _temp_call(v, "mktemp"):  # O(1)
                    temps[t.id] = _temp_call(v, "mktemp")  # O(1)
                elif isinstance(v, ast.Subscript) and _temp_call(v.value, "mkstemp") and isinstance(v.slice, ast.Constant) and v.slice.value == 1:  # O(1)
                    temps[t.id] = _temp_call(v.value, "mkstemp")  # O(1)
                elif _temp_call(v, "NamedTemporaryFile"):  # O(1)
                    files[t.id] = _temp_call(v, "NamedTemporaryFile")  # O(1)
        elif isinstance(x, ast.withitem) and isinstance(x.optional_vars, ast.Name) and _temp_call(x.context_expr, "NamedTemporaryFile"):  # O(1)
            files[x.optional_vars.id] = _temp_call(x.context_expr, "NamedTemporaryFile")  # O(1)
    once = lambda n: stores.get(n) == 1 and n not in others  # O(1)
    real = lambda n: n in good and n not in stores and n not in others  # the tempfile name is bound by its import and nothing else  # O(1)
    return stores, frozenset([n for n, r in temps.items() if once(n) and real(r)] + [n + ".name" for n, r in files.items() if once(n) and n not in renamed and real(r)])  # O(names)


def _fresh(code: str) -> frozenset[str]:  # O(len(code)) once per code | the source texts of a rename that a tempfile call made
    return _bindings(code)[1]  # O(1)


def _a_py_dest(args: list[Arg], raw: str) -> list[str]:  # O(len(args)) | a copy or link writes its destination; a rename or move its source too: literal, partial, or `?` unless a tempfile made it (#1263, #1276)
    out = _a_arg(1)(args, raw)  # O(len(args))
    if _CALL_FN[0] in _RENAMES:  # O(1)
        src = _py_ends(args)[0]  # O(len(args))
        if not _fresh_source(src, raw):  # O(len(code))
            out = [src] + out  # O(1)
    return out  # O(1)


def _fresh_source(src: str, raw: str) -> bool:  # O(len(code)) | is the unreadable source src of the call with argument text raw one a tempfile call made?
    if "?" not in src:  # O(len(src))
        return False  # O(1)
    first = (_split_top(raw[1:-1])[0] if raw[:1] == "(" and _split_top(raw[1:-1]) else "").strip()  # O(len(raw))
    first = re.sub(r"^(?:src|old)\s*=\s*", "", first)  # O(len(first))
    return re.sub(r"\s+", "", first) in _fresh(_SRC[0] or "")  # O(len(code))


def _py_ends(args: list[Arg]) -> tuple[str, str]:  # O(len(args)) | the source and destination of a rename, move or copy call
    p = _pos(args)  # O(len(args))
    kw = {k: v for k, v in args if k}  # O(len(args))
    src = p[0] if p else kw.get("src", kw.get("old"))  # O(1)
    dst = p[1] if len(p) > 1 else kw.get("dst", kw.get("new"))  # O(1)
    return _t(src), _t(dst)  # O(1)


_PY_OPEN = r"(?<![\w.])open\s*\("  # O(1)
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
_PY_IMPORT = r"\bimport\b(?:\s*\([^()]*|[^\n;]*)\b(?:symlink|link)\b"  # O(1) | an import naming a link function, a parenthesised list over several lines too
_LINKS: dict[str, str] = {  # O(1) | code that makes a link: a call of a link function (readlink, unlink, islink never match)
    "py": r"(?<![\w.])(?:os\.)?(?:symlink|link)\s*\(|\.\s*(?:symlink_to|hardlink_to|link_to)\s*\(|\.\s*(?:symlink|link)\b|" + _PY_IMPORT,
    "js": r"(?<![\w$])(?:link|symlink|ensureSymlink|ensureLink|createSymlink|createLink)(?:Sync)?\s*\(",
    "rb": r"\bFile\.(?:symlink|link)\b|" + _RB_FU + r"(?:cp_lr|ln\w*|link|symlink)\b",
    "php": _PHP + r"(?:symlink|link)\s*\(",
    "pl": r"(?<![\w$@%>:])(?:symlink|link)\b",
}
_PY_LINK_CALL = r"(?<![\w.])(?:os\.)?(symlink|link)\s*\("  # O(1)
_JS_NAMES = r"(?:symlink(?:Sync)?|linkSync|(?:ensure|create)(?:Symlink|Link)(?:Sync)?)(?![\w$])"  # O(1) | link function names no plain data goes by
_JS_REF = (r"(?<![\w$])" + _JS_NAMES + r"(?!\s*\()|(?:(?<![\w$])(?:fs|fsp|fse|promises)|"  # O(1) | one of them uncalled, or `link` of an fs module
           r"\brequire\s*\(\s*['\"](?:node:)?(?:fs|fs/promises|fs-extra)['\"]\s*\))\s*\.\s*link(?![\w$])(?!\s*\()")
_JS_UNPACK = r"\{[^{}]*\}(?=\s*=(?![=>]))|\bimport\s*\{[^{}]*\}"  # O(1) | a destructuring pattern or an import list
_RB_BARE = r"(?<![\w.:$@])(?:ln_sf|ln_sr|ln_s|ln|symlink)(?![\w?!:])(?=\(|[ \t]+[\w'\":$@\[*])"  # O(1) | a FileUtils link called after `include FileUtils`
_TEXT = {  # O(1) | comments and strings; the string a require() names is kept
    "js": r"(\brequire\s*\(\s*(?:'[^'\n]*'|\"[^\"\n]*\"))|//[^\n]*|/\*[\s\S]*?\*/|'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"|`(?:\\.|[^`\\])*`",
    "rb": r"#[^\n]*|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"",
}
_PATH_LINKS = ("symlink_to", "hardlink_to", "link_to")  # O(1)
_PY_PATH = r"(?:Path|PurePath|PosixPath|WindowsPath)\(\s*(['\"])((?:(?!\1).)*)\1\s*\)\s*$"
_PY_MOVE = _PYP + r"(rename|renames|replace|move|copy)\s*\(|(?<![\w])(?:\w+\.)*(copyfile|copy2|copytree)\s*\("  # O(1) | the calls that give a link a new name


def _receiver(code: str, pos: int, named: bool = False) -> list[str] | None:  # O(300 * len(code)) | the values of the Path expression ending at pos
    """The longest single atom (a name, Path(...), (a / b)) ending right before the `.method` at pos, composed; a string
    literal is no Path, a receiver that is not understood is None."""
    j = pos  # O(1)
    while j > 0 and code[j - 1] in " \t\r\n":  # O(len(code))
        j -= 1  # O(1)
    for k in range(max(0, j - 300), j):  # O(300)
        c = code[k]  # O(1)
        if not (c == "(" or c.isalpha() or c == "_") or (k > 0 and (code[k - 1].isalnum() or code[k - 1] in "_.")):  # O(1)
            continue  # O(1)
        if _STR_OPEN.match(code, k):  # O(1)
            continue  # O(1)
        r = _compose_raw(code[k:j], {**_NAMES[0], **_PARTS[0]} if named else _NAMES[0], True)  # O(len(code))
        if r is not None:  # an object this knows nothing about (gzip, a call) keeps the module-function reading  # O(1)
            return None if all(v == _UNK for v in r) else _uniq([_final(v, named) for v in r])  # O(len(r))
    return None  # O(1)


def _str_name(code: str, pos: int) -> bool:  # O(len(code)) | is the receiver ending at pos a name bound only to str values?
    """`s = 'see X'; s.replace('X', 'Y')` is str.replace, no move: the bare name's every assignment is a single string
    literal, f-string, os.path.join(...) or str(...) term; a for loop, an augmented or any other binding keeps it a Path."""
    rm = re.search(r"(?<![\w.)\]])([A-Za-z_]\w*)\s*$", code[:pos])  # O(len(code))
    if not rm:  # O(1)
        return False  # O(1)
    name = rm.group(1)  # O(1)
    if re.search(r"(?<![\w.])for\s+[\w\s,()]*?\b" + name + r"\b[\w\s,()]*?\s+in\s", code):  # O(len(code))
        return False  # O(1)
    binds = [m for m in _ASSIGN.finditer(code) if m.group(1) == name]  # O(len(code))
    if not binds:  # O(1)
        return False  # O(1)
    for m in binds:  # O(binds)
        rhs = code[m.end():_stmt_end(code, m.end())].strip()  # O(len(code))
        if m.group(2) or not (_STR_OPEN.match(rhs) or re.match(r"(?:os\.path\.join|os\.fspath|str)\s*\(", rhs)):  # O(1)
            return False  # O(1)
        if _compose_raw(rhs, {}, True) is None:  # more than one term: `'a' / p` is a Path  # O(len(rhs))
            return False  # O(1)
    return True  # O(1)


_PATH_CALL = r"(?:pathlib\.)?(?:Path|PurePath|PosixPath|WindowsPath)\s*\("  # O(1)
_LAST_NAME = re.compile(r"(?<![\w.)\]])([A-Za-z_]\w*)$")  # O(1)


@functools.lru_cache(maxsize=8)  # O(1)
def _assigns(code: str) -> dict[str, list[tuple[str | None, int]]]:  # O(len(code)) once per code | each assigned name's (augmented operator, where the right side starts)
    found: dict[str, list[tuple[str | None, int]]] = {}  # O(1)
    for m in _ASSIGN.finditer(code):  # O(len(code))
        found.setdefault(m.group(1), []).append((m.group(2), m.end()))  # O(1)
    return found  # O(1)


def _path_arg(code: str, pos: int) -> str | None:  # O(len(code)) | when the receiver ending at pos is a Path(...) call, or a name bound once to one, the text of that call's arguments, else None (#1276)
    j = pos  # O(1)
    while j > 0 and code[j - 1] in " \t\r\n":  # O(len(code))
        j -= 1  # O(1)
    call = None  # O(1)
    nm = _LAST_NAME.search(code, max(0, j - 200), j)  # O(1)
    if nm:  # O(1)
        binds = _assigns(code).get(nm.group(1), [])  # O(1)
        stores = _bindings(code)[0]  # O(1)
        if len(binds) == 1 and not binds[0][0] and (stores is None or stores.get(nm.group(1)) == 1):  # O(1)
            call = code[binds[0][1]:_stmt_end(code, binds[0][1])].strip()  # O(len(statement))
    elif code[j - 1:j] == ")":  # O(1)
        for m in reversed(list(re.finditer(r"(?<![\w.])" + _PATH_CALL, code[:j]))):  # O(len(code))
            if _scan_close(code, m.end() - 1) == j - 1:  # O(len(code))
                call = code[m.start():j]  # O(1)
                break  # O(1)
    m = re.match(_PATH_CALL, call or "")  # O(1)
    if call is None or not m or _scan_close(call, m.end() - 1) != len(call) - 1:  # O(len(call))
        return None  # O(1)
    return call[m.end():-1].strip()  # O(len(call))


def _py_methods(code: str, scan: str | None = None, mark: Callable[[int], None] = lambda pos: None, late: list[tuple[int, str]] | None = None) -> list[str]:  # O(len(code))
    scan = code if scan is None else scan  # O(1)
    out: list[str] = []  # O(1)
    for m in re.finditer(r"\.\s*(write_text|write_bytes|touch|unlink|open|rename|replace|symlink_to|hardlink_to|link_to)\s*\(", scan):  # O(len(code))
        name = m.group(1)  # O(1)
        seen, first_out, held = len(_WHY), len(out), len(_LATE)  # O(1)
        if re.search(r"\b(?:os|shutil)\s*$", code[max(0, m.start() - 12):m.start()]):  # a module function, matched by name  # O(1)
            if name in _PATH_LINKS:  # no module has one: not read  # O(1)
                _UNREAD[0] = True  # O(1)
            continue  # O(1)
        if name == "replace" and _str_name(code, m.start()):  # str.replace on a name bound to strings is no move  # O(len(code))
            continue  # O(1)
        lits: list[str | None] = [None]  # O(1)
        writes = name in ("write_text", "write_bytes", "open")  # a content writer: its file name may be unknown (#1503)  # O(1)
        recv = _receiver(code, m.start(), writes)  # O(300 * len(code))
        if recv is not None:  # a Path, a name or a parenthesised composition: its values, `?` pieces included  # O(1)
            lits = list(recv)  # O(1)
        else:  # O(1)
            pm = re.search(_PY_PATH, code[max(0, m.start() - 400):m.start()])  # O(1)
            lits = [pm.group(2) if pm else None]  # O(1)
        args0, end = _parse_args(code, m.end() - 1, "py", False, name == "open")  # io.open('p', 'w') names its file here  # O(len(code))
        is_os = code[max(0, m.start() - 2):m.start()].endswith("os")  # O(1)
        moves = False  # a Path move: copies() reports it (#1278)  # O(1)
        if name in ("rename", "replace"):  # a Path source is written too: its values, `?` pieces kept; an unreadable Path(...) is `?` unless a tempfile made it (#1263, #1276)  # O(1)
            path = re.search(_PY_PATH, code[max(0, m.start() - 400):m.start()])  # O(1)
            if path and "?" not in path.group(2):  # O(len(path))
                out.append(path.group(2))  # O(1)
            pa = _path_arg(code, m.start())  # O(len(code))
            if not (pa is not None and re.sub(r"\s+", "", pa) in _fresh(code)):  # O(len(code))
                moves = path is not None or pa is not None or recv is not None  # O(1)
                if recv is not None:  # O(1)
                    out.extend(v for v in recv if v not in out)  # O(len(recv))
                elif pa is not None:  # O(1)
                    lits = ["?"]  # O(1)
                    out.append("?")  # O(1)
        for lit in lits:  # O(literals)
            for args in _expand(args0):  # O(64)
                out.extend(_py_method(name, lit, args, is_os))  # O(len(args))
                if moves:  # O(1)
                    p = _pos(args)  # O(len(args))
                    _COPIED.append((lit if lit is not None else "?", _t(p[0] if p else dict(x for x in args if x[0]).get("target")), False))  # O(len(args))
        inner = [(m.start(), c) for _, c in _LATE[held:]]  # the script lines of a nested code run stand at this call  # O(len(_LATE))
        del _LATE[held:]  # O(len(_LATE))
        if late is not None:  # O(1)
            late.extend(inner)  # O(len(inner))
            if not inner and "?" in out[first_out:] and len(_WHY) == seen:  # a "?" no cause explains: name the script line  # O(len(out))
                late.append((m.start(), _line_cause(code, m.start())))  # O(len(code))
        mark(m.start())  # O(links)
    return out  # O(len(out))


def _py_method(name: str, lit: str | None, args: list[Arg], is_os: bool) -> list[str]:  # O(len(args))
    out: list[str] = []  # O(1)
    if name in _PATH_LINKS:  # O(1)
        _path_link(name, lit, args)  # O(len(args))
    if name in ("rename", "replace"):  # str.replace has no Path receiver: judged only on a literal Path  # O(1)
        if lit is not None:  # O(1)
            out.extend(_a_arg(0)(args, ""))  # O(1)
    elif name == "link_to":  # Path(src).link_to(target): the argument is the link  # O(1)
        out.extend(_a_arg(0)(args, ""))  # O(1)
    elif name == "open":  # O(1)
        if lit is not None:  # Path('p').open('w'): the mode comes first  # O(1)
            p = _pos(args)  # O(len(args))
            mode = p[0] if p else dict(a for a in args if a[0]).get("mode", "")  # O(len(args))
            if mode is None or any(c in mode for c in "wax+"):  # O(len(mode))
                out.append(lit)  # O(1)
        else:  # io.open('p', 'w'), codecs.open, gzip.open, tarfile.open, x.open('w')  # O(1)
            if is_os:  # os.open  # O(1)
                pass  # handled by the os.open pattern  # O(1)
            else:  # O(1)
                p = _pos(args)  # O(len(args))
                if p and p[0] is not None and re.fullmatch(r"[rwaxbt+U]{1,4}(:\w+)?", p[0]):  # O(len(p[0]))
                    if any(c in p[0] for c in "wax+"):  # O(len(p[0]))
                        out.append("?")  # O(1)
                else:  # O(1)
                    out.extend(_a_open(0, 1)(args, ""))  # O(len(args))
    else:  # write_text, write_bytes, touch, unlink  # O(1)
        out.append(lit if lit is not None else "?")  # O(1)
    return out  # O(len(out))


def _expand(args: list[Arg]) -> list[list[Arg]]:  # O(64 * len(args)) | a name assigned only literals stands for each
    combos: list[list[Arg]] = [args]  # O(1)
    for k, (key, v) in enumerate(args):  # O(len(args))
        if isinstance(v, _Name):  # O(1)
            wider: list[list[Arg]] = [c[:k] + [(key, lit)] + c[k + 1:] for c in combos for lit in v.alts]  # O(64)
            combos = wider[:64]  # O(64)
    return combos  # O(1)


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


def _fmask(code: str, a: int, b: int, chars: list[str]) -> bool:  # O(b - a) | blank the literal text of the f-string code[a:b] (fields stay), False when it cannot be read
    lit = code[a:b]  # O(b - a)
    m = re.match(r"[A-Za-z]*('\'\'|\"\"\"|'|\")", lit)  # O(1)
    if not m or not lit.endswith(m.group(1)) or len(lit) < m.end() + len(m.group(1)):  # O(1)
        return False  # O(1)
    end = len(lit) - len(m.group(1))  # the closing quote  # O(1)
    blank: list[int] = []  # O(1)
    k = m.end()  # O(1)
    while k < end:  # O(len(lit))
        c = lit[k]  # O(1)
        if c in "{}" and lit[k + 1:k + 2] == c and k + 1 < end:  # an escaped brace is text  # O(1)
            blank += [k, k + 1]  # O(1)
            k += 2  # O(1)
        elif c == "}":  # O(1)
            return False  # O(1)
        elif c == "{":  # a replacement field ends at its matching }  # O(len(lit))
            depth, j = 0, k  # O(1)
            while j < end:  # O(len(lit))
                ch = lit[j]  # O(1)
                if ch in "'\"":  # a quoted string inside the field is skipped whole  # O(1)
                    qq = ch * 3 if lit.startswith(ch * 3, j) else ch  # O(1)
                    j += len(qq)  # O(1)
                    while j < end and not lit.startswith(qq, j):  # O(len(lit))
                        j += 2 if lit[j] == "\\" else 1  # O(1)
                    if j >= end:  # O(1)
                        return False  # O(1)
                    j += len(qq) - 1  # O(1)
                elif ch in "([{":  # O(1)
                    depth += 1  # O(1)
                elif ch in ")]}":  # O(1)
                    depth -= 1  # O(1)
                    if depth == 0:  # O(1)
                        break  # O(1)
                j += 1  # O(1)
            if j >= end or lit[j] != "}":  # O(1)
                return False  # O(1)
            k = j + 1  # O(1)
        else:  # O(1)
            blank.append(k)  # O(1)
            k += 1  # O(1)
    for k in blank:  # O(len(blank))
        if chars[a + k] != "\n":  # O(1)
            chars[a + k] = " "  # O(1)
    return True  # O(1)


def _mask(code: str) -> str | None:  # O(len(code)) | code with plain string literals, f-string text and comments blanked (same offsets), None if unreadable
    starts: list[int] = [0]  # O(1)
    for line in code.split("\n"):  # O(len(code))
        starts.append(starts[-1] + len(line) + 1)  # O(1)
    chars = list(code)  # O(len(code))
    opens = tuple(t for t in (getattr(tokenize, "FSTRING_START", None), getattr(tokenize, "TSTRING_START", None)) if t is not None)  # O(1)
    closes = tuple(t for t in (getattr(tokenize, "FSTRING_END", None), getattr(tokenize, "TSTRING_END", None)) if t is not None)  # O(1)
    depth, begin = 0, 0  # O(1)
    try:  # O(1)
        for tok in tokenize.generate_tokens(io.StringIO(code).readline):  # O(len(code))
            a, b = starts[tok.start[0] - 1] + tok.start[1], starts[tok.end[0] - 1] + tok.end[1]  # O(1)
            if tok.type in opens:  # O(1)
                if depth == 0:  # O(1)
                    begin = a  # O(1)
                depth += 1  # O(1)
            elif tok.type in closes:  # O(1)
                depth -= 1  # O(1)
                if depth == 0:  # O(1)
                    _fmask(code, begin, b, chars)  # O(b - begin)
            elif tok.type == tokenize.STRING and re.match(r"[A-Za-z]*[fFtT]", tok.string) and not opens:  # before 3.12  # O(1)
                _fmask(code, a, b, chars)  # O(b - a)
            elif tok.type == tokenize.COMMENT or (tok.type == tokenize.STRING and not re.match(r"[A-Za-z]*[fF]", tok.string)):  # O(1)
                for k in range(a, b):  # O(len(token))
                    if chars[k] != "\n":  # O(1)
                        chars[k] = " "  # O(1)
    except Exception:  # O(1)
        return None  # O(1)
    return "".join(chars)  # O(len(code))


def _params(code: str, known: dict[str, list[str]]) -> list[tuple[int, str, list[str] | None]]:  # O(len(code) + |tree|)
    """(offset of the def line, parameter, the literals of its calls or None) for each parameter of a plain module-level helper."""
    try:  # O(1)
        tree = ast.parse(code)  # O(len(code))
    except Exception:  # O(1)
        return []  # O(1)
    lines = code.split("\n")  # O(len(code))
    starts: list[int] = [0]  # O(1)
    for line in lines:  # O(len(code))
        starts.append(starts[-1] + len(line) + 1)  # O(1)
    defs: dict[str, int] = {}  # O(1)
    uses: dict[str, int] = {}  # O(1)
    calls_of: dict[str, list[ast.Call]] = {}  # O(1)
    for n in ast.walk(tree):  # one pass over the tree  # O(|tree|)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):  # O(1)
            defs[n.name] = defs.get(n.name, 0) + 1  # O(1)
        elif isinstance(n, ast.Name):  # O(1)
            uses[n.id] = uses.get(n.id, 0) + 1  # O(1)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name):  # O(1)
            calls_of.setdefault(n.func.id, []).append(n)  # O(1)

    def seg(node: ast.expr) -> str | None:  # O(len(node text)) | the node's source, cut by its line and column offsets
        if node.end_lineno is None or node.end_col_offset is None or "\r" in code or "\f" in code:  # O(len(code))
            return ast.get_source_segment(code, node)  # O(len(code))
        def at(row: int, col: int) -> int:  # O(len(line)) | columns are UTF-8 bytes
            return starts[row - 1] + len(lines[row - 1].encode()[:col].decode(errors="replace"))  # O(len(line))
        return code[at(node.lineno, node.col_offset):at(node.end_lineno, node.end_col_offset)]  # O(len(node text))

    out: list[tuple[int, str, list[str] | None]] = []  # O(1)
    for fn in tree.body:  # O(|tree|)
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):  # O(1)
            continue  # O(1)
        a = fn.args  # O(1)
        if fn.decorator_list:  # a decorator may call the function with other arguments  # O(1)
            continue  # O(1)
        if a.vararg or a.kwarg or a.posonlyargs or a.kwonlyargs or defs.get(fn.name, 0) != 1:  # O(1)
            continue  # O(1)
        names = [x.arg for x in a.args]  # O(1)
        defaults = dict(zip(names[len(names) - len(a.defaults):], a.defaults))  # O(1)
        calls = calls_of.get(fn.name, [])  # O(1)
        plain = bool(calls) and uses.get(fn.name, 0) == len(calls)  # only direct calls use the name  # O(1)
        plain = plain and not any(isinstance(x, ast.Starred) for c in calls for x in c.args)  # O(calls)
        plain = plain and all(k.arg in names for c in calls for k in c.keywords)  # no ** and no unknown keyword  # O(calls)
        values: dict[str, list[str] | None] = {n: [] for n in names}  # O(1)
        for c in calls if plain else []:  # O(calls)
            kw = {k.arg: k.value for k in c.keywords}  # O(1)
            for i, n in enumerate(names):  # O(len(names))
                node = c.args[i] if i < len(c.args) else kw.get(n, defaults.get(n))  # O(1)
                vals = None  # O(1)
                if isinstance(node, ast.Constant) and isinstance(node.value, str):  # O(1)
                    vals = [node.value]  # O(1)
                elif node is not None:  # O(1)
                    text = seg(node)  # O(len(node text))
                    r = _compose_raw(text, known) if text is not None else None  # O(len(text))
                    vals = r if r is not None and all(_UNK not in v for v in r) else None  # O(len(r))
                cur = values[n]  # O(1)
                if vals is None or cur is None:  # O(1)
                    values[n] = None  # O(1)
                else:  # O(1)
                    values[n] = _uniq(cur + vals)  # O(len(vals))
        for n in names:  # O(len(names))
            v = values[n] if plain else None  # O(1)
            out.append((starts[fn.lineno - 1], n, None if v is None or len(v) > 64 else v))  # O(1)
    return out  # O(len(out))


def temp_root(text: str | None) -> str | None:  # O(len(text)) | tempfile's temp root, unless the command text names or sets it
    if text is None or _TEMP_NAMED.search(_TEMP_ENV.sub("", text)):  # O(len(text))
        return None  # O(1)
    import tempfile  # lazy: only Python code that may make a temp folder needs it; the import costs every hook call ~5 ms | O(1)
    root = tempfile.gettempdir().replace("\\", "/")  # O(1)
    if len(root) > 1:  # O(1)
        root = root.rstrip("/")  # O(1)
    return root if root.startswith("/") and "\x00" not in root else None  # O(1)


_PLAIN_IMPORT = re.compile(r"(?m)(?:^|[;:])[ \t]*import[ \t]+([^\n;]*)")  # O(1) | the modules a plain import statement names
_MODULE_AS = re.compile(r"\s*([\w.]+)\s+as\s+(\w+)\s*")  # O(1)
_FROM_IMPORT = re.compile(r"(?m)(?:^|[;:])[ \t]*from[ \t]+([^\W\d][\w.]*)[ \t]+import\b[ \t]*(?:\(([^()]*)\)|([^\n;(]*))")  # O(1) | an absolute module and the names a from import takes
_FROM_NAME = re.compile(r"\s*(\w+)(?:\s+as\s+(\w+))?\s*")  # O(1)
_LITERAL_IMPORT = re.compile(r"""(?<![\w.])(__import__|(?:importlib\s*\.\s*)?import_module)\s*\(\s*[uUrR]?(['"])([^\W\d]\w*(?:\.\w+)*)\2\s*,?\s*\)""")  # O(1) | a dynamic import with one literal argument
_DYN_IMPORT = re.compile(r"(?<!\w)(?<!\bdef )(?:__import__|import_module)\s*\(")  # O(1) | a dynamic import call
_BUILTIN_IMPORT = re.compile(r"(?<![\w.])__import__\s*\(")  # O(1)
_ALIAS_CAP = 200  # the longest dotted name an alias may stand for  # O(1)


def _unaliased(code: str) -> tuple[str, bool]:  # O(len(code) + |tree|) | Python code with a literal dynamic import written as its module and, before `.` or `(`, each alias written as what it names (`import M as X`, `from M import f as X`, `X = M.f`; also a call inside a string: code may run it), and whether one X names two targets; strings and comments otherwise stay (#1263, #1276)
    _EDITS.clear()  # the rewrites of this call only  # O(1)
    if "import" not in code:  # O(len(code))
        return code, False  # O(1)
    loaded: set[str] = set()  # the top names of the modules loaded by a literal dynamic import  # O(1)
    literal: list[tuple[int, int, int]] = []  # the dynamic imports written as their module: (offset, old length, new length)  # O(1)

    def module(m: re.Match[str]) -> str:  # O(len(m)) | __import__ gives the top package, import_module the module
        name: str = m.group(3).split(".")[0] if m.group(1) == "__import__" else m.group(3)  # O(len(m))
        loaded.add(name.split(".")[0])  # O(len(name))
        literal.append((m.start(), m.end() - m.start(), len(name)))  # O(1)
        return name  # O(1)

    code = _LITERAL_IMPORT.sub(module, code)  # O(len(code))
    _EDITS.append(literal)  # O(1)
    masked = _mask(code)  # O(len(code))
    scan = code if masked is None else masked  # the same offsets  # O(1)
    joined = scan.replace("\\\n", "  ")  # O(len(code))
    names: dict[str, str] = {}  # O(1)
    plain: set[str] = set()  # the names `import M` binds  # O(1)
    bound = set(loaded)  # every name an import binds  # O(len(loaded))
    clash = False  # O(1)
    for m in _PLAIN_IMPORT.finditer(joined):  # O(len(code))
        for part in m.group(1).split(","):  # O(len(m))
            found = _MODULE_AS.fullmatch(part)  # O(len(part))
            if not found:  # O(1)
                plain.add(part.strip().split(".")[0])  # O(len(part))
                continue  # O(1)
            bound.add(found.group(2))  # O(1)
            if found.group(1) != found.group(2):  # O(1)
                clash = clash or names.setdefault(found.group(2), found.group(1)) != found.group(1)  # O(1)
    for m in _FROM_IMPORT.finditer(joined):  # O(len(code))
        for part in (m.group(2) or m.group(3) or "").split(","):  # O(len(m))
            found = _FROM_NAME.fullmatch(part)  # O(len(part))
            if not found:  # O(1)
                continue  # O(1)
            bound.add(found.group(2) or found.group(1))  # O(1)
            if found.group(2):  # O(1)
                full = m.group(1) + "." + found.group(1)  # O(len(m))
                clash = clash or names.setdefault(found.group(2), full) != full  # O(len(full))
    bound |= plain  # O(len(plain))
    for name, head, rest in _rebindings(code) if bound else []:  # O(|tree|)
        if head not in bound and head not in names:  # O(1)
            continue  # O(1)
        full = names.get(head, head) + rest  # chains resolve in source order  # O(len(full))
        if full == name:  # O(len(name))
            continue  # O(1)
        if len(full) > _ALIAS_CAP:  # each link of a chain makes the target longer, and every use is written out: unknown  # O(1)
            return code, True  # O(1)
        clash = clash or name in plain or names.setdefault(name, full) != full  # O(len(full))
    if not names:  # O(1)
        return code, clash  # O(1)
    hits = {m.start(): m for m in re.finditer(r"(?<![\w.])[^\W\d]\w*(?=\s*(?:\.\s*\w+\s*)?\()", code) if m.group(0) in names}  # a call in a string  # O(len(code))
    hits.update((m.start(), m) for m in re.finditer(r"(?<![\w.])[^\W\d]\w*(?=\s*[.(])", scan) if m.group(0) in names)  # O(len(code))
    out: list[str] = []  # O(1)
    last = 0  # O(1)
    spelled: list[tuple[int, int, int]] = []  # the aliases written out: (offset, old length, new length)  # O(1)
    for at in sorted(hits):  # O(hits * log hits)
        m = hits[at]  # O(1)
        if re.search(r"\b(?:def|class)[ \t]+\Z", code[max(0, at - 16):at]):  # a definition binds the name  # O(1)
            continue  # O(1)
        out += [code[last:m.start()], names[m.group(0)]]  # O(len(code)) in all
        spelled.append((m.start(), m.end() - m.start(), len(names[m.group(0)])))  # O(1)
        last = m.end()  # O(1)
    _EDITS.append(spelled)  # O(1)
    return "".join(out) + code[last:], clash  # O(len(code))


def _rebindings(code: str) -> list[tuple[str, str, str]]:  # O(|tree| * log |tree|) | (name, head, dotted rest) of each statement `name = head.rest`, in source order (#1276)
    try:  # O(1)
        tree = ast.parse(code)  # O(len(code))
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # O(1)
        return []  # O(1)
    found: list[tuple[int, int, str, str, str]] = []  # O(1)
    for x in ast.walk(tree):  # O(|tree|)
        if not (isinstance(x, ast.Assign) and len(x.targets) == 1 and isinstance(x.targets[0], ast.Name)):  # O(1)
            continue  # O(1)
        value, rest = x.value, []  # O(1)
        while isinstance(value, ast.Attribute) and len(rest) < 16:  # O(1)
            rest.append("." + value.attr)  # O(1)
            value = value.value  # O(1)
        if isinstance(value, ast.Name):  # O(1)
            found.append((x.lineno, x.col_offset, x.targets[0].id, value.id, "".join(reversed(rest))))  # O(1)
    return [f[2:] for f in sorted(found)]  # O(len(found) * log len(found))


def _code(code: str, lang: str, root: str | None = None, file: str | None = None) -> list[str]:  # O(len(code) * |patterns|)
    loads = False  # code calling __import__ runs text and rebinds names, also once its literal calls are rewritten  # O(1)
    source = code  # O(1)
    stages: list[list[tuple[int, int, int]]] = []  # the rewrites _unaliased made of the code  # O(1)
    if lang == "py":  # `o.remove` after `import os as o` is read as `os.remove`  # O(1)
        loads = "__import__" in code and _BUILTIN_IMPORT.search(_mask(code) or code) is not None  # O(len(code))
        code, clash = _unaliased(code)  # O(len(code) + |tree|)
        stages = list(_EDITS)  # a nested code run rewrites _EDITS again  # O(stages)
        if clash:  # one name for two targets: which one a call reaches is unknown  # O(1)
            return ["?"]  # O(1)
    prev, prev_t, prev_c, prev_s, prev_p, prev_o = _NAMES[0], _TEMP[0], _CODE[0], _SRC[0], _PARTS[0], _ORIGIN[0]  # O(1)
    _ORIGIN[0] = (source, stages)  # O(1)
    _SRC[0] = code  # O(1)
    _TEMP[0] = root  # O(1)
    _CODE[0] = (source if loads else code) if lang == "py" else None  # O(1)
    scan = code  # O(1)
    data = False  # strings are data, so no code can reach a helper by its name as text  # O(1)
    unread = False  # a dynamic import of a module the guard cannot read  # O(1)
    if lang == "py":  # strings and comments are data unless the code can run text  # O(1)
        masked = _mask(code)  # O(len(code))
        unread = _DYN_IMPORT.search(code if masked is None else masked) is not None  # O(len(code))
        if masked is not None and not loads and not any(r.search(masked) for r in _RUNS_TEXT):  # O(len(code))
            scan, data = masked, True  # O(1)
    _PARTS[0] = {}  # O(1)
    _NAMES[0] = _assigned(code, lang, scan, part_out=_PARTS[0])  # O(len(code))
    try:  # O(1)
        if lang == "py" and data:  # O(1)
            params = _params(code, _NAMES[0])  # O(len(code))
            if params:  # O(1)
                _PARTS[0] = {}  # O(1)
                _NAMES[0] = _assigned(code, lang, scan, params, _PARTS[0])  # O(len(code))
        if lang == "py" and file is not None and not re.search(r"(?<![\w.])__file__\s*(?:[-+*/%|&^@]|//|\*\*|<<|>>)?=(?!=)|\bfor\s+__file__\b|\bas\s+__file__\b", code):  # O(len(code))
            _NAMES[0] = {**_NAMES[0], "__file__": [file]}  # O(len(names))
        out = _code1(code, lang, scan)  # O(len(code) * |patterns|)
        return _uniq(out + _why("dynamic import of a module the guard cannot read")) if unread else out  # O(len(out))
    finally:  # O(1)
        _NAMES[0], _TEMP[0], _CODE[0], _SRC[0], _PARTS[0], _ORIGIN[0] = prev, prev_t, prev_c, prev_s, prev_p, prev_o  # O(1)


def _code1(code: str, lang: str, scan: str | None = None) -> list[str]:  # O(len(code) * |patterns|)
    scan = code if scan is None else scan  # O(1)
    out: list[str] = []  # O(1)
    first = len(_MADE)  # O(1)
    at: list[int] = []  # the call's offset of each link this code adds  # O(1)
    first_copy = len(_COPIED)  # O(1)
    copy_at: list[int] = []  # the call's offset of each copy this code adds  # O(1)
    late: list[tuple[int, str]] = []  # the script-line causes of a "?" no other cause explains (#1503)  # O(1)
    base = len(_LATE)  # the script lines a nested run adds start here  # O(1)
    first_shell = len(_SHELLED)  # O(1)
    shell_at: list[int] = []  # the call's offset of each shell move this code runs  # O(1)

    def mark(pos: int) -> None:  # O(links + copies + moves)
        shell_at.extend([pos] * (len(_SHELLED) - first_shell - len(shell_at)))  # O(moves)
        at.extend([pos] * (len(_MADE) - first - len(at)))  # O(links)
        copy_at.extend([pos] * (len(_COPIED) - first_copy - len(copy_at)))  # O(copies)

    if lang in _LINKS and re.search(_LINKS[lang], scan):  # O(len(code))
        _LINK[0] = True  # O(1)
        if lang == "py":  # Path methods are read by _py_methods  # O(1)
            _py_links(code, scan, mark)  # O(len(code) * calls)
        else:  # every match is a call of a link function  # O(1)
            for m in re.finditer(_LINKS[lang], scan):  # O(len(code))
                pos = m.end() - 1 if code[m.end() - 1] == "(" else m.end()  # O(1)
                args, end = _parse_args(code, pos, lang, lang in ("rb", "pl"))  # O(len(code))
                name, start = re.findall(r"[A-Za-z_]\w*", m.group(0))[-1], len(_MADE)  # O(len(m))
                _call_link(name, lang, args, code[pos:end])  # O(len(code))
                if name == "cp_lr":  # O(1)
                    _flag_unread(start)  # O(links)
                mark(m.start())  # O(links)
    if lang == "js":  # O(1)
        _js_refs(code)  # O(len(code) * names)
    if lang == "rb":  # O(1)
        _rb_included(code, mark)  # O(len(code) * calls)
    if lang == "py" and any(re.search(r"\bsymlinks\s*=\s*(?!False\b)", scan[m.end():m.end() + 400])  # O(len(code))
                            for m in re.finditer(r"(?<![\w])(?:\w+\.)*copytree\s*\(", scan)):  # O(len(code))
        _LINK[0] = True  # O(1)
    own: set[str] | None = None  # the names a bare call of which is no subprocess call, read at the first bare call (#1811)  # O(1)
    defs: list[set[int] | None] = []  # where each def's name starts, read at the first bare call: None when the code does not parse (#1811)  # O(1)
    for pat, action in _CALLS[lang]:  # O(|patterns|)
        for m in re.finditer(pat, scan):  # O(len(code))
            if pat == _SP_BARE and not m.group(0).startswith("subprocess."):  # O(1)
                if not defs:  # O(1)
                    defs.append(_def_name_offsets(code))  # O(len(code)) once
                if m.start() in defs[0] if defs[0] is not None else re.search(r"\bdef[ \t]+\Z", scan[max(0, m.start() - 64):m.start()]):  # a def statement is no call  # O(1)
                    continue  # O(1)
                own = _own_names(code) if own is None else own  # O(|tree|) once
                if m.group(0).split("(")[0].strip() in own:  # O(len(m))
                    continue  # O(1)
            if pat == _EXTRACT and lang == "py" and _imported_module(code, m.start()):  # an imported module's extract() is no archive call  # O(len(code))
                continue  # O(1)
            pos = m.end() - 1 if code[m.end() - 1] == "(" else m.end()  # the opening ( is part of the argument list  # O(1)
            args, end = _parse_args(code, pos, lang, lang in ("rb", "pl"), pat in (_PY_OPEN, r"\bos\.open\s*\("))  # O(len(code))
            _CALL_FN[0] = re.sub(r"\W.*", "", m.group(0).split(".")[-1])  # O(len(m))
            seen, first_out, held = len(_WHY), len(out), len(_LATE)  # O(1)
            for c in _expand(args):  # O(64)
                out.extend(action(c, code[pos:end]))  # O(len(args))
            if not seen and _WHY:  # the first cause: this call, over any call of a code run nested in it  # O(1)
                _SITE[0] = _line_at(code, m.start())  # O(len(code))
            inner = [(m.start(), c) for _, c in _LATE[held:]]  # the script lines of a nested code run stand at this call  # O(len(_LATE))
            del _LATE[held:]  # O(len(_LATE))
            late.extend(inner)  # O(len(inner))
            if not inner and "?" in out[first_out:] and len(_WHY) == seen:  # a "?" no cause explains: name the script line, after the explained ones  # O(len(out))
                late.append((m.start(), _line_cause(code, m.start())))  # O(len(code))
            mark(m.start())  # a shell command's links  # O(links)
    if lang == "py":  # O(1)
        out.extend(_py_methods(code, scan, mark, late))  # O(len(code))
        _py_copies(code, scan, mark)  # O(calls * len(code))
    if lang in ("rb", "php", "pl"):  # backticks and qx/%x run shell text  # O(len(code))
        for m in re.finditer(r"`((?:[^`\\]|\\.)*)`|(?:\bqx|%x)\s*([({\[/'\"])", code):  # O(len(code))
            if m.group(1) is not None:  # O(1)
                out.extend(_a_tick(lang)([], m.group(0)))  # O(len(m))
            else:  # qx(...) and %x(...): the text is not read, the target unknown  # O(1)
                out.append("?")  # O(1)
            mark(m.start())  # O(links)
    shelled = sorted(zip(shell_at, _SHELLED[first_shell:]), key=lambda x: x[0])  # call order  # O(moves * log moves)
    _SHELLED[first_shell:] = [t for _, t in shelled]  # an outer code reads them in this order  # O(moves)
    _py_moves(code, scan, first, at, lang, shelled)  # after every call's links are known  # O(calls * (len(code) + 64 * links))
    _MADE[first:] = [t for _, t in sorted(zip(at, _MADE[first:]), key=lambda x: x[0])]  # call order  # O(links * log links)
    _COPIED[first_copy:] = [t for _, t in sorted(zip(copy_at, _COPIED[first_copy:]), key=lambda x: x[0])]  # call order  # O(copies * log copies)
    late.extend((len(code), c) for _, c in _LATE[base:])  # from a nested run no call above claimed  # O(len(_LATE))
    del _LATE[base:]  # O(len(_LATE))
    if late:  # only the first script line is kept, and it never masks an explicit cause  # O(1)
        _LATE.append(min(late, key=lambda x: x[0]))  # O(late)
    return _uniq(out)  # O(len(out))


def _eval_code(cmd: str, args: list[str]) -> tuple[str, str] | None:  # O(len(args))
    """The language and the code text of an interpreter's inline-code option, joined when given several times."""
    if _PY.match(cmd):  # O(1)
        lang, skipv, val = "py", {"-W", "-X", "-Q"}, lambda w: (
            re.fullmatch(r"-[BEIOSbdqsuvx]*c", w) is not None)  # O(1)
    elif cmd in _NODE:  # O(1)
        lang, skipv, val = "js", {"-r", "--require", "--import", "--loader", "--experimental-loader", "--input-type",
                                  "-C", "--conditions", "--env-file", "--env-file-if-exists", "--title", "--preload"}, (
            lambda w: w in ("-e", "-p", "--eval", "--print", "-pe", "-ep"))
    elif cmd == "ruby":  # O(1)
        lang, skipv, val = "rb", {"-r", "-I", "-C"}, lambda w: re.fullmatch(r"-[A-Za-z0-9]*e", w) is not None  # O(1)
    elif cmd == "php":  # O(1)
        lang, skipv, val = "php", {"-d", "-c", "-z"}, lambda w: w == "-r"  # O(1)
    elif cmd == "perl":  # -e and -E, also in a cluster (-pe, -lne); -i and -I take the cluster's rest  # O(1)
        lang, skipv, val = "pl", set(), lambda w: re.fullmatch(r"-[A-HJ-Za-hj-z0-9]*[eE]", w) is not None  # O(1)
    else:  # O(1)
        return None  # O(1)
    chunks: list[str] = []  # O(1)
    i = 0  # O(1)
    while i < len(args):  # O(len(args))
        w = args[i]  # O(1)
        if val(w):  # O(1)
            if i + 1 < len(args):  # O(1)
                chunks.append(args[i + 1])  # O(1)
            i += 2  # O(1)
            continue  # O(1)
        if lang == "py" and w.startswith("-c") and len(w) > 2:  # -cCODE  # O(1)
            chunks.append(w[2:])  # O(len(w))
        elif lang == "js" and re.match(r"--(eval|print)=", w):  # O(1)
            chunks.append(w.split("=", 1)[1])  # O(len(w))
        elif w in skipv:  # O(1)
            i += 2  # O(1)
            continue  # O(1)
        elif not w.startswith("-"):  # a script file or module: the rest are its arguments  # O(1)
            break  # O(1)
        i += 1  # O(1)
    return (lang, "\n".join(chunks)) if chunks else None  # O(len(chunks))


# ---------------------------------------------------------------- PowerShell cmdlets

_PS_PATHS = ("path", "literalpath", "filepath", "pspath", "destination", "name", "newname", "outfile")
_PS_SWITCH = frozenset({"force", "recurse", "append", "noclobber", "whatif", "confirm", "passthru", "nonewline",
                        "asbytestream", "container", "usetransaction", "verbose", "debug", "wildcard", "r", "f"})


def _ps(cmd: str, args: list[str]) -> list[str]:  # O(len(args))
    cmdexe = cmd in ("del", "erase", "rd", "copy", "move", "ren")  # cmd.exe style /q /s switches  # O(1)
    cmd = _PS_ALIAS.get(cmd, cmd)  # O(1)
    named: dict[str, list[str]] = {}  # O(1)
    pos: list[str] = []  # O(1)
    i = 0  # O(1)
    while i < len(args):  # O(len(args))
        a = args[i]  # O(1)
        if len(a) > 1 and a[0] == "-" and (a[1].isalpha()):  # a parameter  # O(1)
            name, sep, val = a[1:].partition(":")  # O(len(a))
            low = name.lower()  # O(1)
            cands = [p for p in _PS_PATHS if p.startswith(low)] if len(low) >= 2 else []  # O(1)
            key = low if low in _PS_PATHS else (cands[0] if len(cands) == 1 else low)  # O(1)
            if low == "destinationpath" or (len(low) >= 2 and "destination".startswith(low)):  # O(1)
                key = "destination"  # O(1)
            if sep:  # -Path:a  # O(1)
                named.setdefault(key, []).append(val)  # O(1)
            elif low in _PS_SWITCH:  # O(1)
                pass  # O(1)
            elif i + 1 < len(args):  # O(1)
                named.setdefault(key, []).append(args[i + 1])  # O(1)
                i += 1  # O(1)
        elif not (cmdexe and re.fullmatch(r"/[A-Za-z?](?::\S*)?", a)):  # O(1)
            pos.append(a)  # O(1)
        i += 1  # O(1)

    def split(vals: list[str]) -> list[str]:  # an array argument  # O(sum of len(vals))
        return [("?" if "$" in p else p) for v in vals for p in v.split(",") if p]  # O(sum of len(vals))

    if cmd == "expand-archive":  # the folder the archive is extracted into (default: the current one)  # O(1)
        return _uniq([_dirp(d) for d in split(named.get("destination", [])) or ["."]])  # O(1)
    if cmd == "invoke-webrequest":  # only -OutFile writes  # O(1)
        return _uniq(split(named.get("outfile", [])))  # O(1)
    xfer = cmd in ("copy-item", "move-item")  # O(1)
    srcs = named.get("path", []) + named.get("literalpath", []) + named.get("pspath", [])  # O(1)
    if cmd == "out-file":  # O(1)
        srcs = named.get("filepath", []) + srcs  # O(1)
    if cmd in ("tee-object", "export-csv", "export-clixml"):  # O(1)
        srcs = named.get("filepath", []) + srcs  # O(1)
    if cmd == "remove-item":  # every positional word is a path (cmd.exe's del a b too)  # O(1)
        srcs = srcs + pos  # O(1)
    elif not srcs and pos:  # O(1)
        srcs = [pos[0]]  # O(1)
    if xfer:  # O(1)
        dest = named.get("destination", []) or (pos[1:2] if len(pos) >= 2 and not named.get("path") else
                                                  pos[0:1] if named.get("path") and pos else [])  # O(1)
        return _uniq(split(dest) or ["."])  # O(1)
    paths = split(srcs)  # O(len(srcs))
    if cmd == "rename-item":  # the new name lands in the same folder  # O(1)
        nn = split(named.get("newname", []) or pos[1:2])  # O(1)
        paths = paths + [_join(os.path.dirname(p.replace("\\", "/")), n) if n != "?" and p != "?" else "?"
                         for p in paths for n in nn]  # O(len(paths) * len(nn))
    if cmd == "new-item" and named.get("name"):  # -Path dir -Name f  # O(1)
        nm = split(named["name"])  # O(1)
        paths = [_join(p, n) for p in (paths or ["."]) for n in nm]  # O(len(paths) * len(nm))
    return _uniq(paths)  # O(len(paths))


# ---------------------------------------------------------------- entry point


def why(words: list[str], cwd: str | None = None, env: Mapping[str, str | None] | None = None, top: str | None = None,
        text: str | None = None) -> str:  # O(len(words))
    """The reason targets() names "?" for these words when it is git's, else "" (same arguments as targets)."""
    if not words or _cmd(words[0]) != "git":  # O(1)
        return ""  # O(1)
    reasons: list[str] = []  # O(1)
    found = _git(words, cwd, env, top, text, reasons)  # O(len(words))
    return reasons[-1] if "?" in found and reasons else ""  # O(1)


def targets(words: list[str], cwd: str | None = None, env: Mapping[str, str | None] | None = None, top: str | None = None,
            text: str | None = None, file: str | None = None) -> list[str]:  # O(len(words) * |options|)
    """The paths one simple command writes. The optional context only sharpens git: cwd is the directory the shell sits
    in (an operand of `git checkout` counts as a path when it exists there; None: the process's), env the shell
    variables in force for the command (GIT_WORK_TREE; a None value is unknown), top the directory a `!` alias runs in
    (the project root), text the whole command line (a git config or git dir named anywhere makes the config unknown),
    file the path of the script whose text a Python `-c` argument is (`__file__`; None: unknown)."""
    _WHY.clear()  # the reasons of this call only (#705)  # O(1)
    _LATE.clear()  # O(1)
    _SITE[0] = None  # O(1)
    _LINK[0] = False  # O(1)
    _MADE.clear()  # O(links)
    _COPIED.clear()  # O(copies)
    _SHELLED.clear()  # O(moves)
    _UNREAD[0] = False  # O(1)
    out = _targets(words, cwd, env, top, text, file)  # O(len(words) * |options|)
    if _UNREAD[0]:  # O(1)
        _MADE.append(("?", "?", True))  # O(1)
    return out  # O(1)


def _targets(words: list[str], cwd: str | None = None, env: Mapping[str, str | None] | None = None, top: str | None = None,
             text: str | None = None, file: str | None = None) -> list[str]:  # O(len(words) * |options|)
    if not words:  # O(1)
        return []  # O(1)
    cmd = _cmd(words[0])  # O(len(words[0]))
    args = words[1:]  # O(len(words))
    if cmd == "git":  # O(1)
        return _git(words, cwd, env, top, text)  # O(len(words))
    if cmd in _TARS:  # O(1)
        return _tar(args)  # O(len(args))
    if cmd == "unzip":  # O(1)
        return _unzip(args)  # O(len(args))
    if cmd in _SEVENZ:  # O(1)
        return _sevenz(args)  # O(len(args))
    if cmd == "cpio":  # O(1)
        return _cpio(args)  # O(len(args))
    if cmd == "pax":  # O(1)
        return _pax(args)  # O(len(args))
    if cmd in _PS_CMDLETS:  # O(1)
        return _ps(cmd, args)  # O(len(args))
    found = _eval_code(cmd, args)  # O(len(args))
    if found and "?" in found[1].split("\n"):  # inline code that is not a literal (#705)  # O(len(code))
        return ["?"]  # O(1)
    if found:  # O(1)
        return _code(found[1], found[0], temp_root(text), file)  # O(len(code))
    return []  # O(1)


def _subst_text(cmd: str, start: int, backtick: bool) -> str:
    """The text of a command substitution whose body begins at cmd[start]; "" when it never closes."""
    if backtick:  # O(1)
        i = start  # O(1)
        while i < len(cmd):  # O(len)
            if cmd[i] == "\\":  # O(1)
                i += 2  # O(1)
                continue  # O(1)
            if cmd[i] == "`":  # O(1)
                return cmd[start:i]  # O(len)
            i += 1  # O(1)
        return ""  # O(1)
    stack = ["p"]  # open contexts: "p" a paren, "d" a double quote | O(1)
    i = start  # O(1)
    while i < len(cmd):  # O(len)
        c = cmd[i]  # O(1)
        if c == "\\":  # O(1)
            i += 2  # O(1)
            continue  # O(1)
        if stack[-1] != "d" and c == "'":  # a single-quoted run holds no syntax  # O(len)
            j = cmd.find("'", i + 1)  # O(len)
            if j < 0:  # O(1)
                return ""  # O(1)
            i = j + 1  # O(1)
            continue  # O(1)
        if c == '"':  # O(1)
            if stack[-1] == "d":  # O(1)
                stack.pop()  # O(1)
            else:  # O(1)
                stack.append("d")  # O(1)
        elif c == "(" and (stack[-1] != "d" or cmd[i - 1] == "$"):  # O(1)
            stack.append("p")  # O(1)
        elif c == ")" and stack[-1] == "p":  # O(1)
            stack.pop()  # O(1)
            if not stack:  # O(1)
                return cmd[start:i]  # O(len)
        i += 1  # O(1)
    return ""  # O(1)


def _capture_sources(cmd: str, name: str) -> list[str]:
    """The substitution texts NAME=$(...), NAME="$(...)", NAME=`...` and `for NAME in $(...)` assign to NAME."""
    n = re.escape(name)  # O(len(name))
    pats = (rf'(?<![\w$]){n}="?(\$\(|`)', rf'\bfor\s+{n}\s+in\s+"?(\$\(|`)')  # O(len(name))
    out = []  # O(1)
    for pat in pats:  # O(1)
        for m in re.finditer(pat, cmd):  # O(len)
            text = _subst_text(cmd, m.end(), m.group(1) == "`")  # O(len)
            if text:  # O(1)
                out.append(text)  # O(1)
    return out  # O(len)


def _sl_tool(text: str) -> str:
    """The sl tool a substitution text calls ("findings route" for the route subcommand), "" when it calls none."""
    words: list[str] = [w.strip("\"'") for w in _CAP_WORD.findall(text)]  # O(len)
    for i, w in enumerate(words[:-1]):  # O(len)
        if w != "sl" and not w.endswith("/sl") and w not in ("$SL", "${SL}"):  # O(1)
            continue  # O(1)
        tool = words[i + 1]  # O(1)
        if not re.fullmatch(r"[\w.-]+", tool):  # O(1)
            continue  # O(1)
        if tool == "findings" and i + 2 < len(words) and words[i + 2] == "route":  # O(1)
            return "findings route"  # O(1)
        return tool  # O(1)
    return ""  # O(1)


def capture_hint(cmd: str, word: str) -> str:
    """The no-capture hint when a variable `word` reads was captured from sl tool output in `cmd`, else ""."""
    try:  # O(1)
        names = [a or b for a, b in _VAR_READ.findall(word)]  # O(len(word))
        seen: set[str] = set()  # O(1)
        for _ in range(_CAPTURE_STEPS + 1):  # O(1)
            nxt = []  # O(1)
            for name in names:  # O(len(names))
                if name in seen:  # O(1)
                    continue  # O(1)
                seen.add(name)  # O(1)
                for text in _capture_sources(cmd, name):  # O(len)
                    tool = _sl_tool(text)  # O(len)
                    if tool == "run_tests":  # O(1)
                        return RUN_TESTS_CAPTURE_HINT  # O(1)
                    if tool == "findings route":  # O(1)
                        return ROUTE_CAPTURE_HINT  # O(1)
                    if tool:  # O(1)
                        return SL_CAPTURE_HINT.format(tool=tool)  # O(1)
                    nxt.extend(a or b for a, b in _VAR_READ.findall(text))  # O(len)
            names = nxt  # O(1)
    except Exception:  # any parse doubt: no hint  # O(1)
        return ""  # O(1)
    return ""  # O(1)
