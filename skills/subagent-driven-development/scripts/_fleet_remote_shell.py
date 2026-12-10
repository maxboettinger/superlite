"""A shell script on a saved Herdr machine: run it in its own workspace, read its result, close it (W3-B, from fleet_remote_worker, which re-exports these names).

SUPERLITE_ROOT is the checkout whose commit a host loads as its plugin tree.
"""
from __future__ import annotations

import os
import re
import shlex
import sys
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fleet_remote as fr  # noqa: E402
import herdr_client as hc  # noqa: E402

if TYPE_CHECKING:
    from types import TracebackType

SUPERLITE_ROOT = str(Path(__file__).resolve().parents[3])  # the checkout whose commit the host loads


class _quiet:  # swallow a HerdrError of a cleanup call
    def __enter__(self) -> object:
        return self

    def __exit__(self, et: type[BaseException] | None, ev: BaseException | None, tb: TracebackType | None) -> bool:
        return et is not None and issubclass(et, hc.HerdrError)


def run_script(label: str, cwd: str, script: str, out: str, title: str) -> str:  # a Herdr workspace on the host runs `script` in cwd under sh; output and a final "exit N" line go to out; returns the workspace id
    q = shlex.quote
    d = os.path.dirname(out) or "."
    full = f'mkdir -p {q(d)}; ( cd {q(cwd)} && {script} ) > {q(out + ".tmp")} 2>&1; echo "exit $?" >> {q(out + ".tmp")}; mv {q(out + ".tmp")} {q(out)}'  # a subshell: an `exit` of the script still leaves the exit line
    with hc.on(label):
        ws, pane = hc.create_workspace(title, cwd, {})
        try:
            hc.run_in_pane(pane, f"sh -c {q(full)}")
        except hc.HerdrError:  # the caller never got the workspace id: close it here
            with _quiet():
                hc.close_workspace(ws)
            raise
    workspace: str = ws
    return workspace


def script_result(label: str, out: str) -> tuple[int, str] | None:  # (exit code, output) once the script ended, None while out is absent or partial; a RemoteError propagates
    parts, offset = [], 0
    while True:  # fr.read returns one chunk per offset: read until an empty chunk
        data = fr.read(label, out, offset)
        if not data:
            break
        parts.append(data)
        offset += len(data)
    text = b"".join(parts).decode("utf-8", errors="replace").rstrip("\n")
    lines = text.split("\n")
    m = re.fullmatch(r"exit (\d+)", lines[-1]) if text else None
    if not m:
        return None
    return int(m.group(1)), "\n".join(lines[:-1])


def close_script(label: str, ws: str) -> None:  # close the script's workspace; a HerdrError is swallowed
    with hc.on(label), _quiet():
        hc.close_workspace(ws)
