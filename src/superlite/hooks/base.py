"""What every hook predicate shares: the raw hook input, its output buffers, the JSON regex readers and the gate line.

A predicate reads the hook JSON as text with the same regexes the shell hooks used (the first match in document order,
still JSON-escaped), so its decisions do not depend on how a JSON parser orders or repairs the payload. `ctx.exit(code)`
ends the predicate; whatever it printed so far is its result.
"""
from __future__ import annotations

import contextlib
import io
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

S = r"[ \t\n\r\f\v]"  # POSIX [[:space:]]
CNTRL = re.compile(r"[\x00-\x1f\x7f]")  # POSIX [[:cntrl:]]
ROOT = Path(__file__).resolve().parents[3]  # the plugin root
SL_REL = "/skills/subagent-driven-development/scripts/sl"
SID_RE = re.compile(r'"session_id"' + S + r"*:" + S + r'*"([A-Za-z0-9_-]{1,128})"')
_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


class Exit(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


class Ctx:
    """One predicate's run: the raw input, its stdout and stderr text."""

    def __init__(self, raw: str, name: str) -> None:
        self.raw, self.name = raw, name
        self.out: list[str] = []
        self.err: list[str] = []
        self.sd: str | None = None  # the state folder once resolved: the gate line's run id

    def exit(self, code: int = 0) -> NoReturn:
        raise Exit(code)

    def say(self, text: str, end: str = "\n") -> None:
        self.out.append(text + end)

    def warn(self, text: str, end: str = "\n") -> None:
        self.err.append(text + end)

    def search(self, pattern: str | re.Pattern[str], flags: int = 0) -> re.Match[str] | None:
        return re.search(pattern, self.raw, flags) if isinstance(pattern, str) else pattern.search(self.raw)

    def has(self, pattern: str) -> bool:
        return self.search(pattern) is not None

    def raw_str(self, key: str) -> str:
        """The first JSON string value for KEY, still JSON-escaped ("" when absent)."""
        m = re.search('"' + key + '"' + S + "*:" + S + r'*"((?:[^"\\]|\\.)*)"', self.raw, re.S)
        return str(m.group(1)) if m else ""

    def jstr(self, key: str, nl: str = " ", tab: str = " ") -> str:
        """raw_str decoded the way the shell hooks did: \\\\ \\" \\/ exactly, \\n and \\t to `nl` and `tab`, \\r dropped."""
        s = self.raw_str(key)
        s = s.replace("\\\\", "\x01").replace('\\"', '"').replace("\\n", nl).replace("\\r", "").replace("\\t", tab)
        return s.replace("\\/", "/").replace("\x01", "\\")

    def sid(self) -> str:
        m = SID_RE.search(self.raw)
        return str(m.group(1)) if m else ""

    def gate(self, hook: str, decision: str, rule: str, tool: str, target: str) -> None:
        gate(self.raw, hook, decision, rule, tool, target, self.sd)


def env(name: str) -> str:
    return os.environ.get(name, "")


def lower(s: str) -> str:
    """ASCII lower case, as the shell hooks' builtin substitution."""
    return s.translate(_LOWER)


def pwd() -> str:
    """$PWD the way bash sees it: the inherited PWD while it names the working folder, else the physical one."""
    real = os.getcwd()
    p = os.environ.get("PWD", "")
    try:
        if p.startswith("/") and os.path.samefile(p, real):
            return p
    except OSError:
        pass
    return real


def tel_value(value: str, cut: int = 200) -> str | None:
    """A telemetry string as the shell writer made it: cut, control characters as blanks, empty as null."""
    return CNTRL.sub(" ", value[:cut]) if value else None


def tel_on() -> bool:
    from superlite.core import telemetry
    return telemetry.events_path() is not None


def emit(kind: str, raw: str, sd: str | None = None, cwd: str | None = None, session: str | None = None,
         **fields: object) -> None:
    """One telemetry line with the session and cwd of the hook input (as hooks/telemetry.sh read them); never raises."""
    try:
        from superlite.core import telemetry
        if cwd is None:
            m = re.search('"cwd"' + S + "*:" + S + r'*"([^"\\]*)"', raw)
            cwd = m.group(1) if m and m.group(1) else pwd()
        if session is None:
            sm = SID_RE.search(raw)
            session = sm.group(1) if sm else ""
        telemetry.emit(kind, sd=sd or os.environ.get("SUPERLITE_STATE_DIR") or None, cwd=cwd or pwd(),
                       session=session or None, **fields)
    except Exception:  # noqa: BLE001  telemetry fails open
        pass


def gate(raw: str, hook: str, decision: str, rule: str, tool: str, target: str, sd: str | None = None) -> None:
    tg = target.split("\n", 1)[0].split("<<", 1)[0]
    emit("gate", raw, sd, hook=tel_value(hook), decision=tel_value(decision), rule=tel_value(rule), tool=tel_value(tool),
         target=tel_value(tg))


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def esc(s: str, nl: str = " ", tab: str = " ") -> str:
    """JSON string content as the shell hooks escaped it: \\ and ", newline to `nl`, CR dropped, tab to `tab`."""
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", nl).replace("\r", "").replace("\t", tab)


def append(path: str | Path, line: str) -> None:
    try:
        with open(path, "a", encoding="utf-8", newline="") as f:
            f.write(line)
    except OSError:
        pass


def read(path: str | Path) -> str:
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            return f.read().split("\0", 1)[0]
    except OSError:
        return ""


def first_line(path: str | Path) -> str:
    """The first line of a file, CR dropped ("" when unreadable)."""
    try:
        if not os.path.isfile(path):
            return ""
        with open(path, "rb") as f:
            line = f.read(65536).split(b"\n", 1)[0].split(b"\0", 1)[0]
    except OSError:
        return ""
    line = line[:-1] if line.endswith(b"\r") else line
    return line.decode("utf-8", "surrogateescape")


def sl(*args: str, cwd: str | None = None, extra: dict[str, str] | None = None, timeout: float | None = None,
       stdin: str | None = None) -> subprocess.CompletedProcess[str] | None:
    """Run `bash <plugin>/.../sl ARGS` quietly; None when it cannot start or times out."""
    try:
        return subprocess.run(["bash", hook_root() + SL_REL, *args], cwd=cwd, env={**os.environ, **(extra or {})}, text=True,
                              input=stdin if stdin is not None else "", capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None


def call(main: Callable[[list[str]], int | None], argv: list[str], stdin: str = "", merge: bool = False) -> tuple[int, str, str]:
    """Run a packaged tool's main in this process: (exit code, stdout, stderr); an exception counts as exit 1. With
    `merge` stderr goes into the stdout text, in order (a shell's 2>&1)."""
    out = io.StringIO()
    err = out if merge else io.StringIO()
    saved = sys.stdin
    sys.stdin = io.StringIO(stdin)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = main(argv)
                code = int(rc or 0)
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
            except Exception:  # noqa: BLE001  a failed tool is a failed call
                code = 1
    finally:
        sys.stdin = saved
    return code, out.getvalue(), err.getvalue()


def hook_root() -> str:
    """The plugin root as the shell hooks spelled it: the dispatcher's logical path (SL_HOOK_ROOT), else this file's."""
    return os.environ.get("SL_HOOK_ROOT") or str(ROOT)


def python_set_broken() -> bool:
    """SUPERLITE_PYTHON names no runnable interpreter: the checks that ran their helper through it (compact-nudge,
    pre-compact) print nothing, as that helper's failed start did."""
    import shutil
    p = os.environ.get("SUPERLITE_PYTHON", "")
    if not p:
        return False
    if os.path.isfile(p):
        return not os.access(p, os.X_OK)
    first = p.split()[0] if p.split() else ""
    return not (first and (os.access(first, os.X_OK) and os.path.isfile(first) or shutil.which(first)))


def strip_nl(s: str) -> str:
    """Trailing newlines dropped, as a shell $(...) does."""
    return s.rstrip("\n")
