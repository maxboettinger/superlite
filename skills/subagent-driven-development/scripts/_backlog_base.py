#!/usr/bin/env python3
"""The lowest backlog file (W3-C): the helpers `backlog`, `_backlog_shipped` and the backlog siblings share.

Key patterns, the gh and acli calls, the open-batch and owed-item readers, the test-command seed and main's session note.
It imports no other backlog file at module level except the state-free leaves, so every backlog file may import it. A test
patches a function here, not on a file that re-exports it."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
import backlog_state as bs  # noqa: E402
from superlite.core.stores import backlog as backlog_store
from superlite.metrics import main_cost as cost_rows

if TYPE_CHECKING:
    from collections.abc import Mapping
    from types import ModuleType



KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-[1-9][0-9]*$")
GH_RE = re.compile(r"^#?[1-9][0-9]*$")
ACLI_TIMEOUT = 300
BLOCKS = ("paragraph", "heading", "codeBlock", "blockquote", "listItem", "tableRow", "panel", "rule")
MAX_DEPTH = 100


def _root() -> Path:
    return bs.main_root(Path.cwd())


TEST_CMD = Path(".superlite") / "test-cmd.json"


def seed_test_cmd(root: Path, wt: Path) -> bool:
    """Copy the main checkout's .superlite/test-cmd.json into a new lead worktree (#334).

    Only when the main checkout has the file and the worktree has none (a lead's own file is kept).
    On True, backlog_run.cmd_start calls testcmd.record_seed(wt), which writes the copied bytes to the
    worktree's .superlite/test-cmd.seeded, so an unedited copy follows the main checkout's file (#638).
    A failed copy prints one stderr line and returns False; `backlog start` goes on."""
    src, dst = Path(root) / TEST_CMD, Path(wt) / TEST_CMD
    if not src.is_file() or os.path.lexists(dst):
        return False
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    except OSError as e:
        print(f"test-cmd.json not seeded into {wt}: {e}", file=sys.stderr)
        return False
    return True


BODY_LIMIT = 4000  # characters of one issue body kept in the triage brief


def _body(s: object) -> str:
    s = str(s or "")
    return s if len(s) <= BODY_LIMIT else s[:BODY_LIMIT] + "\n[truncated]"


def _gh(args: list[str]) -> object:
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise RuntimeError(f"gh {' '.join(args[:2])} failed: {(r.stderr or '').strip()[:200]}")
        if "--paginate" in args:  # --jq output is one JSON object per line
            return [json.loads(x) for x in r.stdout.splitlines() if x.strip()]
        return json.loads(r.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"gh {' '.join(args[:2])} failed: {e}") from None


def _acli(args: list[str]) -> object:
    name = " ".join(args[:3])
    try:
        r = subprocess.run(["acli", *args], capture_output=True, text=True, timeout=ACLI_TIMEOUT)
    except FileNotFoundError:
        raise RuntimeError("acli not found: install the Atlassian CLI and run `acli jira auth login`") from None
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:  # ValueError: output not decodable
        raise RuntimeError(f"acli {name} failed: {e}") from None
    if r.returncode:
        msg = " ".join(re.sub(r"^[✗\s]+", "", (r.stderr or r.stdout or "").strip()).split())[:200]
        raise RuntimeError(f"acli {name} failed: {msg}")
    try:
        return json.loads(r.stdout)
    except (ValueError, RecursionError):
        raise RuntimeError(f"acli {name} gave no JSON") from None


def adf_text(node: object) -> str:
    """Plain text of an Atlassian Document Format value; iterative, nodes deeper than MAX_DEPTH are dropped."""
    out: list[Any] = []
    stack: list[Any] = [(node, 0)]
    while stack:
        n, depth = stack.pop()
        if isinstance(n, str):
            out.append(n)
            continue
        if not isinstance(n, dict) or depth > MAX_DEPTH:
            continue
        t, at = n.get("type"), n.get("attrs")
        at = at if isinstance(at, dict) else {}
        if t == "text":
            out.append(n.get("text") if isinstance(n.get("text"), str) else "")
        elif t == "hardBreak":
            out.append("\n")
        elif t == "mention":
            out.append(str(at.get("text") or ""))
        elif t == "emoji":
            out.append(str(at.get("text") or at.get("shortName") or ""))
        elif t in ("inlineCard", "blockCard"):
            out.append(str(at.get("url") or ""))
        else:
            kids = n.get("content") if isinstance(n.get("content"), list) else []
            if t in BLOCKS:
                stack.append(("\n", depth))
            stack.extend((k, depth + 1) for k in reversed(kids))
            if t == "listItem":
                stack.append(("- ", depth))
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()


def _num(bid: str) -> int:
    return int(re.sub(r"\D", "", bid) or 0)


def open_batches(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The batches not shipped yet as {id, state, files}, in id order."""
    rows = [{"id": b["id"], "state": b["state"], "files": list(b.get("files", [])), **({"append_only": list(b["append_only"])} if b.get("append_only") else {})} for b in data.get("batches", []) if b["state"] != "shipped"]
    return sorted(rows, key=lambda b: _num(b["id"]))


def set_standing(root: Path) -> dict[str, Any]:
    """Hand the stored standing note and the open batches' files to the lead brief; returns them."""
    import backlog_brief
    data = bs.load(bs.path(root))
    nt = data.get("note")
    backlog_brief.STANDING = {"note": nt["text"] if isinstance(nt, dict) and isinstance(nt.get("text"), str) else "", "owned": open_batches(data)}
    return backlog_brief.STANDING


OWED_KINDS = (("u", "unverified", "unverified"), ("d", "undone", "left undone"), ("f", "followups", "follow-up"))  # id letter, batch key, label


def owed_items(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The round's unverified items, left-undone steps and follow-ups, in batch order, each with its filed key or None (#1389)."""
    return [{"id": f"{b['id']}.{letter}{n}", "batch": b["id"], "kind": kind, "text": text,
             "filed": (b.get("filed") or {}).get(f"{letter}{n}"),
             "done": text in (b.get({"d": "undone_done", "u": "unverified_done"}.get(letter, "")) or []),
             **({"dropped": b["dropped"][f"{letter}{n}"]} if f"{letter}{n}" in (b.get("dropped") or {}) else {})}  # #1411
            for b in data.get("batches", []) if bs.in_round(data, b)
            for letter, key, kind in OWED_KINDS for n, text in enumerate(b.get(key) or [], 1)]


def _owed_id(known: Mapping[str, Any], mark: str) -> tuple[str, str]:
    """("B1.d1", "d1") for a typed id in any case, or raise ValueError naming it when no owed item has it."""
    bid, _, rest = mark.partition(".")
    iid = f"{bid.upper()}.{rest.lower()}"
    if iid not in known:
        raise ValueError(f"unknown item {mark}; sl backlog owed lists the ids")
    return iid, rest.lower()


def _mark_filed(bs: ModuleType, data: dict[str, Any], marks: list[str]) -> str:
    """Store each ID=KEY mark on its batch's filed dict, or raise ValueError (#1389)."""
    known = {i["id"]: i for i in owed_items(data)}
    done = []
    for mark in marks:
        item, sep, key = mark.partition("=")
        if not sep:
            raise ValueError("--filed takes ID=KEY, such as B1.f1=#1450")
        iid, local = _owed_id(known, item)
        if GH_RE.fullmatch(key):
            key = "#" + key.lstrip("#")
        elif KEY_RE.fullmatch(key.upper()):
            key = key.upper()
        else:
            raise ValueError(f"not an issue key: {key}")
        bs.batch(data, known[iid]["batch"]).setdefault("filed", {})[local] = key
        done.append(f"filed: {iid} -> {key}")
    return "\n".join(done)


def note_session(root: str | Path, env: Mapping[str, str] | None = None) -> str | None:  # add main's session id to backlog.json main_sessions once
    try:
        sid = cost_rows._session_id(cost_rows._env(env))
        if not sid:
            return None

        def add(d: dict[str, Any]) -> None:
            lst = d.setdefault("main_sessions", [])
            if not any(isinstance(s, dict) and s.get("id") == sid for s in lst):
                lst.append({"id": sid, "t": time.time()})

        backlog_store.update(backlog_store.path(Path(root)), add)
        return sid
    except Exception:
        return None
