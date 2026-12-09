"""Texts for the automatic compaction of a superlite session (Claude Code PreCompact and SessionStart(compact) hooks).

    compact_text.instructions() -> str          what the compaction summary keeps and drops
    compact_text.continuation(sl_dir, sid=None) -> str    what the session reads after compaction: how to go on, and the run state

The run state is what `sl status` prints for sl_dir, plus `sl backlog status` while a batch is not shipped; each line is
cut at 300 characters and the block at 3,000. It is read in this process, never changed. If it raises or takes longer
than 5 seconds, the text names the command instead, so the session is always told how to go on.

CLI: compact_text.py instructions | continuation <sl_dir>. Stdlib only.
"""
# Complexity notation:
#   s = lines of the run state, B = bytes of the state files read
from __future__ import annotations

import json  # O(1)
import sys  # O(1)
import threading  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)

__all__ = ["instructions", "continuation", "own_lead", "inline_lines"]

_LINE_MAX = 300
_STATE_MAX = 3000
_STATE_LIMIT_S = 5.0
_INLINE_LINE_MAX = 500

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


def instructions() -> str:  # O(1)
    """Summary instructions for the compaction of an orchestrator session."""
    return _INSTRUCTIONS  # O(1)


def _backlog_lines(sd: Path) -> list[str]:  # O(B)
    """`sl backlog status` lines while sd holds a backlog with a batch that is not shipped, else none."""
    if not (sd / "backlog.json").is_file():  # O(1)
        return []  # O(1)
    import backlog_state  # O(1)
    data = backlog_state.load(sd / "backlog.json")  # O(B)
    batches = data.get("batches") or []  # O(1)
    if not any(isinstance(b, dict) and b.get("state") != "shipped" for b in batches):  # O(batches)
        return []  # O(1)
    return list(backlog_state.status_lines(data))  # O(batches)


def _state_lines(sd: Path) -> list[str]:  # O(B)
    import orchestrator  # O(1)
    import status  # O(1)
    return list(status.overview(sd, orchestrator.plan_file(sd, None))) + _backlog_lines(sd)  # O(B)


def _has_run(sd: Path) -> bool:  # O(B)
    """True when sd holds a run: a plan, fleet on, or a backlog batch that is not shipped."""
    import fleet_state  # O(1)
    import orchestrator  # O(1)
    return bool(orchestrator.plan_file(sd, None) is not None or fleet_state.is_on(sd) or _backlog_lines(sd))  # O(B)


def _state(sd: Path) -> tuple[bool, str]:  # O(B)
    """(has a run, the capped run state); the state is "" when it cannot be read within the limit."""
    box: dict[str, Any] = {}  # O(1)

    def work() -> None:  # O(B)
        try:  # O(1)
            box["run"] = _has_run(sd)  # O(B)
        except BaseException:  # unreadable: assume a run, the state read decides | O(1)
            box["run"] = True  # O(1)
        try:  # O(1)
            box["lines"] = _state_lines(sd)  # O(B)
        except BaseException:  # a corrupt state file or a SystemExit of a tool: no state, never a traceback | O(1)
            box["lines"] = None  # O(1)

    t = threading.Thread(target=work, daemon=True)  # O(1)
    t.start()  # O(1)
    t.join(_STATE_LIMIT_S)  # O(limit)
    has_run: bool = box.get("run", True)  # O(1)
    lines: list[str] | None = box.get("lines")  # O(1)
    if not lines:  # O(1)
        return has_run, ""  # O(1)
    return has_run, _cap_lines(lines)  # O(s)


def _cap_lines(lines: list[Any], line_max: int = _LINE_MAX) -> str:  # O(s)
    """The lines as one block: one line each without control characters (the hook puts it into a JSON string), each cut at
    line_max characters, the block at 3,000."""
    out: list[str] = []  # O(1)
    used = 0  # O(1)
    for ln in lines:  # O(s) iterations
        ln = " ".join("".join(c for c in str(ln) if c >= " " or c.isspace()).split())  # O(len)
        if len(ln) > line_max:  # O(1)
            ln = ln[:line_max - 3] + "..."  # O(1)
        if used + len(ln) + 1 > _STATE_MAX:  # O(1)
            break  # O(1)
        out.append(ln)  # O(1)
        used += len(ln) + 1  # O(1)
    return "\n".join(out)  # O(s)


def _utc(sec: float) -> str:  # O(1)
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(sec))  # O(1)


def _json_obj(path: Path) -> dict[str, Any]:  # O(B)
    """The JSON object in path; {} when the file is missing, unreadable or not an object."""
    try:  # O(1)
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))  # O(B)
    except (OSError, ValueError):  # O(1)
        return {}  # O(1)
    return data if isinstance(data, dict) else {}  # O(1)


def _int(v: Any) -> int | None:  # O(1)
    return v if isinstance(v, int) and not isinstance(v, bool) else None  # O(1)


def _branch(w: Path) -> str:  # O(1)
    """The branch of checkout w read from files only (a bare SHA gives its first 7 characters); "" on any error."""
    try:  # O(1)
        g = w / ".git"  # O(1)
        if g.is_file():  # O(1)
            gd = g.read_text(encoding="utf-8", errors="replace").strip().partition(":")[2].strip()  # O(1)
            g = Path(gd) if Path(gd).is_absolute() else w / gd  # O(1)
        head = (g / "HEAD").read_text(encoding="utf-8", errors="replace").strip()  # O(1)
    except OSError:  # O(1)
        return ""  # O(1)
    if head.startswith("ref: refs/heads/"):  # O(1)
        return head[len("ref: refs/heads/"):]  # O(1)
    return head[:7]  # O(1)


def _review_done(files: list[Path], since: int | None) -> int | None:  # O(B)
    """Epoch seconds of the latest finished final review at or after since in the metrics files, else None."""
    best: int | None = None  # O(1)
    for f in files:  # O(1)
        try:  # O(1)
            with open(f, encoding="utf-8", errors="replace") as fh:  # O(1)
                for raw in fh:  # O(lines)
                    if "final-reviewer" not in raw:  # O(len)
                        continue  # O(1)
                    try:  # O(1)
                        e = json.loads(raw)  # O(len)
                    except ValueError:  # O(1)
                        continue  # O(1)
                    if not isinstance(e, dict) or e.get("ev") != "stop" or not isinstance(e.get("t"), (int, float)):  # O(1)
                        continue  # O(1)
                    typ = e.get("type")  # O(1)
                    if typ != "superlite:final-reviewer" and not (typ == "fleet:superlite:final-reviewer"
                                                                  and "Verdict:" in str(e.get("last") or "")):  # O(1)
                        continue  # O(1)
                    sec = int(e["t"] // 1000)  # O(1)
                    if (since is None or sec >= since) and (best is None or sec > best):  # O(1)
                        best = sec  # O(1)
        except OSError:  # O(1)
            continue  # O(1)
    return best  # O(1)


def inline_lines(sd: Path) -> list[str]:  # O(B)
    """The inline build of state folder sd (no plan): flow and start, worktree and branch, design and packet files, and
    whether its closing final review is done or owed (#1573, #1586). [] when sd marks no inline build."""
    marker = _json_obj(sd / "inline-flow.json")  # O(B)
    link = _json_obj(sd / "worktree.json")  # O(B)
    path = link.get("path")  # O(1)
    w = Path(path) if isinstance(path, str) and path and Path(path).is_dir() else None  # O(1)
    flow = marker.get("flow") if isinstance(marker.get("flow"), str) else ""  # O(1)
    if not flow and w is None:  # O(1)
        return []  # O(1)
    ats = [a for a in (_int(marker.get("at")), _int(link.get("at") if w is not None else None)) if a is not None]  # O(1)
    since = min(ats) if ats else None  # O(1)
    when = _utc(since) if since is not None else "an unknown time"  # O(1)
    where = "no worktree recorded"  # O(1)
    if w is not None:  # O(1)
        br = _branch(w)  # O(1)
        where = f"worktree {w}" + (f" (branch {br})" if br else "")  # O(1)
    out = [f"inline build: flow {flow or 'not marked'} since {when}; {where}"]  # O(1)
    held: list[Path] = []  # O(1)
    dirs = ([w / ".superlite"] if w is not None else []) + [sd]  # O(1)
    for d in dirs:  # O(1)
        for name in ["design.md"] + sorted(p.name for p in d.glob("review-packet*.md")):  # O(files)
            if (d / name).is_file() and (d / name) not in held:  # O(1)
                held.append(d / name)  # O(1)
    out.append("inline state: " + (", ".join(str(p) for p in held) if held else "no design.md or review packet yet"))  # O(files)
    if flow == "small":  # O(1)
        out.append("review: the small flow closes with its package review, no final review")  # O(1)
        return out  # O(1)
    metrics = [sd / "metrics.jsonl"] + ([w / ".superlite" / "metrics.jsonl"] if w is not None else [])  # O(1)
    done = _review_done(metrics, since)  # O(B)
    if done is not None:  # O(1)
        out.append(f"final review: superlite:final-reviewer finished at {_utc(done)}")  # O(1)
    else:  # O(1)
        out.append(f"final review: owed, no superlite:final-reviewer finished since {when}; before a commit to the default "
                   "branch, a push or a ship: save the design as .superlite/design.md, run sl plan_tools packet --inline "
                   "--spec .superlite/design.md --base <start-sha>, then a fresh superlite:final-reviewer (a trivial "
                   "change: say so and skip it)")  # O(1)
    return out  # O(1)


def own_lead(sl_dir: str, sid: str | None) -> str | None:  # O(n * w) the id of this session's stopped lead whose run folder is sl_dir, else None (#1471)
    """None too while any lead of that folder is not stopped (a respawn). Never raises: a failing lookup gives None."""
    if not sid:  # O(1)
        return None  # O(1)
    found = None  # O(1)
    try:  # O(1)
        import fleet_state  # noqa: PLC0415 | O(1)
        want = Path(sl_dir).resolve()  # O(1)
        for fleet in fleet_state.session_fleets(sid):  # O(n)
            for wid, w in (fleet_state.load(fleet).get("workers") or {}).items():  # O(w)
                if w.get("role") == "lead" and w.get("lead_sd") and Path(str(w["lead_sd"])).resolve() == want:  # O(1)
                    if w.get("state") != "stopped":  # the folder has a live lead | O(1)
                        return None  # O(1)
                    found = found or str(wid)  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return None  # O(1)
    return found  # O(1)


def continuation(sl_dir: str, sid: str | None = None) -> str:  # O(B)
    """What a session reads after compaction: how to go on, then the run state when it could be read.
    A folder owned by another session (or by one when sid is unknown) gives only that fact; a folder with no run says so."""
    import state as session_state  # O(1)
    own = session_state.owner(sl_dir)  # O(1)
    if own is not None and own != sid:  # O(1)
        lead = own_lead(sl_dir, sid)  # O(n * w)
        if lead:  # this session's own stopped lead: name the way to archive its run (#1471) | O(1)
            return (_PREFIX + f"The run folder {sl_dir} is the run of lead {lead}, which this session spawned and stopped; it is still owned by "
                    f"that lead's session ({own}). Do not continue or ship its build from here; to archive the run: sl orchestrator takeover "
                    f"--plan {sl_dir}, then sl orchestrator end --plan {sl_dir}; then follow the summary.")  # O(1)
        return (_PREFIX + f"The run folder {sl_dir} is owned by another session ({own}), not this one: its plan, "
                "backlog, workers and leads are not this session's. Do not start, continue or ship anything from it; "
                "follow the summary.")  # O(1)
    has_run, state = _state(Path(sl_dir))  # O(B)
    if not has_run:  # O(1)
        try:  # O(1)
            inline = _cap_lines(inline_lines(Path(sl_dir)), _INLINE_LINE_MAX)  # O(B)
        except Exception:  # noqa: BLE001 | O(1)
            inline = ""  # O(1)
        if inline:  # O(1)
            return (_WITH_STATE.replace("run state", "inline state") + "This session runs an inline build (no plan, fleet off). "
                    "Continue it from its next step; run `sl status` for more.\n\nInline build:\n" + inline)  # O(s)
        return _PREFIX + (f"No run is on record in {sl_dir} (no plan, fleet off, no open batch): there is no run to "
                          "continue; follow the summary.")  # O(1)
    if not state:  # O(1)
        return _NO_STATE + _GO_ON  # O(1)
    return _WITH_STATE + _GO_ON + "\n\nRun state:\n" + state  # O(s)


if __name__ == "__main__":  # O(B) CLI for hooks
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""  # O(1)
    if cmd == "instructions":  # O(1)
        print(instructions(), flush=True)  # O(1)
        sys.exit(0)  # O(1)
    if cmd == "continuation" and len(sys.argv) > 2:  # O(1)
        import os  # O(1)
        sid = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] else None  # O(1)
        if sid:  # the hook's session id decides, so the owner line of `sl status` agrees | O(1)
            os.environ["SUPERLITE_SESSION_ID"] = sid  # O(1)
        else:  # O(1)
            os.environ.pop("SUPERLITE_SESSION_ID", None)  # O(1)
        print(continuation(sys.argv[2], sid), flush=True)  # O(B)
        sys.stdout.flush()  # O(1)
        os._exit(0)  # a state read still running past the limit must not hold the hook | O(1)
    sys.exit(2)  # O(1) unknown command
