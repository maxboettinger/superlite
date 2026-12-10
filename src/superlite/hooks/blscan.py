"""The fleet session's `sl backlog decide|answer|start|plan` gate (#276, #706, #1142): does a Bash command run those words?

`scan(cmd)` splits a command into shell words the way the shell reads them (quotes, escapes, $( ), backticks, arithmetic,
heredocs), keeping the quoted texts and heredoc bodies apart; `judge(cmd)` says whether the words run as a command, or a
text that may run holds them. A text that cat, tee, printf or echo only writes to plain files no other command of the
call runs is data; so is a quoted heredoc a lone Python runs, when the guard judge finds the words only in its strings
and comments.
"""
from __future__ import annotations

import fnmatch
import os
import random
import re
import warnings
from dataclasses import dataclass, field

from superlite.hooks.base import call

_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
_HIT = re.compile(r"backlog(\.py)?[ \t\n\r\f\v]+(decide|answer|start|plan)([^\w-]|$)", re.I)
_RESERVED = ("then", "do", "else", "elif", "if", "while", "until", "{", "!", "time")
_RUNNERS = ("sh", "bash", "zsh", "dash", "ksh", "ash", "mksh", "yash", "fish", "csh", "tcsh", "busybox", "eval", "trap", "xargs",
            "ssh", "su", "watch", "script", "tmux", "screen", "herdr", "pwsh", "powershell", "cmd", "iex", "invoke-expression",
            "python*", "pypy*", "node", "nodejs", "deno", "bun", "perl", "ruby", "php", "lua", "osascript", "expect", "awk",
            "gawk", "mawk", "nawk", "make")
_WORDEND = set(" \t\n\r\f\v\\'\"$`();&|<>")


@dataclass
class Scan:
    words: list[str] = field(default_factory=list)  # \x01 between simple commands
    texts: list[str] = field(default_factory=list)  # quoted text and heredoc bodies (data)
    tq: list[int] = field(default_factory=list)  # 1 for a heredoc with a quoted delimiter
    tc: list[int] = field(default_factory=list)  # the simple command a text belongs to
    tn: list[int] = field(default_factory=list)  # 1 inside $( ) or backticks
    tk: list[str] = field(default_factory=list)  # a text's description
    runs: list[str] = field(default_factory=list)  # texts that may run: assigned values, unquoted heredocs with $( or `
    out: dict[int, int] = field(default_factory=dict)  # command -> 1 when its stdout goes to a file
    files: dict[int, str] = field(default_factory=dict)  # command -> its stdout targets, newline-ended
    nested: dict[int, int] = field(default_factory=dict)  # command -> 1 inside $( ) or backticks
    long: bool = False


def scan(cmd: str) -> Scan:  # noqa: C901, PLR0912, PLR0915  one shell reader, kept whole
    s = Scan()
    rest, more, sc, tg = cmd, True, 0, False
    w = wt = mt = stk = ""
    wa = False
    dep: dict[int, int] = {}
    pend: list[tuple[str, int, int, int, int]] = []  # delimiter, quoted, strip tabs, command, nested
    ln = ""

    def nested() -> int:
        return 1 if ("S" in stk or "B" in stk) else 0

    def emit() -> None:
        nonlocal w, wt, wa, tg
        if wa:
            s.words.append(w)
            if nested():
                s.nested[sc] = 1
            if tg:
                s.files[sc] = s.files.get(sc, "") + w + "\n"
                tg = False
            if _ASSIGN.match(w):
                s.runs.append(w.split("=", 1)[1])
            elif wt:
                s.texts.append(wt)
                s.tc.append(sc)
                s.tn.append(nested())
                s.tq.append(0)
                s.tk.append('the quoted text "%s"' % wt[:60].replace("\n", " "))
        w, wt, wa = "", "", False

    def sep() -> None:
        nonlocal sc, tg
        emit()
        s.words.append("\x01")
        sc += 1
        tg = False

    def line() -> None:
        nonlocal ln, rest, more
        ln = rest.split("\n", 1)[0]
        if len(ln) > 4096:
            s.long, more, ln, rest = True, False, "", ""
            return
        if len(ln) == len(rest):
            more, rest = False, ""
        else:
            rest = rest[len(ln) + 1:]

    def push(mode: str, depth: int | None = None) -> None:
        nonlocal stk
        stk += mode
        if depth is not None:
            dep[len(stk)] = depth

    while more:
        line()
        n, i = len(ln), 0
        while i < n:
            c, m = ln[i], stk[-1:]
            if m == "Q":
                seg = ln[i:]
                d = seg.split("'", 1)[0]
                w += d
                wt += d
                if len(d) == len(seg):
                    i = n
                else:
                    stk = stk[:-1]
                    i += len(d) + 1
                continue
            if m == "A":
                if c == "\\":
                    d = ln[i + 1:i + 2]
                    w += d
                    wt += d
                    i += 2
                elif c == "'":
                    stk = stk[:-1]
                    i += 1
                else:
                    w += c
                    wt += c
                    i += 1
                continue
            if m in ("M", "R"):
                mt += c
                op, cl = ("(", ")") if m == "M" else ("[", "]")
                if c == op:
                    dep[len(stk)] = dep.get(len(stk), 0) + 1
                elif c == cl:
                    dep[len(stk)] = dep.get(len(stk), 0) - 1
                    if dep[len(stk)] <= 0:
                        stk = stk[:-1]
                        s.runs.append(mt)
                        mt = ""
                elif c == "$":
                    if ln[i + 1:i + 2] == "(" and ln[i + 2:i + 3] != "(":
                        sep()
                        push("S", 0)
                        i += 1
                elif c == "`":
                    sep()
                    push("B")
                i += 1
                continue
            if m == "D":
                if c == '"':
                    stk = stk[:-1]
                    i += 1
                elif c == "\\":
                    d = ln[i + 1:i + 2]
                    if d in ('"', "\\", "$", "`"):
                        w += d
                        wt += d
                    elif d:
                        w += "\\" + d
                        wt += "\\" + d
                    i += 2
                elif c == "$":
                    if ln[i:i + 3] == "$((":
                        push("M", 2)
                        mt = "(("
                        i += 3
                    elif ln[i + 1:i + 2] == "(":
                        sep()
                        push("S", 0)
                        i += 2
                    elif ln[i + 1:i + 2] == "[":
                        push("R", 1)
                        mt = "["
                        i += 2
                    else:
                        w += "$"
                        wt += "$"
                        i += 1
                elif c == "`":
                    sep()
                    push("B")
                    i += 1
                else:
                    seg = re.split(r'["\\$`]', ln[i:], maxsplit=1)[0]
                    w += seg
                    wt += seg
                    i += len(seg)
                continue
            if c in (" ", "\t"):
                emit()
                i += 1
            elif c == "\\":
                if i + 1 < n:
                    w += ln[i + 1]
                    wa = True
                i += 2
            elif c == "'":
                push("Q")
                wa = True
                i += 1
            elif c == '"':
                push("D")
                wa = True
                i += 1
            elif c == "$":
                nx = ln[i + 1:i + 2]
                if nx == "(":
                    if ln[i:i + 3] == "$((":
                        push("M", 2)
                        mt = "(("
                        i += 3
                    else:
                        sep()
                        push("S", 0)
                        i += 2
                elif nx == "'":
                    push("A")
                    wa = True
                    i += 2
                elif nx == "{":
                    d = ln[i:].split("}", 1)[0]
                    w += d + "}"
                    wa = True
                    i += len(d) + 1
                    if "$(" in d or "`" in d:
                        s.runs.append(d + "}")
                elif nx == "[":
                    push("R", 1)
                    mt = "["
                    wa = True
                    i += 2
                else:
                    w += "$"
                    wa = True
                    i += 1
            elif c == "`":
                sep()
                if m == "B":
                    stk = stk[:-1]
                else:
                    push("B")
                i += 1
            elif c == "(":
                if not wa and ln[i:i + 2] == "((":
                    push("M", 2)
                    mt = "(("
                    i += 2
                    continue
                sep()
                if m == "S":
                    dep[len(stk)] = dep.get(len(stk), 0) + 1
                i += 1
            elif c == ")":
                sep()
                if m == "S":
                    if dep.get(len(stk), 0) == 0:
                        stk = stk[:-1]
                    else:
                        dep[len(stk)] -= 1
                i += 1
            elif c in (";", "&", "|"):
                sep()
                i += 1
            elif c == "<":
                if ln[i:i + 3] == "<<<":
                    emit()
                    i += 3
                elif ln[i:i + 2] == "<<":
                    emit()
                    i += 2
                    ds = dq = 0
                    dl = ""
                    if ln[i:i + 1] == "-":
                        ds = 1
                        i += 1
                    while ln[i:i + 1] in (" ", "\t") and i < n:
                        i += 1
                    while i < n:
                        d = ln[i]
                        if d in " \t;&|<>()":
                            break
                        if d in ("'", '"'):
                            dq = 1
                            j = ln[i + 1:].split(d, 1)[0]
                            dl += j
                            i += len(j) + 2
                        elif d == "\\":
                            dq = 1
                            dl += ln[i + 1:i + 2]
                            i += 2
                        else:
                            dl += d
                            i += 1
                    pend.append((dl, dq, ds, sc, nested()))
                else:
                    emit()
                    i += 1
            elif c == ">":
                fd = w if wa and re.fullmatch(r"[0-9]+", w) else "1"
                emit()
                i += 1
                while ln[i:i + 1] == ">":
                    i += 1
                while ln[i:i + 1] in (" ", "\t") and i < n:
                    i += 1
                if fd == "1" and ln[i:i + 1] not in ("(", "&", ""):
                    s.out[sc] = 1
                    tg = True
            elif c == "#":
                if not wa:
                    i = n
                else:
                    w += "#"
                    i += 1
            else:
                seg = ""
                for ch in ln[i:]:
                    if ch in _WORDEND:
                        break
                    seg += ch
                seg = seg or c
                w += seg
                wa = True
                i += len(seg)
        m = stk[-1:]
        if m in ("Q", "A", "D"):
            w += "\n"
            wt += "\n"
            continue
        if m in ("M", "R"):
            mt += "\n"
            continue
        if more and ln.endswith("\\") and i > n:
            continue
        sep()
        for dl, dq, ds, pc, pn in pend:
            body = ""
            while more:
                line()
                cmp = ln.lstrip("\t") if ds else ln
                if cmp == dl:
                    break
                body += ln + "\n"
            if not dq and ("$(" in body or "`" in body):
                s.runs.append(body)
            else:
                s.texts.append(body)
                s.tc.append(pc)
                s.tn.append(pn)
                s.tq.append(dq)
                s.tk.append(f"the heredoc <<{dl}")
        pend = []
    emit()
    return s


def _ci(a: str, b: str) -> bool:
    return a.lower() == b.lower()


def _base(v: str) -> str:
    b = v.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return b[:-4] if b.endswith(".exe") else b


class _Judge:
    def __init__(self, cmd: str) -> None:
        self.s = scan(cmd)
        self.cw: dict[int, str] = {}
        self.cwp: dict[int, str] = {}
        self.ca: dict[int, str] = {}
        self.cr: dict[int, int] = {}
        self.crw: dict[int, str] = {}
        self.run = self.envw = self.envs = self.hasmake = False
        self.frw = ""
        self.nc = 0
        self.dfile = self.dword = ""

    def data(self, j: int) -> int:
        """0: written data; 2: a file the call then runs spoils it (dfile, dword); 1: otherwise."""
        s, c = self.s, self.s.tc[j]
        if s.tn[j] == 1 or self.cw.get(c, "").lower() not in ("cat", "tee", "printf", "echo") or s.out.get(c) != 1:
            return 1
        fs = s.files.get(c, "")
        if self.cw.get(c) == "tee":
            fs += "".join(w + "\n" for w in self.ca.get(c, "").split("\n") if w and not w.startswith("-"))
        files = []
        for f in fs.split("\n"):
            if not f:
                continue
            if any(ch in f for ch in "$`*?["):
                return 1
            if f.lower() == "/dev/null":
                pass
            elif f.lower().startswith(("/dev/", "/proc/")):
                return 1
            files.append(f)
        if not files:
            return 1
        for f in files:
            bn = f.rsplit("/", 1)[-1]
            if f == "/dev/null":
                continue
            if bn.lower() in ("makefile", "gnumakefile") or bn.lower().endswith(".mk"):
                if self.hasmake:
                    self.dfile, self.dword = f, "make"
                    return 2
            for c2 in range(self.nc + 1):
                if c2 == c:
                    continue
                if self.cw.get(c2) == bn:
                    self.dfile, self.dword = f, self.cw[c2]
                    return 2
                if self.cr.get(c2) == 1 and bn.lower() in self.ca.get(c2, "").lower():
                    self.dfile, self.dword = f, self.crw[c2]
                    return 2
                if self.run and s.nested.get(c2) == 1 and bn.lower() in self.ca.get(c2, "").lower():
                    self.dfile, self.dword = f, self.frw
                    return 2
        return 0

    def py(self, j: int) -> bool:
        """A quoted heredoc a lone Python runs as its program, holding the words only in strings and comments (#1142)."""
        s, c = self.s, self.s.tc[j]
        if s.tq[j] != 1 or s.tn[j] == 1 or self.hasmake or (self.envw and self.envs):
            return False
        if not re.fullmatch(r"(python|pypy)[0-9.]*", self.cw.get(c, ""), re.I):
            return False
        out = "\n" + s.files.get(c, "")
        for w in self.ca.get(c, "").split("\n"):
            if not w or w == "-" or re.fullmatch(r"-[BEIOSbdqsuv]+", w, re.I) or ("\n" + w + "\n").lower() in out.lower():
                continue
            return False
        for w in s.files.get(c, "").split("\n"):
            if not w:
                continue
            if any(ch in w for ch in "$`*?["):
                return False
            if w.lower() == "/dev/null":
                continue
            if w.lower().startswith(("/dev/", "/proc/")):
                return False
            for c2 in range(self.nc + 1):
                if c2 != c and (self.cw.get(c2) == w.rsplit("/", 1)[-1] or w.rsplit("/", 1)[-1].lower() in self.ca.get(c2, "").lower()):
                    return False
        for c2 in range(self.nc + 1):
            if c2 == c:
                continue
            if self.cr.get(c2) == 1:
                return False
            w = self.cwp.get(c2, "")
            if ("/" in w and not w.startswith("/")) or w.startswith("$"):
                return False
            w = self.cw.get(c2, "").rsplit("/", 1)[-1]
            if w and (w.lower() + "'" in s.texts[j].lower() or w.lower() + '"' in s.texts[j].lower()):
                return False
        from superlite.guard import judge
        nonce = f"{random.randrange(10**9)}{os.getpid()}{random.randrange(10**5)}"
        saved = os.environ.get("SUPERLITE_GUARD_NONCE")
        os.environ["SUPERLITE_GUARD_NONCE"] = nonce
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                rc, out_text, _ = call(judge.main, ["--py-data"], s.texts[j])
        finally:
            if saved is None:
                os.environ.pop("SUPERLITE_GUARD_NONCE", None)
            else:
                os.environ["SUPERLITE_GUARD_NONCE"] = saved
        return rc == 0 and f"guard: ok {nonce}" in out_text

    def judge(self) -> tuple[bool, str, str]:  # noqa: C901, PLR0912
        """(runs, the subcommand, why); a line over 4096 characters runs with no subcommand named."""
        s, c, cwd, cenv, cens = self.s, 0, False, False, False
        if s.long:
            return True, "", ""
        for k, v in enumerate(s.words):
            nx = s.words[k + 1] if k + 1 < len(s.words) else ""
            if (v.lower().endswith("backlog") or v.lower().endswith("backlog.py")) and nx.lower() in ("decide", "answer", "start", "plan"):
                return True, nx, ""
            if v == "\x01":
                c, cwd, cenv, cens = c + 1, False, False, False
                continue
            b = _base(v)
            cp = k == 0 or s.words[k - 1] == "\x01" or s.words[k - 1].lower() in _RESERVED
            if not cwd:
                if v.lower() not in _RESERVED and not _ASSIGN.match(v):
                    self.cw[c], self.cwp[c], cwd = b, v, True
            else:
                self.ca[c] = self.ca.get(c, "") + v + "\n"
            rw = ""
            if cp and v.startswith("$") and fnmatch.fnmatchcase(nx.lower(), "-*c*"):
                self.run, rw = True, v
            bl = b.lower()
            if any(fnmatch.fnmatchcase(bl, p) for p in _RUNNERS):
                self.run, rw = True, b
            elif bl in ("source", ".", "exec"):
                if cp:
                    self.run, rw = True, b
            elif bl == "env":
                self.envw = cenv = True
            elif fnmatch.fnmatchcase(bl, "--split-string*") or fnmatch.fnmatchcase(bl, "-s*"):
                self.envs = cens = True
            if b == "make":
                self.hasmake = True
            if not rw and cenv and cens:
                rw = "env -S"
            if rw and self.cr.get(c) != 1:
                self.cr[c], self.crw[c] = 1, rw
                self.frw = self.frw or rw
        self.nc = c
        if self.envw and self.envs:
            self.run = True
        if self.run and not self.frw:
            self.frw = "env -S"
        for t in s.runs:
            m = _HIT.search(t.replace("\\", "").replace('"', "").replace("'", ""))
            if m:
                return True, str(m.group(2)), " Matched: an assigned value or an unquoted heredoc holding $( or a backtick; the shell runs it."
        for j, t in enumerate(s.texts):
            m = _HIT.search(t.replace("\\", "").replace('"', "").replace("'", ""))
            if not m:
                continue
            wd = self.data(j)
            if wd == 0 or self.py(j) or (not self.run and wd != 2):
                continue
            c = s.tc[j]
            if self.cr.get(c) == 1:
                why = f" Matched: {s.tk[j]}, which {self.crw[c]} in the same command runs."
            elif wd == 2:
                why = f" Matched: {s.tk[j]}; it writes {self.dfile}, which this call then runs ({self.dword})."
            else:
                why = (f" Matched: {s.tk[j]}; the runner word {self.frw} elsewhere in this call makes it runnable. Write the file in one "
                       f"Bash call and run {self.frw} in another: that passes.")
            return True, str(m.group(2)), why
        return False, "", ""


def judge(cmd: str) -> tuple[bool, str, str]:
    """(the command runs `sl backlog <sub>`, sub ("" when unread), the Matched sentence)."""
    return _Judge(cmd).judge()
