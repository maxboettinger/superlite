#!/usr/bin/env python3
"""The member-call lifecycle for callers outside `sl opinion` (#1647): claim a record, snapshot the checkout, start the `member-call` T3 workflow, poll, close.

A caller owns a `Space`: its state folder, its snapshot ref prefix and the name its run titles start with.

  sl member_call start --state-dir D --ref-prefix P --caller C --member M --model X --root R --brief-file F --schema-file S [--stage S] [--timeout N]
  sl member_call read|settle --state-dir D --ref-prefix P --caller C --nonce N
  sl member_call close --state-dir D --ref-prefix P --caller C [--nonce N] [--wait]

Library: Space, check_prefix, start, read, close, settle. Stdlib only.
"""

# Complexity notation:
# m = brief length, f = files in the checkout, o = open records, r = rows of a thread list
from __future__ import annotations  # O(1)

import argparse  # O(1)
import json  # O(1)
import re  # O(1)
import sys  # O(1)
from dataclasses import dataclass  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import opinion_cleanup  # noqa: E402 | O(1)
import opinion_git  # noqa: E402 | O(1)
import opinion_records  # noqa: E402 | O(1)
import opinion_t3  # noqa: E402 | O(1)
import state  # noqa: E402 | O(1)
import t3_client  # noqa: E402 | O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Sequence  # O(1)


REFUSED = ("t3-child", "t3-unknown", "fleet-worker")  # only a lead calls members | O(1)
NONCE = re.compile(r"[0-9a-f]{16}")  # the format t3_registry.new_nonce generates | O(1)
PROTECTED_REFS = ("refs/heads/", "refs/tags/", "refs/remotes/")  # branches, tags and remotes are never a snapshot space | O(1)


def check_prefix(prefix: str) -> str:  # a ref prefix below refs/, ending in a slash, without `..`, not a branch, tag or remote | O(n)
    if not prefix.startswith("refs/") or not prefix.endswith("/") or ".." in prefix or prefix == "refs/" or prefix.startswith(PROTECTED_REFS):  # O(n)
        raise ValueError(f"ref prefix must start with refs/, end with /, hold no .. and lie outside refs/heads, refs/tags and refs/remotes: {prefix!r}")  # O(1)
    return prefix  # O(1)


@dataclass(frozen=True)  # O(1)
class Space:  # O(1)
    """Records live in <state_dir>/threads, the lock in <state_dir>/lock, snapshot refs below ref_prefix, run titles start with caller."""

    state_dir: Path  # O(1)
    ref_prefix: str  # O(1)
    caller: str  # O(1)
    exclude: Path | None = None  # the folder the snapshot and the review guard leave out; state_dir when None | O(1)

    def __post_init__(self) -> None:  # O(n)
        check_prefix(self.ref_prefix)  # O(n)


class InputError(Exception):  # a brief or schema file that cannot be read | O(1)
    pass  # O(1)


def _nonce(nonce: str) -> str:  # a nonce of the generated format, else ValueError | O(1)
    if not NONCE.fullmatch(nonce):  # O(1)
        raise ValueError(f"not a member-call nonce: {nonce!r}")  # O(1)
    return nonce  # O(1)


def _result(status: str, why: str = "", nonce: str | None = None, lines: list[str] | None = None) -> dict[str, Any]:  # O(1)
    return {"status": status, "output": None, "why": why, "thread": None, "worktree": None, "lines": lines or [], "nonce": nonce}  # O(1)


def start(space: Space, member: str, model: str, brief: str, schema: Path, root: Path, *, stage: str = "", run: str = "",  # O(m + f + r)
          extra: dict[str, Any] | None = None, timeout: float = 900.0) -> dict[str, Any]:  # O(m + f + r)
    """Run one member: status ok, skipped or fallback (no codex instance, no checkout, snapshot failed), plus the lines the caller must show."""
    try:  # O(1)
        schema_text = schema.read_text(encoding="utf-8")  # read before the claim and the snapshot: an unreadable schema leaves no record and no ref | O(m)
    except (OSError, UnicodeDecodeError) as e:  # O(1)
        raise InputError(f"schema {schema}: {e}") from e  # O(1)
    instance = opinion_t3.codex_instance()  # O(i)
    if not instance:  # O(1)
        return _result("fallback", "no codex instance")  # O(1)
    project = opinion_t3.repo_folder(root)  # O(git)
    if not project:  # O(1)
        return _result("fallback", f"no git checkout for {root}")  # O(1)
    folder = space.state_dir  # O(1)
    sd = space.exclude if space.exclude is not None else folder  # the snapshot and the guard leave this folder out | O(1)
    fields = {"root": str(root), "project": project, "prefix": space.ref_prefix, "exclude": str(sd), "run": run,  # O(1)
              "extra": dict(extra or {})}  # caller metadata stays under its own key; the lifecycle owns every top-level field | O(1)
    rec = opinion_records.claim(sd, member, stage, fields, folder=folder)  # O(o)
    if rec is None:  # O(1)
        return _result("skipped", "previous thread not finished")  # O(1)
    nonce = rec["nonce"]  # O(1)
    try:  # O(1)
        opinion_records.update(sd, nonce, folder=folder, ref=space.ref_prefix + nonce)  # stored first: a cleanup finds the ref | O(1)
        snap = opinion_git.snapshot(root, sd, nonce, folder=folder, prefix=space.ref_prefix, caller=space.caller)  # O(f)
        checkpoints = opinion_git.checkpoint_refs(root, run)  # O(r)
    except opinion_git.SnapshotError as e:  # O(1)
        try:  # a ref the snapshot wrote before a later step failed | O(1)
            opinion_git.delete_ref(root, space.ref_prefix + nonce, space.ref_prefix)  # O(1)
        except (opinion_git.SnapshotError, ValueError):  # O(1)
            pass  # O(1)
        opinion_records.move(sd, nonce, "starting", folder=folder, state="failed")  # O(1)
        return _result("fallback", f"snapshot failed: {e}", nonce)  # O(1)
    rec = opinion_records.update(sd, nonce, folder=folder, ref=snap["ref"], sha=snap["sha"], tree=snap["tree"], head=snap["head"],  # O(1)
                                 checkpoints=checkpoints)  # O(1)
    res = opinion_t3.ask(sd, rec, brief, schema_text, instance, model, timeout, folder=folder, prefix=space.ref_prefix, caller=space.caller)  # O(m + r)
    return {**res, "nonce": nonce}  # O(1)


def _owns(space: Space, rec: dict[str, Any]) -> bool:  # the record's ref (else its prefix) lies below the space's prefix; a record with neither is the opinion space's | O(n)
    return str(rec.get("ref") or rec.get("prefix") or opinion_git.OPINION_REF).startswith(space.ref_prefix)  # O(n)


def read(space: Space, nonce: str) -> dict[str, Any] | None:  # the space's record, or None for an unknown nonce or another space's | O(s)
    rec = opinion_records.load(space.state_dir, _nonce(nonce), folder=space.state_dir)  # O(s)
    return rec if rec is not None and _owns(space, rec) else None  # O(1)


def settle(space: Space, nonce: str) -> list[str]:  # the settle line of a done record with a thread, else [] | O(s)
    rec = read(space, nonce)  # O(s)
    if rec is None or rec.get("state") != "done" or not rec.get("thread"):  # O(1)
        return []  # O(1)
    return [t3_client.settle_line(rec["thread"])]  # O(1)


def close(space: Space, nonce: str | None = None, *, wait: bool = False, limit_s: float = 120.0) -> tuple[int, list[str]]:  # O(w * o * (r + f))
    """Clean up one record, or every open record of the space: (exit code, lines). The pass that closes a record adds its settle line."""
    mine = {x["nonce"] for x in opinion_records.open_records(space.state_dir, folder=space.state_dir) if _owns(space, x)}  # other spaces' records stay | O(o)
    only = mine & {nonce} if nonce else mine  # O(o)
    sd = space.exclude if space.exclude is not None else space.state_dir  # the folder the guard leaves out, as start used | O(1)
    return opinion_cleanup.cleanup(sd, wait=wait, only=only, limit_s=limit_s, folder=space.state_dir)  # O(w * o * (r + f))


def build_parser() -> argparse.ArgumentParser:  # O(1)
    ap = argparse.ArgumentParser(prog="sl member_call", description="The member-call lifecycle for outside callers.",  # O(1)
                                 epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")  # O(1)
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    for name in ("start", "read", "close", "settle"):  # O(1) iterations
        p = sub.add_parser(name)  # O(1)
        p.add_argument("--state-dir", required=True)  # O(1)
        p.add_argument("--ref-prefix", required=True)  # O(1)
        p.add_argument("--caller", required=True)  # O(1)
        p.add_argument("--json", action="store_true", help="accepted: every answer is JSON")  # O(1)
        p.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")  # O(1)
        if name == "start":  # O(1)
            for flag in ("--member", "--model", "--root", "--brief-file", "--schema-file"):  # O(1) iterations
                p.add_argument(flag, required=True)  # O(1)
            p.add_argument("--stage", default="")  # O(1)
            p.add_argument("--timeout", type=float, default=900.0)  # O(1)
        elif name == "close":  # O(1)
            p.add_argument("--nonce")  # O(1)
            p.add_argument("--wait", action="store_true")  # O(1)
        else:  # O(1)
            p.add_argument("--nonce", required=name != "close")  # O(1)
    return ap  # O(1)


def main(argv: Sequence[str] | None = None) -> int:  # O(dispatched command)
    a = build_parser().parse_args(argv)  # O(len argv)
    profile = state.harness_profile()  # O(1)
    if profile in REFUSED:  # O(1)
        print(f"member_call: refused in {profile}: only a lead calls members", file=sys.stderr)  # O(1)
        return 2  # O(1)
    try:  # O(1)
        space = Space(Path(a.state_dir), a.ref_prefix, a.caller)  # O(1)
    except ValueError as e:  # O(1)
        print(f"member_call: {e}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    if a.cmd == "start":  # O(1)
        try:  # O(1)
            brief = Path(a.brief_file).read_text(encoding="utf-8")  # O(m)
        except (OSError, UnicodeDecodeError) as e:  # an input error: no record, no ref | O(1)
            print(f"member_call: cannot read input: {e}", file=sys.stderr)  # O(1)
            return 2  # O(1)
        try:  # only the schema read inside start is an input error; lifecycle I/O errors pass | O(1)
            res = start(space, a.member, a.model, brief, Path(a.schema_file), Path(a.root).resolve(), stage=a.stage, timeout=a.timeout)  # O(m + f + r)
        except InputError as e:  # O(1)
            print(f"member_call: cannot read input: {e}", file=sys.stderr)  # O(1)
            return 2  # O(1)
        print(json.dumps(res))  # O(1)
        return 0  # O(1)
    if a.cmd in ("read", "settle"):  # O(1)
        try:  # O(1)
            rec = read(space, a.nonce) if a.cmd == "read" else settle(space, a.nonce)  # O(s)
        except ValueError as e:  # O(1)
            print(f"member_call: {e}", file=sys.stderr)  # O(1)
            return 2  # O(1)
        print(json.dumps(rec))  # O(s)
        return 0 if rec is not None else 1  # O(1)
    rc, lines = close(space, a.nonce, wait=a.wait)  # O(w * o * (r + f))
    print(json.dumps({"rc": rc, "lines": lines}))  # O(o)
    return rc  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
