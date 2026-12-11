"""block-unsafe-kill (PreToolUse: Bash, PowerShell, Monitor): block commands that kill processes by name or pattern (pkill,
killall, taskkill /IM or /FI, Stop-Process -Name, Get-Process | Stop-Process, kill ... -1) and `kill PID` of a service
shared with the user (Xcode, the Simulator, herdr, claude, launchd ...). Killing your own PIDs is allowed. Fleet workers
(SUPERLITE_FLEET_WORKER set, role not lead) also never run git checkout, restore or stash (rule worker-git, #889) nor a
ps or pgrep form that prints other processes' arguments (rule worker-ps, #1376).

Only a command word is read (#666): the command string is split into simple commands the way the shell does (quotes,
escapes, comments, redirects, heredocs, substitutions) and each command word is judged after assignments, control words
and wrappers (env, sudo, nohup, xargs, timeout ...). The bodies the shell would run are read as commands too: $(...),
backticks, <(...), `sh -c`, eval, `env -S`, `find -exec`, `cmd /c`, `powershell -Command` and the heredoc or here-string
of a stdin shell. Command words match case-insensitively (ASCII), option letters of ps, pgrep and pkill exactly.
Exit 2 blocks (message on stderr); anything else exits 0 with no output.
"""
from __future__ import annotations

import re
import shutil
import subprocess

from superlite.hooks.base import Ctx, env

BLOCK_MSG = ("Blocked: this command kills processes by name or pattern, which can stop other sessions' processes. End only processes you "
             "started, in the same call that started them: helper & pid=$!; ...; kill $pid. To end the children of this call's shell: "
             "pkill -P $$ <pattern>. If you have it, your harness's stop tool ends a background command (Claude Code: TaskStop). To find "
             "the PID of one you started earlier: pgrep -f <pattern>, check the list holds only yours, then kill <PID>. An auto-mode "
             "classifier may refuse kill <PID> of a process from an earlier call: leave that process to end on its own (to wait for its "
             "end: sl fleet wait --pid <PID>) and start the next helper so it ends by itself (a loop with a deadline). Windows: taskkill "
             "/PID <PID>.")
PS_MSG = ("Blocked: this command kills processes by name or pattern, which can stop other sessions' processes. End only processes you "
          "started, in the same call that started them: $p = Start-Process <cmd> -PassThru; ...; Stop-Process -Id $p.Id. If you have "
          "it, your harness's stop tool ends a background command (Claude Code: TaskStop). An auto-mode classifier may refuse "
          "Stop-Process -Id <PID> of a process from an earlier call: leave that process to end on its own and start the next helper so "
          "it ends by itself (a loop with a deadline).")
GIT_MSG = ("Blocked: fleet workers never run git checkout, git restore or git stash (also behind -C <dir> and other git options): the run "
           "root is shared with other workers and the coordinator, and a dirty git status is its normal state. Leave files you did not "
           "change alone; to undo your own edit, edit the file back.")
PSARGS_MSG = ("Blocked: fleet workers never print other processes' arguments: they can hold credentials, and the output goes into your "
              "transcript. Name the columns: ps -o pid,comm (every process: ps -eo pid,comm; one: ps -o pid,comm -p <PID>), without "
              "args, command, cmd, -O or a format option such as -f or u. To find a PID: pgrep -f <pattern>, which prints PIDs only "
              "(not -a, not -l with -f).")
RE_PS = re.compile(r"(^|[^a-z0-9_]|\\[nrtbf])(ps|pgrep)([^a-z0-9_]|\Z)", re.I)
RE_PKILL_SIG = re.compile(r"^-([0-9]+|(SIG)?(HUP|INT|QUIT|ILL|TRAP|ABRT|FPE|KILL|BUS|SEGV|SYS|PIPE|ALRM|TERM|URG|STOP|TSTP|CONT|CHLD|TTIN|"
                          r"TTOU|IO|XCPU|XFSZ|VTALRM|PROF|WINCH|USR1|USR2))\Z", re.I)
RE_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*[+]?=")
RE_HEX = re.compile(r"^[0-9a-fA-F]{4}\Z")
RE_SHARED = re.compile(r"^(xcode|simulator|mcpbridge|sourcekitservice|com\.apple\.dt\..*|com\.apple\.coresimulator.*|herdr|claude|launchd|"
                       r"windowserver|finder|dock|loginwindow)\Z", re.I | re.S)
CONTROL = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}"}
WRAP_VALS = {"env": " -u -C -P ", "sudo": " -u -g -h -p -C -D -r -t -U -T -R ", "doas": " -u -g -h -p -C -D -r -t -U -T -R ",
             "exec": " -a ", "nice": " -n ", "timeout": " -s -k ", "xargs": " -I -J -L -n -P -s -d -E -a -R ", "stdbuf": " -i -o -e ",
             "caffeinate": " -t -w ", "watch": " -n ", "nohup": " ", "time": " ", "command": " ", "builtin": " ", "setsid": " "}
_LOW = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
BASH_STOP = frozenset(" \t\n;&|()<>'\"\\`$")
PS_STOP = BASH_STOP | {"{", "}"}


def low(s: str) -> str:
    return s.translate(_LOW)


def _digits(s: str) -> bool:
    return bool(s) and all("0" <= c <= "9" for c in s)


def decode(raw: str) -> str | None:
    """The command string as the shell hook decoded it, or None when the hook passes before decoding."""
    k = raw.find('"command"')
    if k < 0:
        return None
    t = raw[k + 9:]
    m = re.match(r"^[ \t\n\r\f\v]*:[ \t\n\r\f\v]*\"", t)
    if not m:
        return None
    t = t[m.end():].replace("\\\\", "\x01").replace('\\"', "\x02")
    if '"' not in t:
        return None
    return t.split('"', 1)[0]


def fast_pass(cmd: str, worker: bool) -> bool:
    """No kill word anywhere (a \\u escape could hide one); a fleet worker's git, ps or pgrep word goes on too."""
    lc = low(cmd)
    if "kill" in lc or "stop-process" in lc or "spps" in lc or "\\u" in lc:
        return False
    return not worker or ("git" not in lc and not RE_PS.search(cmd))


def unescape(cmd: str) -> str:
    cmd = cmd.replace("\\n", "\n").replace("\\t", "\t").replace("\\r", " ").replace("\\b", " ").replace("\\f", " ").replace("\\/", "/")
    cmd = cmd.replace("\x02", '"')
    while "\\u" in cmd:
        pre, post = cmd.split("\\u", 1)
        hx, post = post[:4], post[4:]
        ch = "x"
        if RE_HEX.match(hx):
            v = int(hx, 16)
            ch = " " if v < 32 else "\x01" if v == 92 else chr(v) if v < 127 else "x"
        cmd = pre + ch + post
    return cmd.replace("\x01", "\\")


class Blocked(Exception):
    def __init__(self, rule: str, msg: str, target: str) -> None:
        super().__init__(rule)
        self.rule, self.msg, self.target = rule, msg, target


class Lexer:  # one pass per queued body; state is shared, as in the shell hook
    def __init__(self, cmd: str, mode: str, worker: bool) -> None:
        self.cmd, self.worker = cmd, worker
        self.QT: list[str] = [cmd]
        self.QM: list[str] = [mode]
        self.mode = mode
        self.pids: str = ""
        self.pgp = False
        self.found: str = ""
        self.stdinsh = False
        self.body = ""
        self.hb = ""
        self.t, self.i = "", 0
        self.W: list[str] = []
        self.wd: list[str] = []
        self.inword = False
        self.rd = ""
        self.hd: list[tuple[str, bool, bool]] = []
        self.hsl: list[str] = []
        self.wq = False

    def queue(self, text: str, mode: str) -> None:
        self.QT.append(text)
        self.QM.append(mode)

    def block(self) -> None:
        raise Blocked("kill-pattern", PS_MSG if self.QM[0] == "ps" else BLOCK_MSG, self.cmd)

    # --- the scanner over self.t from self.i
    def _find(self, chars: str) -> int:
        t, i = self.t, self.i
        best = -1
        for c in chars:
            k = t.find(c, i)
            if k >= 0 and (best < 0 or k < best):
                best = k
        return best

    def _take1(self) -> str:
        c = self.t[self.i:self.i + 1]
        self.i = min(self.i + 1, len(self.t))
        return c

    def _nxt(self, s: str) -> bool:
        return self.t.startswith(s, self.i)

    def scan_paren(self, depth: int) -> None:  # noqa: C901, PLR0912
        acc: list[str] = []
        t = self.t
        while True:
            j = self._find("'\"`()\\")
            if j < 0:
                self.body = "".join(acc) + t[self.i:]
                self.i = len(t)
                return
            acc.append(t[self.i:j])
            c = t[j]
            self.i = j + 1
            if c == "(":
                depth += 1
                acc.append(c)
            elif c == ")":
                depth -= 1
                if depth == 0:
                    self.body = "".join(acc)
                    return
                acc.append(c)
            elif c == "'":
                acc.append(c)
                k = t.find("'", self.i)
                if k >= 0:
                    acc.append(t[self.i:k] + "'")
                    self.i = k + 1
                else:
                    acc.append(t[self.i:])
                    self.i = len(t)
            elif c == '"':
                acc.append(c)
                while True:
                    k = self._find('"\\')
                    if k < 0:
                        acc.append(t[self.i:])
                        self.i = len(t)
                        break
                    acc.append(t[self.i:k])
                    c = t[k]
                    self.i = k + 1
                    acc.append(c)
                    if c == '"':
                        break
                    acc.append(self._take1())
            elif c == "`":
                if self.mode == "ps":
                    acc.append(c + self._take1())
                else:
                    acc.append(c)
                    k = t.find("`", self.i)
                    if k >= 0:
                        acc.append(t[self.i:k] + "`")
                        self.i = k + 1
                    else:
                        acc.append(t[self.i:])
                        self.i = len(t)
            elif self.mode == "ps":
                acc.append(c)
            else:
                acc.append(c + self._take1())

    def scan_tick(self) -> None:
        acc: list[str] = []
        t = self.t
        while True:
            j = self._find("`\\")
            if j < 0:
                self.body = "".join(acc) + t[self.i:]
                self.i = len(t)
                return
            acc.append(t[self.i:j])
            c = t[j]
            self.i = j + 1
            if c == "`":
                self.body = "".join(acc)
                return
            acc.append(c + self._take1())

    def ansi_scan(self) -> None:
        t = self.t
        while True:
            j = self._find("'\\")
            if j < 0:
                self.wd.append(t[self.i:])
                self.i = len(t)
                return
            self.wd.append(t[self.i:j])
            c = t[j]
            self.i = j + 1
            if c == "'":
                return
            self.wd.append(self._take1())

    def dollar(self) -> None:
        if self._nxt("(("):
            self.i += 2
            self.scan_paren(2)
            self.wd.append("$_")
        elif self._nxt("("):
            self.i += 1
            self.scan_paren(1)
            self.queue(self.body, self.mode)
            self.wd.append("$_")
        elif self._nxt("{"):
            k = self.t.find("}", self.i)
            self.i = k + 1 if k >= 0 else len(self.t)
            self.wd.append("$_")
        else:
            self.wd.append("$")

    def dq_scan(self) -> None:
        t = self.t
        while True:
            j = self._find('"\\$`')
            if j < 0:
                self.wd.append(t[self.i:])
                self.i = len(t)
                return
            self.wd.append(t[self.i:j])
            c = t[j]
            self.i = j + 1
            if c == '"':
                if self.mode == "ps" and self._nxt('"'):
                    self.wd.append('"')
                    self.i += 1
                    continue
                return
            if c == "\\":
                if self.mode == "ps":
                    self.wd.append(c)
                else:
                    n = t[self.i:self.i + 1]
                    if n and n in '"\\$`':
                        self.wd.append(n)
                        self.i += 1
                    elif n == "\n":
                        self.i += 1
                    else:
                        self.wd.append(c)
            elif c == "`":
                if self.mode == "ps":
                    self.wd.append(self._take1())
                else:
                    self.scan_tick()
                    self.queue(self.body, self.mode)
                    self.wd.append("$_")
            else:
                self.dollar()

    def redirect(self, c: str) -> None:
        if self._nxt("("):
            self.i += 1
            self.scan_paren(1)
            self.queue(self.body, self.mode)
            self.wd.append("$_")
            self.inword = True
            return
        if self.mode == "ps" and c == "<" and self._nxt("#"):
            k = self.t.find("#>", self.i)
            self.i = k + 2 if k >= 0 else len(self.t)
            return
        if self.inword and _digits("".join(self.wd)):
            self.wd, self.inword, self.wq = [], False, False
        else:
            self.end_word()
        if c == "<":
            if self._nxt("<<"):
                self.i += 2
                self.rd = "hs"
            elif self._nxt("<-"):
                self.i += 2
                self.rd = "hdd"
            elif self._nxt("<"):
                self.i += 1
                self.rd = "hd"
            elif self._nxt(">") or self._nxt("&"):
                self.i += 1
                self.rd = "file"
            else:
                self.rd = "file"
        else:
            if self._nxt(">") or self._nxt("|") or self._nxt("&"):
                self.i += 1
            self.rd = "file"

    def end_word(self) -> None:
        if not self.inword:
            return
        self.inword = False
        w = "".join(self.wd)
        self.wd = []
        if self.rd == "":
            self.W.append(w)
        elif self.rd in ("hd", "hdd"):
            self.hd.append((w, self.rd == "hdd", self.wq))
        elif self.rd == "hs":
            self.hsl.append(w)
        self.rd = ""
        self.wq = False

    def end_cmd(self, kind: str) -> None:
        self.end_word()
        self.rd = ""
        if self.W:
            self.judge(self.W)
        self.W = []
        if kind not in ("pipe", "hold"):
            self.pgp = False

    def heredoc_subs(self) -> None:
        saved = (self.t, self.i)
        self.t, self.i = self.hb, 0
        while len(self.QT) < 32:
            j = self._find("\\$`")
            if j < 0:
                break
            c = self.t[j]
            self.i = j + 1
            if c == "\\":
                self._take1()
            elif c == "`":
                self.scan_tick()
                self.queue(self.body, "bash")
            elif self._nxt("(("):
                self.i += 2
                self.scan_paren(2)
            elif self._nxt("("):
                self.i += 1
                self.scan_paren(1)
                self.queue(self.body, "bash")
        self.t, self.i = saved

    def flush_line(self) -> None:
        for d, dash, quoted in self.hd:
            rest2 = "\n" + self.t[self.i:]
            if dash:
                m = re.search("\n\t*" + re.escape(d) + "\n", rest2) or re.search("\n\t*" + re.escape(d) + r"\Z", rest2)
            else:
                m = re.search("\n" + re.escape(d) + "\n", rest2) or re.search("\n" + re.escape(d) + r"\Z", rest2)
            if not m:
                self.hb = rest2[1:]
                self.i = len(self.t)
            else:
                after = rest2[m.start():]
                cut = re.match("\n\t*" + re.escape(d) if dash else "\n" + re.escape(d), after)
                after = after[cut.end():] if cut else after
                after = after.removeprefix("\n")
                self.i = len(self.t) - len(after)
                self.hb = rest2[1:m.start()]
            if self.stdinsh:
                self.queue(self.hb, "bash")
            elif not quoted:
                self.heredoc_subs()
        self.hd = []
        if self.stdinsh:
            for h in self.hsl:
                self.queue(h, "bash")
        self.hsl = []
        self.stdinsh = False

    def lex(self, text: str, mode: str) -> None:  # noqa: C901, PLR0912, PLR0915
        self.t, self.i, self.mode = text, 0, mode
        self.W, self.wd, self.inword, self.rd, self.hd, self.hsl = [], [], False, "", [], []
        self.stdinsh, self.wq, self.pgp = False, False, False
        stop = PS_STOP if mode == "ps" else BASH_STOP
        t, n = self.t, len(text)
        while self.i < n:
            i = self.i
            if not self.inword:
                if t[i] == "#":
                    k = t.find("\n", i)
                    self.i = k if k >= 0 else n
                    continue
                if mode == "ps" and t[i] == "@" and t[i + 1:i + 2] in ("'", '"') and i + 1 < n:
                    q = t[i + 1]
                    k = t.find("\n" + q + "@", i)
                    self.i = k + 3 if k >= 0 else n
                    self.wd.append("x")
                    self.inword = True
                    continue
            j = i
            while j < n and t[j] not in stop:
                j += 1
            if j > i:
                self.wd.append(t[i:j])
                self.inword = True
                self.i = j
                continue
            c = t[i]
            self.i = i + 1
            if c in " \t":
                self.end_word()
            elif c == "\n":
                self.end_cmd("other")
                self.flush_line()
            elif c == ";":
                self.end_cmd("other")
            elif c == "&":
                if self._nxt(">"):
                    self.i += 1
                    if self._nxt(">"):
                        self.i += 1
                    self.end_word()
                    self.rd = "file"
                elif self._nxt("&"):
                    self.i += 1
                    self.end_cmd("other")
                else:
                    self.end_cmd("other")
            elif c == "|":
                if self._nxt("|"):
                    self.i += 1
                    self.end_cmd("other")
                elif self._nxt("&"):
                    self.i += 1
                    self.end_cmd("pipe")
                else:
                    self.end_cmd("pipe")
            elif c in "()":
                self.end_cmd("other")
            elif c in "{}":
                self.end_cmd("hold")
            elif c in "<>":
                self.redirect(c)
            elif c == "'":
                self.inword = self.wq = True
                self._squote()
                if mode == "ps":
                    while self._nxt("'"):
                        self.wd.append("'")
                        self.i += 1
                        self._squote()
            elif c == '"':
                self.inword = self.wq = True
                self.dq_scan()
            elif c == "`":
                self.inword = True
                if mode == "ps":
                    if self._nxt("\n"):
                        self.i += 1
                    else:
                        self.wd.append(self._take1())
                else:
                    self.scan_tick()
                    self.queue(self.body, mode)
                    self.wd.append("$_")
            elif c == "\\":
                self.inword = self.wq = True
                if mode == "ps":
                    self.wd.append(c)
                elif self._nxt("\n"):
                    self.i += 1
                else:
                    self.wd.append(self._take1())
            elif c == "$":
                self.inword = True
                if mode == "bash" and self._nxt("'"):
                    self.i += 1
                    self.wq = True
                    self.ansi_scan()
                elif mode == "bash" and self._nxt('"'):
                    self.wq = True
                else:
                    self.dollar()
        self.end_cmd("other")
        self.flush_line()

    def _squote(self) -> None:
        k = self.t.find("'", self.i)
        if k >= 0:
            self.wd.append(self.t[self.i:k])
            self.i = k + 1
        else:
            self.wd.append(self.t[self.i:])
            self.i = len(self.t)

    # --- the judge
    def add_pids(self, v: str) -> None:
        for x in v.split(","):
            if _digits(x):
                self.found += "," + x

    def judge(self, a: list[str]) -> None:  # noqa: C901, PLR0911, PLR0912, PLR0915
        n, i, viaargs = len(a), 0, False
        while i < n:
            w = a[i]
            if RE_ASSIGN.match(w):
                i += 1
                continue
            base = w.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
            if low(base[-4:]) == ".exe":
                base = base[:-4]
            b = low(base)
            if b in CONTROL:
                i += 1
                continue
            if b in WRAP_VALS:
                i += 1
                if b in ("xargs", "watch"):
                    viaargs = True
                vals = low(WRAP_VALS[b])
                while i < n:
                    t = a[i]
                    if t == "--":
                        i += 1
                        break
                    if not (t.startswith("-") and len(t) > 1):
                        break
                    if b == "env" and low(t) == "-s":
                        if i + 1 < n:
                            self.queue(a[i + 1], self.mode)
                        return
                    if b == "command" and low(t) == "-v":
                        return
                    i += 2 if f" {low(t)} " in vals else 1
                if b == "timeout":
                    i += 1
                continue
            if b == "pkill":
                if self.mode != "ps" and not viaargs:
                    j = i + 1
                    if j < n and RE_PKILL_SIG.match(a[j]):
                        j += 1
                    if pkill_own_children(a[j:]):
                        return
                self.block()
            if b == "killall":
                self.block()
            if b == "git":
                if not self.worker:
                    return
                j = i + 1
                while j < n:
                    t = low(a[j])
                    if t in ("-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--shallow-file",
                             "--attr-source"):
                        j += 2
                    elif t in ("--exec-path", "--html-path", "--man-path", "--info-path", "--version", "--help", "-h", "-v"):
                        return
                    elif t.startswith("-"):
                        j += 1
                    else:
                        break
                if j < n and low(a[j]) in ("checkout", "restore", "stash"):
                    raise Blocked("worker-git", GIT_MSG, self.cmd)
                return
            if b == "taskkill":
                if any(low(x) in ("/im", "//im", "-im", "/fi", "//fi", "-fi") for x in a[i + 1:]):
                    self.block()
                return
            if b == "eval":
                if i + 1 < n:
                    self.queue(" ".join(a[i + 1:]), self.mode)
                return
            if b == "cmd":
                for j in range(i + 1, n):
                    if low(a[j]) in ("/c", "/k", "/r", "//c", "//k", "//r"):
                        if j + 1 < n:
                            self.queue(" ".join(a[j + 1:]), self.mode)
                        break
                return
            if b in ("powershell", "pwsh"):
                for j in range(i + 1, n):
                    if low(a[j]) in ("-c", "-command", "-cwa", "-commandwithargs"):
                        if j + 1 < n:
                            self.queue(" ".join(a[j + 1:]), "ps")
                        break
                return
            if b in ("sh", "bash", "zsh", "dash", "ksh", "ash"):
                cflag = sflag = False
                j = i + 1
                while j < n:
                    t = a[j]
                    if t == "--":
                        j += 1
                        break
                    if low(t) in ("--rcfile", "--init-file", "-o", "+o"):
                        j += 2
                        continue
                    if t[:1] in ("-", "+") and len(t) > 1:
                        if not t.startswith("--") and t.startswith("-"):
                            cflag = cflag or "c" in low(t[1:])
                            sflag = sflag or "s" in low(t[1:])
                        j += 1
                        continue
                    break
                if cflag:
                    if j < n:
                        self.queue(a[j], self.mode)
                elif sflag or j >= n:
                    self.stdinsh = True
                return
            if b == "find":
                j = i + 1
                while j < n:
                    if low(a[j]) in ("-exec", "-execdir", "-ok", "-okdir"):
                        k = j + 1
                        sub: list[str] = []
                        while k < n and a[k] not in (";", "+"):
                            sub.append(a[k])
                            k += 1
                        if sub:
                            self.judge(sub)
                        j = k
                    j += 1
                return
            if b in ("get-process", "gps"):
                self.pgp = True
                return
            if b == "ps":
                if self.mode == "ps":
                    self.pgp = True
                elif self.worker and ps_scan(a[i + 1:]):
                    raise Blocked("worker-ps", PSARGS_MSG, self.cmd)
                return
            if b == "pgrep":
                if self.mode != "ps" and self.worker and pgrep_scan(a[i + 1:]):
                    raise Blocked("worker-ps", PSARGS_MSG, self.cmd)
                return
            if b in ("kill", "stop-process", "spps"):
                self.found = ""
                j = i + 1
                if self.mode == "ps" or b != "kill":
                    hasid = False
                    while j < n:
                        t = a[j]
                        j += 1
                        if t.startswith("-"):
                            p, v = t[1:], ""
                            if ":" in p:
                                p, v = p.split(":", 1)
                            if low(p) in ("n", "na", "nam", "name", "processname"):
                                self.block()
                            if low(p) in ("i", "id"):
                                hasid = True
                                if not v and j < n:
                                    v = a[j]
                                    j += 1
                                self.add_pids(v)
                            continue
                        self.add_pids(t)
                    if not hasid and "," not in self.found and self.pgp:
                        self.block()
                    self.pids += self.found
                else:
                    probe, opts = False, True
                    while j < n:
                        t = a[j]
                        j += 1
                        if opts:
                            if t == "--":
                                opts = False
                                continue
                            if low(t) in ("-s", "-n"):
                                opts = False
                                if j < n and a[j] == "0":
                                    probe = True
                                j += 1
                                continue
                            if t == "-0":
                                probe, opts = True, False
                                continue
                            if low(t) == "-l":
                                probe = True
                                break
                            if t.startswith("-") and len(t) > 1:
                                opts = False
                                continue
                            opts = False
                        if t == "-1":
                            self.block()
                        if _digits(t):
                            self.found += "," + t
                    if not probe:
                        self.pids += self.found
                return
            return


def pkill_own_children(a: list[str]) -> bool:  # noqa: C901, PLR0911, PLR0912
    """The words after pkill select only children of this shell: every -P value is exactly $$ (#1639)."""
    n, i, have_p, pat = len(a), 0, False, False
    while i < n:
        w = a[i]
        if "$" in w and w not in ("-P$$", "--parent=$$") and w != "$$":
            return False
        if pat:
            if w.startswith("-"):
                return False
            i += 1
            continue
        if w == "--":
            break
        if w in ("-P", "--parent"):
            if (a[i + 1] if i + 1 < n else "") != "$$":
                return False
            have_p = True
            i += 2
        elif w in ("-P$$", "--parent=$$"):
            have_p = True
            i += 1
        elif w.startswith(("-P", "--parent")):
            return False
        elif w == "--signal":
            v = a[i + 1] if i + 1 < n else ""
            if not v or v.startswith("-"):
                return False
            i += 2
        elif (w.startswith("--signal=") and len(w) > 9) or w in ("--full", "--exact", "--ignore-case", "--newest", "--oldest", "--echo"):
            i += 1
        elif len(w) > 1 and w[0] == "-" and w[1] in "aefilnoxAHIL":
            if any(c not in "aefilnoxAHIL" for c in w[1:]):
                return False
            i += 1
        elif w.startswith("-"):
            return False
        else:
            pat = True
            i += 1
    return have_p


def ps_scan(a: list[str]) -> bool:  # noqa: C901, PLR0912
    """The words after ps print other processes' arguments."""
    n, i = len(a), 0
    st = {"cols": 0, "bad": False}
    fmt = False

    def cols(x: str) -> None:
        st["cols"] += 1
        if "%a" in x:
            st["bad"] = True
        for t in x.replace(",", " ").split("\n", 1)[0].split():
            if low(t.split("=", 1)[0].split(":", 1)[0]) in ("args", "command", "cmd"):
                st["bad"] = True

    while i < n:
        w = a[i]
        i += 1
        dash = False
        if w.startswith("--help") or w in ("--version", "-V"):
            return False
        if w == "--format":
            if i < n:
                cols(a[i])
            i += 1
            continue
        if w.startswith("--format="):
            cols(w[9:])
            continue
        if w == "--" or (w.startswith("--") and "=" in w[2:]):
            continue
        if w.startswith("--"):
            if i < n and not a[i].startswith("-"):
                i += 1
            continue
        if w.startswith("-") and len(w) > 1:
            rest, dash = w[1:], True
        elif w.startswith("$") or w[:1].isdigit() and "0" <= w[:1] <= "9":
            continue
        else:
            rest = w
        ofmt, val = ("fFjlvME", "CGgpqstUuk") if dash else ("ujlsvXfe", "pqtUk")
        for k, ch in enumerate(rest):
            if ch == "o":
                v = rest[k + 1:]
                if not v:
                    if i < n:
                        v = a[i]
                    i += 1
                cols(v)
                break
            if ch == "O":
                st["bad"] = True
            elif ch in ofmt:
                fmt = True
            elif ch in val:
                if k + 1 == len(rest) and i < n and not a[i].startswith("-"):
                    i += 1
                break
    return not (st["cols"] > 0 and not st["bad"] and not fmt)


def pgrep_scan(a: list[str]) -> bool:
    """pgrep lists the matched processes' arguments (-a, --list-full, -l with -f)."""
    n, i, lf = len(a), 0, 0
    while i < n:
        w = a[i]
        i += 1
        if w == "--list-full":
            return True
        if w == "--":
            break
        if w.startswith("--") or w == "-" or not (w.startswith("-") and len(w) > 1):
            continue
        rest = w[1:]
        for k, ch in enumerate(rest):
            if ch == "a":
                return True
            if ch == "l":
                lf |= 1
            elif ch == "f":
                lf |= 2
            elif ch in "dGgPstUuFr":
                if k + 1 == len(rest):
                    i += 1
                break
    return lf == 3


def tool_of(raw: str) -> str:
    k = raw.find('"tool_name"')
    if k < 0:
        return ""
    m = re.match(r'^[ \t\n\r\f\v]*:[ \t\n\r\f\v]*"(Bash|PowerShell|Monitor)"', raw[k + 11:])
    return str(m.group(1)) if m else ""


def check(raw: str) -> tuple[str, str, str, str] | None:
    """(rule, message, tool, gate target) when the command is blocked, else None."""
    tool = tool_of(raw)
    if not tool:
        return None
    mode = "ps" if tool == "PowerShell" else "bash"
    cmd = decode(raw)
    if not cmd:
        return None
    worker = bool(env("SUPERLITE_FLEET_WORKER")) and env("SUPERLITE_FLEET_ROLE") != "lead"
    if fast_pass(cmd, worker):
        return None
    cmd = unescape(cmd)
    lx = Lexer(cmd, mode, worker)
    try:
        qi = 0
        while qi < len(lx.QT) and qi < 32:
            lx.lex(lx.QT[qi], lx.QM[qi])
            qi += 1
    except Blocked as b:
        return b.rule, b.msg, tool, b.target
    if lx.pids and shutil.which("ps"):
        pids = lx.pids[1:]
        try:
            out = subprocess.run(["ps", "-o", "comm=", "-p", pids], capture_output=True, text=True, errors="replace").stdout
        except OSError:
            out = ""
        for line in out.split("\n"):
            base = line.rsplit("/", 1)[-1]
            if RE_SHARED.match(base):
                return ("shared-service", f"Blocked: kill {pids} would stop {base}, a service shared with the user and other sessions. Ask "
                        "the user to stop it; do not kill it yourself.", tool, f"kill {pids} ({base})")
    return None


def unsafe_kill(ctx: Ctx) -> None:
    hit = check(ctx.raw)
    if hit is None:
        ctx.exit(0)
    rule, msg, tool, target = hit
    ctx.gate("block-unsafe-kill", "block", rule, tool, target)
    ctx.warn(msg)
    ctx.exit(2)
