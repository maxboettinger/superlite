#!/usr/bin/env python3
"""Superlite's local event log: one JSON line per event in `$SUPERLITE_HOME/events.jsonl` (default `~/.superlite/`).

    telemetry.py agent-stop --transcript P --agent-type T [--agent-id ID] [--cwd D] [--sd D]
    telemetry.py export --since YYYY-MM-DD [--root DIR]... [--out FILE]

Library: `emit(kind, sd=None, cwd=None, session=None, **fields) -> bool` appends one line and never raises (a failed
write, an unknown kind, or the off switch gives False). Lines hold no prompt, response or file content. At most 4096
bytes per line. Off with `SUPERLITE_TELEMETRY=0` or the file `<home>/telemetry-off`. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package

MAX_BYTES = 20 * 1024 * 1024  # rotation threshold
KEEP = 5  # rotated files kept
MAX_LINE = 4096  # bytes of one line, newline included
MAX_TARGET = 200  # characters of a gate target
SID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}\Z")
KEY_RE = re.compile(r"^[A-Za-z0-9._-]{1,200}\Z")  # a pending key; never a path
T_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z\Z")
COMMON = ("v", "t", "kind", "session", "run", "repo_root", "harness", "version", "worker", "role", "config_dir")
KINDS = {
    "invoke": ("name", "via"),
    "mode": ("mode",),
    "orchestrator": ("mode", "by"),
    "fleet": ("on", "accounts"),
    "session_start": ("source", "duration_s"),
    "session_end": ("reason", "duration_s"),
    "run_start": ("plan", "tasks", "detail", "branch", "mode", "orchestrator", "fleet"),
    "dispatch": ("task", "role", "agent_type", "model", "effort", "tier", "account", "machine", "label",
                 "writer_role"),
    "agent_stop": ("task", "role", "model", "effort", "account", "machine", "duration_s", "tokens", "cost_usd",
                   "tool_calls", "status", "writer_role"),
    "tests": ("mode", "passed", "failed", "skipped", "seconds", "task"),
    "gate": ("hook", "decision", "rule", "tool", "target"),
    "review": ("review_kind", "verdict", "findings", "round"),
    "batch": ("batch", "state", "lead_model", "pr", "reason"),
    "feedback": ("fkind", "reason"),
    "run_end": ("outcome", "wall_s", "cost_usd", "tasks", "first_time_pass", "fix_rounds", "final_verdict", "agents",
                "tests_passed", "tests_failed", "ci_red", "questions", "projected_min", "critical_path_min", "reason", "mode", "orchestrator", "fleet"),
}
WRITER_ROLE_KINDS = ("dispatch", "agent_stop")


def _home() -> Path:
    return Path(os.environ.get("SUPERLITE_HOME") or Path.home() / ".superlite")


def events_path() -> Path | None:  # the log file, or None when telemetry is off
    if os.environ.get("SUPERLITE_TELEMETRY") == "0":
        return None
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("SUPERLITE_HOME"):  # a test never writes the real home
        return None
    home = _home()
    if (home / "telemetry-off").exists():
        return None
    return home / "events.jsonl"


def _sid(session: object) -> str | None:  # a session id usable in a path, else None
    return session if isinstance(session, str) and SID_RE.match(session) else None


def _stable_run(sd: str | Path) -> str | None:
    try:
        data = json.loads((Path(sd) / "stable.json").read_text(encoding="utf-8"))
        rid = data.get("run_id") if isinstance(data, dict) else None
        return rid if isinstance(rid, str) and rid else None
    except (OSError, ValueError):
        return None


def run_id(sd: str | Path | None) -> str | None:  # the run id of a `.superlite` folder's stable.json
    return _stable_run(sd) if sd else None


def new_run_id(now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return now.strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)


def session_mode(session: str | None = None) -> str | None:  # the mode a session chose, else None
    sid = _sid(session or os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("SUPERLITE_SESSION_ID"))
    if not sid:
        return None
    try:
        word = (_home() / "telemetry" / "sessions" / (sid + ".mode")).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return word or None


def _logical_cwd(cwd: str | Path | None) -> str:  # the cwd argument, else $PWD when it names the working folder, else os.getcwd(); never resolved
    if cwd:
        return os.path.abspath(str(cwd))
    real = os.getcwd()
    pwd = os.environ.get("PWD")
    try:
        if pwd and os.path.isabs(pwd) and os.path.samefile(pwd, real):
            return os.path.abspath(pwd)
    except OSError:
        pass
    return real


def _repo_root(cwd: str | Path | None) -> str | None:  # nearest folder above the logical cwd holding .git (file or folder), as the bash writer walks it
    try:
        start = Path(_logical_cwd(cwd))
    except OSError:
        return None
    for d in (start, *start.parents):
        if (d / ".git").exists():
            return str(d)
    return None


def _harness() -> str | None:
    from superlite.core.harness import harness  # lazy
    h = harness()
    return None if h == "unknown" else h


def _version() -> str | None:
    from superlite.core.harness import version
    v = version()
    return None if v == "unknown" else v


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _encode(line: dict[str, Any]) -> bytes | None:  # one line within MAX_LINE bytes, or None
    def dump() -> bytes:
        return json.dumps(line, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if isinstance(line.get("target"), str):
        line["target"] = line["target"][:MAX_TARGET]
    data = dump()
    while len(data) + 1 > MAX_LINE:  # rounds: each cuts a string or drops target
        over = len(data) + 1 - MAX_LINE
        strs = [k for k, v in line.items() if isinstance(v, str) and len(v) > 1]
        if strs:
            k = max(strs, key=lambda x: len(line[x]))
            keep = max(len(line[k]) - over - 1, 0)  # a character is at least one byte
            line[k] = line[k][:keep] + "…"
        elif line.get("target") is not None:
            line["target"] = None
        else:
            return None
        data = dump()
    return data + b"\n"


def _rotate(path: Path) -> None:
    if os.stat(path).st_size < MAX_BYTES:
        return
    import jsonfile  # lazy: only a rotation needs it
    d = path.parent / "telemetry"
    d.mkdir(parents=True, exist_ok=True)
    with jsonfile.locked(d / "rotate.lock", best_effort=True):
        if os.stat(path).st_size < MAX_BYTES:  # another writer rotated first
            return
        for i in range(KEEP - 1, 0, -1):
            src = path.with_name(f"{path.name}.{i}")
            if src.exists():
                os.replace(src, path.with_name(f"{path.name}.{i + 1}"))
        os.replace(path, path.with_name(path.name + ".1"))


OPTIONAL = {"agent_stop": ("agent_session",)}  # keys a line may carry beyond KINDS; left out when unknown


def _build(kind: str, sd: str | Path | None, cwd: str | Path | None, session: str | None, fields: Mapping[str, Any]) -> dict[str, Any]:  # the line dict
    fields = dict(fields)
    if kind in WRITER_ROLE_KINDS and fields.get("writer_role") is None:
        fields["writer_role"] = os.environ.get("SUPERLITE_FLEET_ROLE") or None
    sess = session or os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("SUPERLITE_SESSION_ID") or None
    state = sd or os.environ.get("SUPERLITE_STATE_DIR")  # without sd only $SUPERLITE_STATE_DIR
    common: dict[str, Any] = {"v": 1, "t": _now(), "kind": kind, "session": sess, "run": run_id(state), "repo_root": _repo_root(cwd),
              "harness": _harness(), "version": _version(), "worker": os.environ.get("SUPERLITE_FLEET_WORKER") or None,
              "role": os.environ.get("SUPERLITE_FLEET_ROLE") or None,
              "config_dir": os.environ.get("CLAUDE_CONFIG_DIR") or None}
    for k in ("t", "run", "repo_root", "session"):  # a caller may set these (backfill, deferred run end)
        if fields.get(k) is not None:
            common[k] = fields[k]
    line: dict[str, Any] = dict(common)
    for k in KINDS[kind]:
        line[k] = fields.get(k)
    for k in OPTIONAL.get(kind, ()):  # an optional key is left out when it has no value
        if fields.get(k):
            line[k] = fields[k]
    if fields.get("backfill"):
        line["backfill"] = True
    return line


def emit(kind: str, sd: str | Path | None = None, cwd: str | Path | None = None, session: str | None = None, **fields: object) -> bool:  # append one line; never raises
    try:
        if kind not in KINDS:
            return False
        path = events_path()
        if path is None:
            return False
        data = _encode(_build(kind, sd, cwd, session, fields))
        if data is None:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            _rotate(path)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, data)  # one write per line
        finally:
            os.close(fd)
        return True
    except BaseException:  # SystemExit too: a telemetry write never changes the caller's exit
        return False


def _read(path: str | Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for raw in text.splitlines():
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def read_events(path: str | Path | None = None) -> list[dict[str, Any]]:  # parsed lines of the log, bad lines skipped
    return _read(path or _home() / "events.jsonl")


def validate(line: object) -> list[str]:  # problems of one line, [] when it is well formed
    if not isinstance(line, dict):
        return ["not an object"]
    kind = line.get("kind")
    if kind not in KINDS:
        return [f"unknown kind {kind!r}"]
    errs: list[str] = []
    for k in COMMON:
        if k not in line:
            errs.append(f"{kind}: missing {k}")
    for k in KINDS[kind]:
        if k not in line:
            errs.append(f"{kind}: missing {k}")
    for k in line:
        if k not in COMMON and k not in KINDS[kind] and k != "backfill" and k not in OPTIONAL.get(kind, ()):
            errs.append(f"{kind}: unexpected {k}")
    if line.get("v") != 1:
        errs.append(f"{kind}: v must be 1")
    if "t" in line and not (isinstance(line["t"], str) and T_RE.match(line["t"])):
        errs.append(f"{kind}: bad t")
    if len(json.dumps(line, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1 > MAX_LINE:
        errs.append(f"{kind}: line over {MAX_LINE} bytes")
    return errs


def count(kind: str, run: str | None, **eq: object) -> int:  # lines of a kind (and run, and equal fields) in events.jsonl and .1
    base = _home() / "events.jsonl"
    n = 0
    for p in (base, base.with_name(base.name + ".1")):
        for e in _read(p):
            if e.get("kind") == kind and e.get("run") == run and all(e.get(k) == v for k, v in eq.items()):
                n += 1
    return n


def batch_key(root: str | Path, batch: object) -> str:  # `<main repository folder name>-<batch>`
    from superlite.core.harness import project
    return f"{project(root)}-{batch}"


def _pending(key: str, ext: str) -> Path | None:
    return _home() / "telemetry" / "pending" / (key + ext) if KEY_RE.match(key or "") else None


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _load(path: Path) -> dict[str, Any] | None:  # a JSON object or None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def defer_run_end(key: str, fields: Mapping[str, Any]) -> bool:  # store a lead run's end until its batch finishes
    try:
        if events_path() is None:
            return False
        pj, po = _pending(key, ".json"), _pending(key, ".outcome")
        if pj is None or po is None:
            return False
        fields = dict(fields)
        if fields.get("run") is None:  # the run id of the moment, since the writer of the line may be another process
            fields["run"] = run_id(os.environ.get("SUPERLITE_STATE_DIR")) if os.environ.get("SUPERLITE_STATE_DIR") else None
        for k, v in (("session", os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("SUPERLITE_SESSION_ID")),
                     ("repo_root", _repo_root(None))):
            if fields.get(k) is None and v:
                fields[k] = v
        verdict = _load(po)
        if verdict:  # the batch finished first
            _unlink(po)
            fields["outcome"] = verdict.get("outcome") or fields.get("outcome")
            if verdict.get("reason"):
                fields["reason"] = verdict["reason"]
            return emit("run_end", **fields)
        _write_text(pj, json.dumps(fields))
        return True
    except BaseException:
        return False


def finish_deferred(key: str, outcome: object, reason: object = None) -> bool:  # the batch finished: write the stored run end, or remember the outcome
    try:
        if events_path() is None:
            return False
        pj, po = _pending(key, ".json"), _pending(key, ".outcome")
        if pj is None or po is None:
            return False
        fields = _load(pj)
        if fields is not None:
            _unlink(pj)  # claimed before the write, so a second finish finds nothing
            fields["outcome"] = outcome
            if reason is not None:
                fields["reason"] = reason
            return emit("run_end", **fields)
        if po.exists():  # an earlier finish is already waiting
            return False
        _write_text(po, json.dumps({"outcome": outcome, "reason": reason}))
        return True
    except BaseException:
        return False


def _date(text: str) -> str:  # argparse type: YYYY-MM-DD
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise argparse.ArgumentTypeError(f"bad date {text!r}, want YYYY-MM-DD")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="telemetry",
                                 epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("agent-stop")
    st.add_argument("--transcript", required=True)
    st.add_argument("--agent-type", required=True)
    st.add_argument("--agent-id")
    st.add_argument("--cwd")
    st.add_argument("--sd")
    ex = sub.add_parser("export")
    ex.add_argument("--since", required=True, type=_date)
    ex.add_argument("--root", action="append", default=[])
    ex.add_argument("--out")
    ap.add_argument("--plan", help="accepted and ignored (#336)")
    for sp in dict.fromkeys(sub.choices.values()):
        if "--plan" not in sp._option_string_actions:
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "agent-stop":  # a hook's call: even a bad argument exits 0, silently
        try:
            import io
            from contextlib import redirect_stderr
            with redirect_stderr(io.StringIO()):
                a = ap.parse_args(argv)
            import telemetry_agents  # T5
            return int(telemetry_agents.main(a) or 0)
        except BaseException:
            return 0
    a = ap.parse_args(argv)  # a bad date exits 2
    import telemetry_export  # T10
    return int(telemetry_export.main(a) or 0)


if __name__ == "__main__":
    sys.exit(main())
