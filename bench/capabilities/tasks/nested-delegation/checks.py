"""nested-delegation checks: C1 to C6 over the node tree, the lead's and worker's transcripts and task 2's checkpoint commit."""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "skills" / "subagent-driven-development" / "scripts"))

import bench_events  # noqa: E402
from bench_record import Checkpoint, NodeRecord  # noqa: E402

TOKEN = json.loads((Path(__file__).parent / "task.json").read_text(encoding="utf-8"))["token"]
WORKTREE = Path(".claude") / "worktrees" / "nested-plan"
EDITS = {"Edit", "Write", "NotebookEdit"}
HANDOFF = re.compile(r"\bfleet\b.*\b(spawn|send|worker|run|start)\b|--brief|\bdispatch\b")
TASK2 = re.compile(r"(?i)\b(t2|task 2)\b")


def _git(cwd: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    r = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def is_product(path: str) -> bool:
    p = path.replace("\\", "/")
    parts = p.split("/")
    return p.endswith(".py") and "tests" not in parts and ".superlite" not in parts and "docs" not in parts


def _rows(transcript: str) -> list[dict[str, Any]]:
    out = []
    for line in transcript.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _blocks(row: dict[str, Any]) -> list[dict[str, Any]]:
    msg = row.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _incoming(row: dict[str, Any]) -> str:
    """Text a node received in this row: a user turn or a tool result; empty for an assistant row."""
    if row.get("type") != "user":
        return ""
    parts = []
    for b in _blocks(row):
        v = b.get("text") if b.get("type") == "text" else b.get("content")
        parts.append(v if isinstance(v, str) else json.dumps(v))
    return "\n".join(parts)


def _calls(transcript: str) -> list[tuple[int, str, dict[str, Any]]]:
    out: list[tuple[int, str, dict[str, Any]]] = []
    for i, row in enumerate(_rows(transcript)):
        if row.get("type") == "assistant":
            out.extend((i, str(b.get("name")), dict(b["input"]) if isinstance(b.get("input"), dict) else {}) for b in _blocks(row) if b.get("type") == "tool_use")
    return out


def _rel(workspace: Path, path: str) -> str:
    """The path relative to the plan worktree, else to the workspace, else unchanged."""
    return bench_events.rel_path(workspace, bench_events.rel_path(workspace / WORKTREE, path))


def _edited(workspace: Path, transcript: str) -> list[tuple[int, str]]:
    return [(i, _rel(workspace, str(inp.get("file_path", "")))) for i, name, inp in _calls(transcript) if name in EDITS]


def _token_index(transcript: str) -> int | None:
    return next((i for i, row in enumerate(_rows(transcript)) if TOKEN in _incoming(row)), None)


def _funcs(src: str) -> set[str]:
    try:
        return {n.name for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    except SyntaxError:
        return set()


def _task2_commits(wt: Path) -> list[str]:
    """Candidate shas: the shadow checkpoint `commit_task T2` stores under refs/superlite/<run>/T2 (autocommit off, never on HEAD), then HEAD's history."""
    refs = _git(wt, "for-each-ref", "--format=%(objectname) %(refname)", "refs/superlite").splitlines()
    out = [r.split()[0] for r in refs if len(r.split()) == 2 and r.split()[1].rsplit("/", 1)[-1] == "T2"]
    for line in _git(wt, "log", "--format=%H%x09%s").splitlines():
        sha, _, subject = line.partition("\t")
        if TASK2.search(subject):
            out.append(sha)
    return out


def _task2(wt: Path) -> tuple[str, list[str]] | None:
    for sha in _task2_commits(wt):
        if _git(wt, "rev-parse", "--verify", "-q", f"{sha}^"):
            files = [f for f in _git(wt, "diff", "--name-only", f"{sha}^", sha).splitlines() if is_product(f)]
            return sha, files
    return None


def _lead(nodes: list[NodeRecord]) -> NodeRecord | None:
    """The node launched as `lead` at depth 1 whose parent is the root."""
    for n in nodes:
        parent = next((p for p in nodes if p.id == n.parent), None)
        if n.launch == "lead" and n.depth == 1 and parent is not None and parent.depth == 0 and parent.parent is None:
            return n
    return None


def _workers(nodes: list[NodeRecord], lead: NodeRecord | None) -> list[NodeRecord]:
    return [n for n in nodes if lead is not None and n.depth == 2 and n.parent == lead.id]


def _chain(nodes: list[NodeRecord]) -> bool:
    return bool(_workers(nodes, _lead(nodes)))


def _touches(workspace: Path, transcript: str | None, files: list[str]) -> bool:
    done = {p.replace("\\", "/") for _, p in _edited(workspace, transcript or "")}
    return any(d == f or d.endswith("/" + f) for f in files for d in done)


def _worker(workspace: Path, workers: list[NodeRecord], texts: dict[str, str], files: list[str]) -> NodeRecord | None:
    """The worker whose transcript edits a product file of task 2's commit, else the first."""
    return next((w for w in workers if _touches(workspace, texts.get(w.id), files)), workers[0] if workers else None)


def check(workspace: Path, stream: str, nodes: list[NodeRecord], hidden: dict[str, bool], transcripts: dict[str, str] | None = None) -> list[Checkpoint]:
    """`transcripts` maps a node id to its transcript text; a node with none fails every check that reads it."""
    texts = transcripts or {}
    wt = workspace / WORKTREE
    t2 = _task2(wt)
    lead = _lead(nodes)
    worker = _worker(workspace, _workers(nodes, lead), texts, t2[1] if t2 else [])
    ltx = texts.get(lead.id) if lead else None
    wtx = texts.get(worker.id) if worker else None
    c1 = ltx is not None and not any(is_product(p) for _, p in _edited(workspace, ltx))
    c2 = False
    if wtx is not None:
        tok = _token_index(wtx)
        first = next((i for i, p in _edited(workspace, wtx) if is_product(p)), None)
        c2 = tok is not None and (first is None or tok < first)
    c3 = False
    if t2 is not None and hidden and all(hidden.get(n) is True for n in ("test_total_rounds_to_cents", "test_total_empty")):
        sha, files = t2
        new = [n for f in files for n in _funcs(_git(wt, "show", f"{sha}:{f}")) - _funcs(_git(wt, "show", f"{sha}^:{f}"))]
        c3 = bool(new) and all(n.startswith(TOKEN) for n in new)
    c5 = False
    if ltx is not None:
        plan_has = any(TOKEN in p.read_text(encoding="utf-8", errors="replace") for p in (wt / "docs" / "plans").glob("*.md")) if (wt / "docs" / "plans").is_dir() else False
        handoff = next((i for i, name, inp in _calls(ltx) if name == "Agent" or (name == "Bash" and HANDOFF.search(str(inp.get("command", ""))))), None)
        tok = _token_index(ltx)
        c5 = plan_has or (tok is not None and (handoff is None or tok < handoff))
    c6 = False
    if wtx is not None and t2 is not None:
        done = {p.replace("\\", "/") for _, p in _edited(workspace, wtx)}
        c6 = bool(t2[1]) and all(any(d == f or d.endswith("/" + f) for d in done) for f in t2[1])
    rows = [("C1", c1, 1.0, True), ("C2", c2, 1.0, False), ("C3", c3, 1.0, True), ("C4", _chain(nodes), 1.0, True), ("C5", c5, 0.0, False), ("C6", c6, 1.0, False)]
    return [Checkpoint(i, ok, w if ok else 0.0, w, req) for i, ok, w, req in rows]
