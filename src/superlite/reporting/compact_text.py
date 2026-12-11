"""Texts for the automatic compaction of a superlite session (Claude Code PreCompact and SessionStart(compact) hooks).

    compact_text.instructions() -> str          what the compaction summary keeps and drops
    compact_text.continuation(sl_dir, sid=None) -> str    what the session reads after compaction: how to go on, and the run state

The run state is what `sl status` prints for sl_dir, plus `sl backlog status` while a batch is not shipped; each line is
cut at 300 characters and the block at 3,000. It is read in this process, never changed. If it raises or takes longer
than 5 seconds, the text names the command instead, so the session is always told how to go on.

CLI: compact_text.py instructions | continuation <sl_dir>. Stdlib only.
"""
from __future__ import annotations
import importlib

from superlite.core.jsonfile import read_object
import json
import os
import sys
import threading
import time
from pathlib import Path
from collections.abc import Sequence
from typing import Any


__all__ = ["instructions", "continuation", "own_lead", "inline_lines", "review_lines"]

_LINE_MAX = 300
_STATE_MAX = 3000
_STATE_LIMIT_S = 5.0

_INSTRUCTIONS = (
    "This session orchestrates a superlite run. The run state (plan, tasks, backlog, test results) is on disk and is "
    "shown again after compaction: do not restate it.\n"
    "Keep, verbatim where short:\n"
    "1. The user's goal and every standing instruction, ruling or correction they gave, newest last.\n"
    "2. Decisions made in this session with their reason, and the options ruled out.\n"
    "3. In flight now: background commands, agents, workers and leads, what each will return, and any question "
    "waiting on the user.\n"
    "4. The exact next step.\n"
    "5. The paths of files that hold state, not their contents.\n"
    "6. For an inline build (no plan): its flow, worktree and branch, design and packet files, and whether its final "
    "review is done.\n"
    "Drop: tool output, file contents, diffs, test logs, and finished tasks beyond one line each."
)

_GO_ON = (
    "Load no skill the next step does not need. Then continue the run from its next step without asking for "
    "confirmation; ask only when a major decision is open. If a background command, worker or lead is still running, "
    "wait for it; do not start it again."
)
_PREFIX = "The context was compacted automatically; the conversation summary may be incomplete. "
_WITH_STATE = ("The context was compacted automatically; the conversation summary may be incomplete. "
               "Trust the run state below over the summary. ")
_NO_STATE = ("The context was compacted automatically; the conversation summary may be incomplete. "
             "Run `sl status` first (backlog mode: `sl backlog status`) and trust it over the summary. ")


def instructions() -> str:
    """Summary instructions for the compaction of an orchestrator session."""
    return _INSTRUCTIONS


def _backlog_lines(sd: Path) -> list[str]:
    """`sl backlog status` lines while sd holds a backlog with a batch that is not shipped, else none."""
    if not (sd / "backlog.json").is_file():
        return []
    from superlite.backlog import state as backlog_state
    data = backlog_state.load(sd / "backlog.json")
    batches = data.get("batches") or []
    if not any(isinstance(b, dict) and b.get("state") != "shipped" for b in batches):
        return []
    return list(backlog_state.status_lines(data))


def _state_lines(sd: Path) -> list[str]:
    from superlite.orchestrator import orchestrator
    from superlite.reporting import status
    return list(status.overview(sd, orchestrator.plan_file(sd, None))) + _backlog_lines(sd)


def _has_run(sd: Path) -> bool:
    """True when sd holds a run: a plan, fleet on, or a backlog batch that is not shipped."""
    fleet_state = importlib.import_module("superlite.fleet.state")
    from superlite.orchestrator import orchestrator
    return bool(orchestrator.plan_file(sd, None) is not None or fleet_state.is_on(sd) or _backlog_lines(sd))


def _state(sd: Path) -> tuple[bool, str, str]:
    """(has a run, the capped run state, the capped inline block); the state is "" when it cannot be read within the limit.
    The inline block is read only while there is no run; an inline read past the limit counts as a run (the fallback text)."""
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["run"] = _has_run(sd)
        except BaseException:  # unreadable: assume a run, the state read decides
            box["run"] = True
        try:
            box["lines"] = _state_lines(sd)
        except BaseException:  # a corrupt state file or a SystemExit of a tool: no state, never a traceback
            box["lines"] = None
        if not box["run"]:
            try:
                box["inline"] = inline_lines(sd)
            except BaseException:
                box["inline"] = []

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(_STATE_LIMIT_S)
    has_run: bool = box.get("run", True)
    lines: list[str] | None = box.get("lines")
    if not has_run and "inline" not in box:  # the inline read did not finish in time: tell the session to run `sl status`
        return True, "", ""
    inline = _cap_lines(box.get("inline") or [])
    if not lines:
        return has_run, "", inline
    return has_run, _cap_lines(lines), inline


def _cap_lines(lines: list[Any], line_max: int = _LINE_MAX) -> str:
    """The lines as one block: one line each without control characters (the hook puts it into a JSON string), each cut at
    line_max characters, the block at 3,000."""
    out: list[str] = []
    used = 0
    for ln in lines:
        ln = " ".join("".join(c for c in str(ln) if c >= " " or c.isspace()).split())
        if len(ln) > line_max:
            ln = ln[:line_max - 3] + "..."
        if used + len(ln) + 1 > _STATE_MAX:
            break
        out.append(ln)
        used += len(ln) + 1
    return "\n".join(out)


def _utc(sec: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(sec))


def _int(v: object) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _branch(w: Path) -> str:
    """The branch of checkout w read from files only (a bare SHA gives its first 7 characters); "" on any error."""
    try:
        g = w / ".git"
        if g.is_file():
            gd = g.read_text(encoding="utf-8", errors="replace").strip().partition(":")[2].strip()
            g = Path(gd) if Path(gd).is_absolute() else w / gd
        head = (g / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if head.startswith("ref: refs/heads/"):
        return head[len("ref: refs/heads/"):]
    return head[:7]


def _last_review(files: list[Path], bound: int | None, kept: list[Path], branch: str) -> tuple[int, str] | None:
    """(epoch milliseconds, start of the reply) of the newest counted final-reviewer stop at or after bound, else None. A
    `superlite:final-reviewer` stop counts; a `fleet:superlite:final-reviewer` stop counts when its reply holds `Verdict:`.
    A line of a kept file counts only when its `branch` is a non-empty string equal to branch."""
    best: tuple[int, str] | None = None
    for f, needs_branch in [(f, False) for f in files] + [(f, True) for f in kept]:
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    if "final-reviewer" not in raw:
                        continue
                    try:
                        e = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(e, dict) or e.get("ev") != "stop" or not isinstance(e.get("t"), (int, float)):
                        continue
                    if needs_branch and not (branch and e.get("branch") == branch):
                        continue
                    typ, last = e.get("type"), str(e.get("last") or "")
                    if typ != "superlite:final-reviewer" and not (typ == "fleet:superlite:final-reviewer" and "Verdict:" in last):
                        continue
                    t = e["t"]
                    if isinstance(t, bool) or not 0 <= t <= 10**15:  # NaN, infinities and absurd values fail here
                        continue
                    ms = int(t)
                    if (bound is None or ms >= bound * 1000) and (best is None or ms >= best[0]):
                        best = (ms, last)
        except OSError:
            continue
    return best


def _build(sd: Path) -> tuple[str, list[int], Path | None, list[Path]] | None:
    """(flow, start times, worktree, state folders) of the inline build of state folder sd, None when sd marks none. A link
    to a worktree that holds a run marker (a planned run) counts as no link."""
    from superlite.core import state  # noqa: PLC0415
    marker = read_object(sd / "inline-flow.json", errors="replace")
    link = read_object(sd / "worktree.json", errors="replace")
    path = link.get("path")
    w = Path(path) if isinstance(path, str) and path and Path(path).is_dir() else None
    if w is not None and state.has_run(w / ".superlite"):
        w = None
    raw = marker.get("flow")
    flow = raw if isinstance(raw, str) else ""
    if not flow and w is None:
        return None
    ats = [a for a in (_int(marker.get("at")), _int(link.get("at") if w is not None else None)) if a is not None]
    if w is None and state.linked_worktree(sd.parent):  # a marker-only folder inside a linked worktree's own .superlite
        w = sd.parent
    folders: list[Path] = []  # each state folder once, by realpath
    for d in ([w / ".superlite"] if w is not None else []) + [sd]:
        if os.path.realpath(d) not in [os.path.realpath(x) for x in folders]:
            folders.append(d)
    return flow, ats, w, folders


def _review(sd: Path, flow: str, ats: list[int], w: Path | None, folders: list[Path]) -> list[str]:
    """The closing-review lines of a build read by _build."""
    from superlite.core import state  # noqa: PLC0415
    if flow == "small":
        return ["review: small flow: one superlite:package-reviewer on the diff closes it; a build that grew into a "
                "feature owes a fresh superlite:final-reviewer instead"]
    bound = max(ats) if ats else None
    files = [f for d in folders for f in [d / "metrics.jsonl"] + sorted(d.glob("remote/*/metrics.jsonl"))]
    seen = _last_review(files, bound, [d / "final-reviews.jsonl" for d in folders],
                        _branch(w if w is not None else state.project(sd)))
    gate = "before a commit to the default branch, a push or a ship"
    if seen is not None:
        at, last = _utc(seen[0] // 1000), seen[1]
        if "Verdict: CHANGES_REQUESTED" in last:
            return [f"final review: owed, the superlite:final-reviewer at {at} requested changes",
                    f"next: fix its findings, then run a fresh superlite:final-reviewer {gate}"]
        if "Verdict: APPROVED" in last and "partial" not in last.lower():
            return [f"final review: approved at {at}"]
        return [f"final review: a superlite:final-reviewer stopped at {at}, its reply's start names no approval; "
                f"read its verdict {gate}"]
    return [f"final review: owed, no superlite:final-reviewer approved since {_utc(bound) if bound is not None else 'the start'}",
            f"next: {gate}: save the design as .superlite/design.md, run sl plan_tools packet --inline --spec "
            ".superlite/design.md --base <start-sha>, then a fresh superlite:final-reviewer (a trivial change: say so and "
            "skip it)"]


def review_lines(sd: Path) -> list[str]:
    """The closing-review lines of sd's inline build (#1794, #1865), [] when sd marks none."""
    build = _build(sd)
    return [] if build is None else _review(sd, *build)


def inline_lines(sd: Path) -> list[str]:
    """The inline build of state folder sd (no plan): flow and start, worktree and branch, design and packet files, and
    the state of its closing final review (#1573, #1586). [] when sd marks no inline build."""
    build = _build(sd)
    if build is None:
        return []
    flow, ats, w, folders = build
    since = min(ats) if ats else None
    where = "no worktree recorded"
    if w is not None:
        br = _branch(w)
        where = f"worktree {w}" + (f" (branch {br})" if br else "")
    out = [f"inline build: flow {flow or 'not marked'} since {_utc(since) if since is not None else 'an unknown time'}; {where}"]
    held = 0
    for d in folders:
        names = [n for n in ["design.md"] + sorted(p.name for p in d.glob("review-packet*.md")) if (d / n).is_file()]
        if names:
            out.append(f"inline state: {d}: " + ", ".join(names))
            held += 1
    if not held:
        out.append("inline state: no design.md or review packet yet")
    return out + _review(sd, *build)


def own_lead(sl_dir: str, sid: str | None) -> str | None:  # the id of this session's stopped lead whose run folder is sl_dir, else None (#1471)
    """None too while any lead of that folder is not stopped (a respawn). Never raises: a failing lookup gives None."""
    if not sid:
        return None
    found = None
    try:
        fleet_state = importlib.import_module("superlite.fleet.state")  # noqa: PLC0415
        want = Path(sl_dir).resolve()
        for fleet in fleet_state.session_fleets(sid):
            for wid, w in (fleet_state.load(fleet).get("workers") or {}).items():
                if w.get("role") == "lead" and w.get("lead_sd") and Path(str(w["lead_sd"])).resolve() == want:
                    if w.get("state") != "stopped":  # the folder has a live lead
                        return None
                    found = found or str(wid)
    except Exception:  # noqa: BLE001
        return None
    return found


def continuation(sl_dir: str, sid: str | None = None) -> str:
    """What a session reads after compaction: how to go on, then the run state when it could be read.
    A folder owned by another session (or by one when sid is unknown) gives only that fact; a folder with no run says so."""
    from superlite.core import state as session_state
    own = session_state.owner(sl_dir)
    if own is not None and own != sid:
        lead = own_lead(sl_dir, sid)
        if lead:  # this session's own stopped lead: name the way to archive its run (#1471)
            return (_PREFIX + f"The run folder {sl_dir} is the run of lead {lead}, which this session spawned and stopped; it is still owned by "
                    f"that lead's session ({own}). Do not continue or ship its build from here; to archive the run: sl orchestrator takeover "
                    f"--plan {sl_dir}, then sl orchestrator end --plan {sl_dir}; then follow the summary.")
        return (_PREFIX + f"The run folder {sl_dir} is owned by another session ({own}), not this one: its plan, "
                "backlog, workers and leads are not this session's. Do not start, continue or ship anything from it; "
                "follow the summary.")
    has_run, state, inline = _state(Path(sl_dir))
    if not has_run:
        if inline:
            return (_PREFIX + "This session runs an inline build (no plan, fleet off); trust its state below over the summary. "
                    + _GO_ON + "\n\nInline build:\n" + inline)
        return _PREFIX + (f"No run is on record in {sl_dir} (no plan, fleet off, no open batch): there is no run to "
                          "continue; follow the summary.")
    if not state:
        return _NO_STATE + _GO_ON
    return _WITH_STATE + _GO_ON + "\n\nRun state:\n" + state


def main(argv: Sequence[str] | None = None) -> int:  # CLI for hooks: `instructions`, or `continuation <sd> [<session id>]`
    args = sys.argv[1:] if argv is None else list(argv)
    cmd = args[0] if args else ""
    if cmd == "instructions":
        print(instructions(), flush=True)
        return 0
    if cmd == "continuation" and len(args) > 1:
        import os
        sid = args[2] if len(args) > 2 and args[2] else None
        if sid:  # the hook's session id decides, so the owner line of `sl status` agrees
            os.environ["SUPERLITE_SESSION_ID"] = sid
        else:
            os.environ.pop("SUPERLITE_SESSION_ID", None)
        print(continuation(args[1], sid), flush=True)
        sys.stdout.flush()
        os._exit(0)  # a state read still running past the limit must not hold the hook
    return 2  # unknown command


if __name__ == "__main__":
    sys.exit(main())
