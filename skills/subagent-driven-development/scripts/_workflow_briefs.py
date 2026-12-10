"""Paths a worker brief may name: outside-path refusals, shared lock paths and the sl a worktree runs (W2.0, from backlog_brief, fleet and fleet_io).

backlog_brief, fleet and fleet_io re-export every name. outside_paths moved here from fleet (W3.0), so this module does
not load fleet; outside_paths reads fleet_roles.SKILLS and brief_outside backlog_brief's research_reads, both lazily.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

import _moved  # noqa: F401 | puts src/ on sys.path for the superlite package
import state
from superlite.feedback import rules as feedback_rules

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence


REF_SHARED = "Standing note: shared machine-wide paths, kept as written and never copied (a lock file, socket, FIFO or device, or a path the note passes to lockf or flock), so every worktree uses the same one; copy the note's lines as they are: {items} (#1279)."


LOCK_WORDS = {"lockf", "flock"}
def shared_paths(sd: str | Path) -> list[str]:  # the shared machine-wide paths the lead brief's REF_SHARED line lists (#1364)
    try:
        rows = (Path(sd) / "briefs" / "lead.md").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    head, tail = REF_SHARED.split("{items}")
    for ln in rows:
        if ln.startswith(head) and ln.endswith(tail) and len(ln) >= len(head) + len(tail):
            items = (t.strip().removesuffix(".") for t in ln[len(head):len(ln) - len(tail)].split("; "))
            return [t for t in items if t]
    return []


def lock_args(note: str) -> set[str]:  # the paths NOTE passes to lockf or flock, options and numbers skipped (#1279)
    found: set[str] = set()
    for line in note.splitlines():
        words = [x.strip("`'\"()[]{}<>,;:") for x in line.split()]
        for i, word in enumerate(words):
            if os.path.basename(word) not in LOCK_WORDS:
                continue
            for nxt in words[i + 1:]:
                if nxt.startswith("-") or re.fullmatch(r"\d*\.?\d+", nxt):  # flock -w takes fractions
                    continue  # an option or a number
                m = OUT_TOKEN.match(nxt)
                if m:
                    found.add(m.group(1).rstrip("./"))
                break  # the first other word ends the scan
    return found


def is_shared_path(tok: str, path: str, locks: set[str]) -> bool:  # a machine-wide path stays as written: a lockf/flock argument, a `.lock` file, a socket or FIFO (#1279, #1562)
    return tok in locks or os.path.basename(path).lower().endswith(".lock") or (os.path.exists(path) and not os.path.isfile(path) and not os.path.isdir(path))


OUT_TOKEN = re.compile(r"(?<![^\s`'\"(\[{<=,>])(?:file://)?((?:/|~/|\.\./)[\w.@%+#~-][\w.@%+#~/-]*)")


def main_checkout(project: str | Path) -> Path | None:  # the main checkout's root when PROJECT is a linked worktree, else None; reads .git files, no git process (#1067)
    try:
        dot = Path(project) / ".git"
        if not dot.is_file():
            return None
        m = re.match(r"gitdir:\s*(\S.*)", dot.read_text(encoding="utf-8").strip())
        if not m:
            return None
        rel_gitdir: str = m.group(1)
        gitdir = (Path(project) / rel_gitdir).resolve()
        cd = gitdir / "commondir"
        if not cd.is_file():  # a submodule gitdir has no commondir: not a linked worktree
            return None
        common = (gitdir / cd.read_text(encoding="utf-8").strip()).resolve()
        return common.parent if common.name == ".git" and common.is_dir() else None
    except OSError:
        return None


OFF_LIMITS = re.compile(r"^\s*(?:[-*+>]\s+|\d+[.)]\s+)?(?:\*\*|__)?(?:do not touch|off-limits)(?:\*\*|__)?\s*:", re.I)
SYSTEM_TOP = {"dev", "bin", "sbin", "usr", "etc", "System", "Library", "opt", "Applications", "proc", "sys"}


def _plain_text(text: str) -> str:  # TEXT without fenced code blocks and Do not touch: / Off-limits: lines
    keep: list[str] = []
    fence: tuple[str, int] | None = None
    for line in text.splitlines(keepends=True):  # fenced code blocks (diffs, logs) are content, not input paths
        s = line.strip()
        if fence is None:
            if s.startswith("```") or s.startswith("~~~"):
                fence = (s[0], len(s) - len(s.lstrip(s[0])))
            elif not OFF_LIMITS.match(line):  # a Do not touch: / Off-limits: line names paths the worker must not open (#1219)
                keep.append(line)
        elif s.startswith(fence[0] * fence[1]) and not s.strip(fence[0]):  # closing fence: same char, at least as long
            fence = None
    return "".join(keep)


def outside_paths(text: str, project: str | Path, sd: str | Path, skills: str | Path | None = None) -> list[str]:  # path tokens of TEXT that exist (or sit in an existing folder) outside project, sd and the skills folder, first-seen, deduplicated (#1015; #1322: a ../ token only when it exists)
    if skills is None:
        import fleet_roles  # noqa: E402
        skills = fleet_roles.SKILLS
    if state.private(sd):  # a private folder is judged against the launch project (#1088)
        project = state.project(sd)
    bases = [Path(b).resolve() for b in (project, sd, skills)]
    root = main_checkout(project)  # the main checkout's root itself passes (#1067)
    out: list[str] = []
    text = _plain_text(text)
    for m in OUT_TOKEN.finditer(text):
        tok = m.group(1).rstrip("./")
        if not tok or tok in out:
            continue
        p = os.path.expanduser(tok)
        rel = p.startswith("../")
        if rel:
            p = os.path.join(str(project), p)
        p = os.path.normpath(p)
        if p.startswith("//"):
            p = "/" + p.lstrip("/")
        parts = p.split("/")
        if len(parts) > 1 and parts[1] in SYSTEM_TOP:
            continue
        parent = os.path.dirname(p)
        if not (os.path.exists(p) or (not rel and parent != "/" and os.path.isdir(parent))):
            continue
        real = Path(p).resolve()
        if root is not None and real == root:
            continue
        if any(real == b or b in real.parents for b in bases):
            continue
        out.append(tok)
    return out


def checkout_hint(paths: Sequence[str], sd: str | Path) -> str:  # per other git checkout the refused PATHS lie in, how to brief a worker there; "" without one (#1472)
    try:
        project = state.project(sd)
        own = {Path(r).resolve() for r in (project, state.git_root(project), main_checkout(project)) if r is not None}
        found: dict[Path, list[str]] = {}
        for tok in paths:
            root = state.git_root(local_path(tok, project))
            if root is not None and root.resolve() not in own:
                found.setdefault(root, []).append(tok)
        return "".join(f"; {', '.join(toks)} {'lies' if len(toks) == 1 else 'lie'} in the git checkout {r}: brief a worker there with sl fleet on --plan {r}/.superlite, "
                       f"the brief under {r}/.superlite/briefs/ and sl fleet spawn --plan {r}/.superlite (#1472)" for r, toks in found.items())
    except Exception:  # noqa: BLE001 | the refusal stays as it was
        return ""


def outside_error(what: str, where: object, paths: Sequence[str], sd: str | Path) -> str:  # the one-line refusal naming at most five outside paths (#1015)
    named = ", ".join(paths[:5]) + (f" and {len(paths) - 5} more" if len(paths) > 5 else "")
    return (f"error: {what} {where} names paths outside the project, the run folder and the plugin skills folder: {named}; "
            f"a worker cannot read them: copy each file into {sd}/briefs/ and name the copy, or drop the path (#1015)"
            '; a path the worker must not read or write may stay on a line that starts with "Do not touch:" or "Off-limits:", and fenced code blocks are not checked (#1219)'
            + checkout_hint(paths, sd))


TOOL_DIRS = ("skills/subagent-driven-development/scripts/", "skills/subagent-driven-development/probes/")  # where sl finds its tools


WORKTREE_REST = "Every other command (task, incident, run_tests, commit_task) stays on the sl above: it holds the run's state."


def worktree_sl(root: str | Path, superlite_root: str | Path, files: Iterable[object]) -> tuple[str, list[str]] | None:  # (Root's sl, [tool names]) when Root is another superlite checkout and FILES change its tools, else None (#513)
    root = Path(root).resolve()
    sl = root / "skills" / "subagent-driven-development" / "scripts" / "sl"
    if root == Path(superlite_root).resolve() or not sl.is_file():
        return None
    names = []
    for f in files:
        p = str(f).replace("\\", "/")
        while p.startswith("./"):
            p = p[2:]
        if p.startswith(TOOL_DIRS) and Path(p).stem not in names:
            names.append(Path(p).stem)
    return (str(sl), names) if names else None


def local_path(tok: str, project: str | Path) -> str:  # TOK as outside_paths resolves it: expanduser, a leading ../ joined to PROJECT, normpath, a leading // collapsed
    p = os.path.expanduser(tok)
    if p.startswith("../"):
        p = os.path.join(str(project), p)
    p = os.path.normpath(p)
    return "/" + p.lstrip("/") if p.startswith("//") else p


def brief_outside(text: str, project: str | Path, sd: str | Path, role: str = "") -> list[str]:  # outside paths TEXT names that exist on this machine, quoted text read as text; the lead brief's shared paths pass (#1364), and research may name its research-line paths (#1089)
    import backlog_brief as bb  # noqa: E402 | lazy: research_reads stays there
    out: list[str] = [t for t in outside_paths(feedback_rules.unquoted(text, Path(sd)), project, sd) if os.path.exists(local_path(t, project))]
    if out:
        shared = {os.path.normpath(s) for s in shared_paths(Path(sd))}
        out = [t for t in out if t.rstrip(".") not in shared and os.path.normpath(local_path(t, project)) not in shared]  # whole tokens only
    if role == "research" and out:
        reads = [Path(x).resolve() for x in getattr(bb, "research_reads", lambda _sd: [])(Path(sd))]  # research_reads is T2's; absent means no reads
        out = [t for t in out if not any(Path(local_path(t, project)).resolve() == b or b in Path(local_path(t, project)).resolve().parents for b in reads)]
    return out
