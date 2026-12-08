#!/usr/bin/env python3
"""One opinion member through a T3 Codex thread: lookups for the call, then `thread start --wait` behind the record launcher."""

# Complexity notation:
# i = provider instances, e = registry entries, m = brief length, r = rows of a thread list, w = polls, o = client output
from __future__ import annotations  # O(1)

import json  # O(1)
import os  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import tempfile  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import IO, Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import opinion_cleanup  # noqa: E402 | O(1)
import opinion_git  # noqa: E402 | O(1)
import opinion_records  # noqa: E402 | O(1)
import t3_accounts  # noqa: E402 | O(1)
import t3_client  # noqa: E402 | O(1)
import t3_registry  # noqa: E402 | O(1)

POLL_S = 2.0  # O(1)
NO_THREAD = "No thread was created"  # O(1)
LAUNCH = (f"import sys; from pathlib import Path; sys.path.insert(0, {str(Path(__file__).resolve().parent)!r}); "  # O(1)
          "import opinion_records; sys.exit(opinion_records.launch(Path(sys.argv[1]), sys.argv[2], sys.argv[3:]))")  # O(1)


def codex_instance(settings: Path | None = None) -> str | None:  # the first enabled codex instance in T3's settings | O(i)
    try:  # O(1)
        data = json.loads((settings or t3_accounts.settings_path()).read_text(encoding="utf-8"))  # O(i)
        rows = data["providerInstances"].items()  # O(1)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # O(1)
        return None  # O(1)
    return next((str(k) for k, v in rows if isinstance(v, dict) and v.get("driver") == "codex" and v.get("enabled") is not False), None)  # O(i)


def calling_project() -> str | None:  # the T3 project of the thread that runs this | O(1)
    thread = os.environ.get("T3CODE_THREAD_ID")  # O(1)
    if not thread:  # O(1)
        return None  # O(1)
    try:  # O(1)
        view = t3_client.thread_show(thread, 0).get("thread") or {}  # O(1)
    except t3_client.T3Error:  # O(1)
        return None  # O(1)
    project = view.get("projectId")  # O(1)
    return str(project) if project else None  # O(1)


def fleet_owned(project: str) -> bool:  # a fleet put workers into this project | O(e)
    return any((x.get("meta") or {}).get("project") == project for x in t3_registry.entries())  # O(e)


def start_argv(project: str, title: str, instance: str, model: str, sha: str, schema: Path) -> list[str]:  # O(1)
    return [t3_client.binary(), "thread", "start", project, "-", "--title", title, "--provider", instance, "--model", model,  # O(1)
            "--option", "reasoningEffort=high", "--worktree", sha, "--output-schema", str(schema), "--wait", "--json"]  # O(1)


def _result(status: str, why: str = "", thread: str | None = None, output: object = None,  # O(1)
            worktree: str | None = None, lines: list[str] | None = None) -> dict[str, Any]:  # O(1)
    return {"status": status, "output": output, "why": why, "thread": thread, "worktree": worktree, "lines": lines or []}  # O(1)


def _move(sd: Path, nonce: str, **fields: Any) -> None:  # noqa: ANN401 - record values | O(1)
    """Change a record only while it is open: a concurrent cleanup may have closed it, and it must stay closed."""
    with opinion_records.locked(sd):  # O(1)
        now = opinion_records.load(sd, nonce)  # O(1)
        if now is not None and now.get("state") in opinion_records.OPEN:  # O(1)
            opinion_records._save(sd, {**now, **fields})  # update() takes the lock itself and cannot be used inside it | O(1)


def _look(sd: Path, rec: dict[str, Any]) -> tuple[str | None, bool]:  # (thread id, whether the list answered) | O(r)
    try:  # O(1)
        row = opinion_cleanup.find_thread(rec["project"], rec["nonce"])  # O(r)
    except t3_client.T3Error:  # O(1)
        return None, False  # O(1)
    if row is None:  # O(1)
        return None, True  # O(1)
    thread = str(row["threadId"])  # O(1)
    _move(sd, rec["nonce"], state="pending", thread=thread)  # O(1)
    return thread, True  # O(1)


def _stop(rec: dict[str, Any], thread: str | None) -> list[str]:  # O(1)
    return [opinion_cleanup.stop_line(thread) if thread else opinion_cleanup.pending_line(rec["member"], rec["nonce"])]  # O(1)


def _wait(sd: Path, rec: dict[str, Any], p: subprocess.Popen[bytes], timeout: float) -> tuple[int | None, str | None]:  # O(w * r)
    """(exit code or None on timeout, thread id if a poll found it)."""
    deadline = time.monotonic() + timeout  # O(1)
    thread = None  # O(1)
    while True:  # O(w) iterations
        left = deadline - time.monotonic()  # O(1)
        if left <= 0:  # O(1)
            return p.poll(), thread  # a slow look may outlast the deadline: a client that exited meanwhile did answer | O(1)
        try:  # O(1)
            return p.wait(min(POLL_S, left)), thread  # O(1)
        except subprocess.TimeoutExpired:  # O(1)
            if thread is None and time.monotonic() < deadline:  # the last look happens after the kill | O(1)
                thread = _look(sd, rec)[0]  # O(r)


def _text(f: IO[bytes]) -> str:  # O(o)
    f.seek(0)  # O(1)
    return f.read().decode("utf-8", "replace")  # O(o)


def _answered(sd: Path, rec: dict[str, Any], out: str, thread: str | None) -> dict[str, Any]:  # the client exited 0 | O(o + r)
    if not out.strip():  # the launcher found the record closed and never called T3 | O(o)
        return _result("skipped", "record closed before launch", thread)  # O(1)
    try:  # O(1)
        data = json.loads(out)  # O(o)
        thread = str(data["threadId"])  # O(1)
    except (ValueError, KeyError, TypeError):  # O(1)
        return _result("skipped", f"malformed output: {out.strip()[:200]}", thread or _look(sd, rec)[0])  # O(r)
    _move(sd, rec["nonce"], state="pending", thread=thread)  # O(1)
    try:  # O(1)
        worktree = (t3_client.thread_show(thread, 0).get("thread") or {}).get("worktreePath")  # O(1)
    except t3_client.T3Error:  # O(1)
        worktree = None  # O(1)
    return _result("ok", "", thread, data.get("output"), worktree)  # O(1)


def _errored(sd: Path, rec: dict[str, Any], err: str, thread: str | None) -> dict[str, Any]:  # the client failed: one thread list decides | O(o + r)
    line = next((x.strip() for x in err.splitlines() if x.strip()), "thread start failed")  # O(o)
    listed, answered = _look(sd, rec)  # O(r)
    thread = listed or thread  # O(1)
    if thread:  # O(1)
        return _result("skipped", f"run failed: {line}", thread)  # O(1)
    if not answered:  # unknown whether a thread exists: the record stays open for cleanup | O(1)
        return _result("skipped", line, lines=_stop(rec, None))  # O(1)
    _move(sd, rec["nonce"], state="failed")  # closed before the ref goes | O(1)
    lines = []  # O(1)
    try:  # O(1)
        opinion_git.delete_ref(Path(rec["root"]), rec.get("ref") or opinion_git.OPINION_REF + rec["nonce"])  # O(1)
    except (opinion_git.SnapshotError, ValueError) as e:  # O(1)
        lines = [f"opinion: {rec['member']} snapshot ref kept: {e}"]  # O(1)
    if NO_THREAD in err:  # O(o)
        return _result("fallback", NO_THREAD, lines=lines)  # O(1)
    return _result("skipped", line, lines=lines)  # O(1)


def ask(sd: Path, rec: dict[str, Any], brief: str, schema: Path, instance: str, model: str, timeout: float = 900.0) -> dict[str, Any]:  # O(m + o + w * r)
    """Run one member for a `starting` record: status ok, skipped or fallback, plus the lines the lead must see."""
    title = f"sl opinion {rec['stage']} {rec['member']} {rec['nonce']}"  # O(1)
    command = [sys.executable, "-c", LAUNCH, str(sd), rec["nonce"],  # O(1)
               *start_argv(rec["project"], title, instance, model, rec["sha"], schema)]  # O(1)
    # files, not pipes: nothing to drain while polling, and a child of the killed client cannot hold the call open
    with tempfile.TemporaryFile() as stdin, tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:  # O(1)
        stdin.write(brief.encode("utf-8"))  # O(m)
        stdin.seek(0)  # O(1)
        p = subprocess.Popen(command, stdin=stdin, stdout=stdout, stderr=stderr)  # O(1)
        try:  # O(1)
            code, thread = _wait(sd, rec, p, timeout)  # O(w * r)
        finally:  # O(1)
            if p.poll() is None:  # killing the client leaves the thread running | O(1)
                p.kill()  # O(1)
                p.wait()  # O(1)
        out, err = _text(stdout), _text(stderr)  # O(o)
    if code is None:  # O(1)
        thread = thread or _look(sd, rec)[0]  # O(r)
        return _result("skipped", f"timed out after {int(timeout)} s", thread, lines=_stop(rec, thread))  # O(1)
    if code == 0:  # O(1)
        return _answered(sd, rec, out, thread)  # O(o + r)
    if code == 2:  # O(1)
        thread = thread or _look(sd, rec)[0]  # O(r)
        return _result("skipped", "thread waits for an answer", thread, lines=_stop(rec, thread))  # O(1)
    return _errored(sd, rec, err, thread)  # O(o + r)
