#!/usr/bin/env python3
"""The machine's admission for full test runs (#655, per toolchain #659).

`<home>/machine.json` `{"admission": ["<gate>", "run", "--"]}` names an argv prefix that decides when a full run
starts. `admission_command` reads it; `run_admitted` runs a command through it and tells, with a start marker the
command touches as its first act, when the gate admitted the run. Stdlib only.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

POLL = 0.5  # seconds between checks
SHOW_AFTER = 1.0  # seconds before the wait line and note


class NotAdmitted(Exception):  # the gate exited or could not start before the marker showed
    def __init__(self, returncode: int | None, reason: str, text: str = "") -> None:
        super().__init__(reason)
        self.returncode, self.reason, self.text = returncode, reason, text


class AdmissionBusy(Exception):  # wait_limit passed before the marker showed; the gate was killed
    def __init__(self, seconds: float, name: str) -> None:
        super().__init__(f"{name} did not start the full run after {seconds} s")
        self.seconds, self.name = seconds, name


class Admission(NamedTuple):  # how one toolchain's full run is admitted
    mode: str | None  # "command", "self", "lock"; None: no key
    argv: list[str] | None
    note: str | None
    warning: str | None


NONE = Admission(None, None, None, None)
LOCK_TAIL = "; running under the full-suite lock"


def _usable(entry: object, where: str) -> tuple[list[str] | None, str | None]:  # (argv, None) or (None, warning) for a list entry
    if not isinstance(entry, list) or not entry or not all(isinstance(x, str) and x for x in entry):
        return None, f'{where} must be a non-empty list of strings, "self" or "lock"{LOCK_TAIL}'
    if not shutil.which(entry[0]):
        return None, f'admission command {entry[0]} not found ({where}){LOCK_TAIL}'
    argv = [str(x) for x in entry]  # all are non-empty str, checked above
    return argv, None


def admission_for(toolchain: str, home: Path | None = None) -> Admission:
    """How a full run of one toolchain is admitted, from `<home>/machine.json` "admission" (#655, #659).
    A list is the admission command for every toolchain. An object is keyed by toolchain with an optional
    "default" key; each value is a list (admission command), "self" (the machine admits the run itself) or
    "lock" (superlite's full-suite lock). Unset: Admission(None, None, None, None)."""
    import history
    f = Path(home or history.home()) / "machine.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return NONE
    if not isinstance(data, dict) or "admission" not in data:
        return NONE
    adm = data["admission"]
    if isinstance(adm, list):
        argv, warn = _usable(adm, 'machine.json "admission"')
        if warn:
            warn = warn.replace(', "self" or "lock"', "")  # the list form has no other values
            return Admission("lock", None, None, warn)
        assert argv is not None  # _usable gives argv whenever it gives no warning
        return Admission("command", argv, f'full run through the admission command {os.path.basename(argv[0])} (machine.json "admission"); no full-suite lock', None)
    if not isinstance(adm, dict):
        return Admission("lock", None, None, 'machine.json "admission" must be a non-empty list of strings or an object keyed by toolchain' + LOCK_TAIL)
    if toolchain and toolchain in adm:
        key, where = toolchain, f'machine.json "admission" for {toolchain}'
    elif "default" in adm:
        key, where = "default", f'machine.json "admission" "default" for {toolchain}'
    else:
        return Admission("lock", None, f'full run under the {toolchain} full-suite lock (machine.json "admission" has no "{toolchain}" or "default" entry)', None)
    entry = adm[key]
    if entry == "self":
        return Admission("self", None, f'full run admitted by the machine itself ({where}: "self"); no full-suite lock, no admission command', None)
    if entry == "lock":
        return Admission("lock", None, f'full run under the {toolchain} full-suite lock ({where}: "lock")', None)
    argv, warn = _usable(entry, where)
    if warn:
        return Admission("lock", None, None, warn)
    assert argv is not None  # _usable gives argv whenever it gives no warning
    return Admission("command", argv, f'full run through the admission command {os.path.basename(argv[0])} ({where}); no full-suite lock', None)


def admission_command(home: Path | None = None, toolchain: str = "python") -> tuple[list[str] | None, str | None]:
    """The command view of admission_for: (argv, None) for mode command, (None, warning) when the key is set
    but unusable, (None, None) otherwise."""
    a = admission_for(toolchain, home)
    if a.mode == "command":
        return a.argv, None
    return None, a.warning


def _text(f: str | Path) -> str:
    try:
        return Path(f).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _last_line(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return lines[-1].strip() if lines else ""


def run_admitted(prefix: list[str], cmd: str | list[str], limit: float | None = None, wait_limit: float | None = None,
                 env: dict[str, str] | None = None, cwd: str | None = None, note: Path | None = None) -> "_Done":
    """Run cmd (shell string or argv) behind the prefix. Raises NotAdmitted when the gate exits or cannot start
    before the start marker shows, AdmissionBusy after wait_limit seconds without it (the gate is killed),
    subprocess.TimeoutExpired when limit seconds pass after the marker. `waited` on the result = seconds
    before the marker."""
    import _pyrun
    name = os.path.basename(prefix[0])
    tmp = tempfile.mkdtemp(prefix="sl-gate-")
    marker = os.path.join(tmp, "started")
    out_f, err_f = os.path.join(tmp, "out"), os.path.join(tmp, "err")
    body = cmd if isinstance(cmd, str) else shlex.join(cmd)
    argv = [*prefix, "/bin/sh", "-c", ": > " + shlex.quote(marker) + "\n" + body]
    t0 = time.monotonic()  # elapsed and limits: a stepping wall clock must not move them
    since = time.time()  # the note's epoch stamp, read by other processes
    shown = False
    admitted = None
    proc = None
    try:
        try:
            with open(out_f, "wb") as fo, open(err_f, "wb") as fe:
                proc = subprocess.Popen(argv, stdout=fo, stderr=fe, env=env, cwd=cwd, start_new_session=True)
        except OSError as e:
            raise NotAdmitted(None, f"could not start: {e}") from e
        while True:
            rc = proc.poll()
            now = time.monotonic()
            if admitted is None and os.path.exists(marker):
                admitted = now
                if shown:
                    print(f"run_tests: admission command {name} started the full run after {admitted - t0:.0f} s", file=sys.stderr)
                    if note:
                        Path(note).unlink(missing_ok=True)
                    shown = False
            if rc is not None:
                if admitted is None:
                    text = _text(err_f) or _text(out_f)
                    last = _last_line(text)
                    raise NotAdmitted(rc, f"exited {rc} before the tests started" + (f": {last}" if last else ""), text)
                return _done(proc, argv, rc, out_f, err_f, admitted - t0)
            if admitted is None:
                if wait_limit and now - t0 >= wait_limit:
                    raise AdmissionBusy(wait_limit, name)
                if not shown and now - t0 >= SHOW_AFTER:
                    shown = True
                    print(f"run_tests: waiting for the admission command {name} to start the full run "
                          "(machine.json \"admission\"); the machine's gate decides when it runs", file=sys.stderr)
                    if note:
                        Path(note).write_text(json.dumps({"admission": name, "pid": os.getpid(), "since": since}), encoding="utf-8")
            elif limit and now - admitted >= limit:
                raise subprocess.TimeoutExpired(argv, limit, output=(_text(out_f) + _text(err_f)).encode())  # the output so far stays in the log
            time.sleep(POLL)
    finally:  # kill
        if proc is not None and proc.poll() is None:
            _pyrun.kill_tree(proc)
        if proc is not None:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        if note:
            Path(note).unlink(missing_ok=True)
        shutil.rmtree(tmp, ignore_errors=True)


class _Done(subprocess.CompletedProcess[str]):  # the result of an admitted run, with the seconds it waited for admission
    waited: float


def _done(proc: subprocess.Popen[bytes], argv: list[str], rc: int, out_f: str, err_f: str, waited: float) -> _Done:
    r = _Done(argv, rc, _text(out_f), _text(err_f))
    r.waited = waited
    return r
