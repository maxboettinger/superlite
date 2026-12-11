#!/usr/bin/env python3
"""The member-call lifecycle for callers outside `sl opinion` (#1647): claim a record, snapshot the checkout, start the `member-call` T3 workflow, poll, close.

A caller owns a `Space`: its state folder, its snapshot ref prefix and the name its run titles start with.

  sl member_call start --state-dir D --ref-prefix P --caller C --member M --model X --root R --brief-file F --schema-file S [--stage S] [--timeout N]
  sl member_call read|settle --state-dir D --ref-prefix P --caller C --nonce N
  sl member_call close --state-dir D --ref-prefix P --caller C [--nonce N] [--wait]

Library: Space, check_prefix, start, read, close, settle. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.fleet import opinion_cleanup  # noqa: E402
from superlite.opinion import git as opinion_git  # noqa: E402
from superlite.opinion import records as opinion_records  # noqa: E402
from superlite.fleet import opinion_t3  # noqa: E402
from superlite.core import state  # noqa: E402
from superlite.backends import t3 as t3_client  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Sequence


REFUSED = ("t3-child", "t3-unknown", "fleet-worker")  # only a lead calls members
NONCE = re.compile(r"[0-9a-f]{16}")  # the format t3_registry.new_nonce generates
PROTECTED_REFS = ("refs/heads/", "refs/tags/", "refs/remotes/")  # branches, tags and remotes are never a snapshot space


def check_prefix(prefix: str) -> str:  # a ref prefix below refs/, ending in a slash, without `..`, not a branch, tag or remote
    if not prefix.startswith("refs/") or not prefix.endswith("/") or ".." in prefix or prefix == "refs/" or prefix.startswith(PROTECTED_REFS):
        raise ValueError(f"ref prefix must start with refs/, end with /, hold no .. and lie outside refs/heads, refs/tags and refs/remotes: {prefix!r}")
    return prefix


@dataclass(frozen=True)
class Space:
    """Records live in <state_dir>/threads, the lock in <state_dir>/lock, snapshot refs below ref_prefix, run titles start with caller."""

    state_dir: Path
    ref_prefix: str
    caller: str
    exclude: Path | None = None  # the folder the snapshot and the review guard leave out; state_dir when None

    def __post_init__(self) -> None:
        check_prefix(self.ref_prefix)


class InputError(Exception):  # a brief or schema file that cannot be read
    pass


def _nonce(nonce: str) -> str:  # a nonce of the generated format, else ValueError
    if not NONCE.fullmatch(nonce):
        raise ValueError(f"not a member-call nonce: {nonce!r}")
    return nonce


def _result(status: str, why: str = "", nonce: str | None = None, lines: list[str] | None = None) -> dict[str, Any]:
    return {"status": status, "output": None, "why": why, "thread": None, "worktree": None, "lines": lines or [], "nonce": nonce}


def start(space: Space, member: str, model: str, brief: str, schema: Path, root: Path, *, stage: str = "", run: str = "",
          extra: dict[str, Any] | None = None, timeout: float = 900.0) -> dict[str, Any]:
    """Run one member: status ok, skipped or fallback (no codex instance, no checkout, snapshot failed), plus the lines the caller must show."""
    try:
        schema_text = schema.read_text(encoding="utf-8")  # read before the claim and the snapshot: an unreadable schema leaves no record and no ref
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"schema {schema}: {e}") from e
    instance = opinion_t3.codex_instance()
    if not instance:
        return _result("fallback", "no codex instance")
    project = opinion_t3.repo_folder(root)
    if not project:
        return _result("fallback", f"no git checkout for {root}")
    folder = space.state_dir
    sd = space.exclude if space.exclude is not None else folder  # the snapshot and the guard leave this folder out
    fields = {"root": str(root), "project": project, "prefix": space.ref_prefix, "exclude": str(sd), "run": run,
              "extra": dict(extra or {})}  # caller metadata stays under its own key; the lifecycle owns every top-level field
    rec = opinion_records.claim(sd, member, stage, fields, folder=folder)
    if rec is None:
        return _result("skipped", "previous thread not finished")
    nonce = rec["nonce"]
    try:
        opinion_records.update(sd, nonce, folder=folder, ref=space.ref_prefix + nonce)  # stored first: a cleanup finds the ref
        snap = opinion_git.snapshot(root, sd, nonce, folder=folder, prefix=space.ref_prefix, caller=space.caller)
        checkpoints = opinion_git.checkpoint_refs(root, run)
    except opinion_git.SnapshotError as e:
        try:  # a ref the snapshot wrote before a later step failed
            opinion_git.delete_ref(root, space.ref_prefix + nonce, space.ref_prefix)
        except (opinion_git.SnapshotError, ValueError):
            pass
        opinion_records.move(sd, nonce, "starting", folder=folder, state="failed")
        return _result("fallback", f"snapshot failed: {e}", nonce)
    rec = opinion_records.update(sd, nonce, folder=folder, ref=snap["ref"], sha=snap["sha"], tree=snap["tree"], head=snap["head"],
                                 checkpoints=checkpoints)
    res = opinion_t3.ask(sd, rec, brief, schema_text, instance, model, timeout, folder=folder, prefix=space.ref_prefix, caller=space.caller)
    return {**res, "nonce": nonce}


def _owns(space: Space, rec: dict[str, Any]) -> bool:  # the record's ref (else its prefix) lies below the space's prefix; a record with neither is the opinion space's
    return str(rec.get("ref") or rec.get("prefix") or opinion_git.OPINION_REF).startswith(space.ref_prefix)


def read(space: Space, nonce: str) -> dict[str, Any] | None:  # the space's record, or None for an unknown nonce or another space's
    rec = opinion_records.load(space.state_dir, _nonce(nonce), folder=space.state_dir)
    return rec if rec is not None and _owns(space, rec) else None


def settle(space: Space, nonce: str) -> list[str]:  # the settle line of a done record with a thread, else []
    rec = read(space, nonce)
    if rec is None or rec.get("state") != "done" or not rec.get("thread"):
        return []
    return [t3_client.settle_line(rec["thread"])]


def close(space: Space, nonce: str | None = None, *, wait: bool = False, limit_s: float = 120.0) -> tuple[int, list[str]]:
    """Clean up one record, or every open record of the space: (exit code, lines). The pass that closes a record adds its settle line."""
    mine = {x["nonce"] for x in opinion_records.open_records(space.state_dir, folder=space.state_dir) if _owns(space, x)}  # other spaces' records stay
    only = mine & {nonce} if nonce else mine
    sd = space.exclude if space.exclude is not None else space.state_dir  # the folder the guard leaves out, as start used
    return opinion_cleanup.cleanup(sd, wait=wait, only=only, limit_s=limit_s, folder=space.state_dir)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="sl member_call", description="The member-call lifecycle for outside callers.",
                                 epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--plan", help="accepted and ignored (#336)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("start", "read", "close", "settle"):
        p = sub.add_parser(name)
        p.add_argument("--state-dir", required=True)
        p.add_argument("--ref-prefix", required=True)
        p.add_argument("--caller", required=True)
        p.add_argument("--json", action="store_true", help="accepted: every answer is JSON")
        p.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
        if name == "start":
            for flag in ("--member", "--model", "--root", "--brief-file", "--schema-file"):
                p.add_argument(flag, required=True)
            p.add_argument("--stage", default="")
            p.add_argument("--timeout", type=float, default=900.0)
        elif name == "close":
            p.add_argument("--nonce")
            p.add_argument("--wait", action="store_true")
        else:
            p.add_argument("--nonce", required=name != "close")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    profile = state.harness_profile()
    if profile in REFUSED:
        print(f"member_call: refused in {profile}: only a lead calls members", file=sys.stderr)
        return 2
    try:
        space = Space(Path(a.state_dir), a.ref_prefix, a.caller)
    except ValueError as e:
        print(f"member_call: {e}", file=sys.stderr)
        return 2
    if a.cmd == "start":
        try:
            brief = Path(a.brief_file).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:  # an input error: no record, no ref
            print(f"member_call: cannot read input: {e}", file=sys.stderr)
            return 2
        try:  # only the schema read inside start is an input error; lifecycle I/O errors pass
            res = start(space, a.member, a.model, brief, Path(a.schema_file), Path(a.root).resolve(), stage=a.stage, timeout=a.timeout)
        except InputError as e:
            print(f"member_call: cannot read input: {e}", file=sys.stderr)
            return 2
        print(json.dumps(res))
        return 0
    if a.cmd in ("read", "settle"):
        try:
            rec = read(space, a.nonce) if a.cmd == "read" else settle(space, a.nonce)
        except ValueError as e:
            print(f"member_call: {e}", file=sys.stderr)
            return 2
        print(json.dumps(rec))
        return 0 if rec is not None else 1
    rc, lines = close(space, a.nonce, wait=a.wait)
    print(json.dumps({"rc": rc, "lines": lines}))
    return rc


if __name__ == "__main__":
    sys.exit(main())
