"""docs/fleet.md: the "Leads outside backlog mode" section (B273, #906)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
DOC = ROOT / "docs" / "fleet.md"

BULLETS = [
    "- The lead is its own Claude session: its `sl orchestrator set ai --plan .superlite` and `sl fleet on --plan .superlite` give it its own run binding and its own session fleet; main's binding stays.",
    "- Without `--brief`, spawn writes `<worktree>/.superlite/briefs/lead.md` (`fleet_lead.plan_brief`): build the plan with its own fleet, the final review, the test layers, commits on the worktree's branch; never push, merge, open a pull request or ship (main decides the integration). With `--brief F` it sends F unchanged. A plan lead starts without the ship allow rules.",
    "- Admission: the disk gate and the machine gate as for `backlog start` (`BLOCKED: lead for <worktree> not started: <why>`, exit 3). Refused with exit 2 before any pane: P not found, P outside a git checkout, P in this run's own worktree, a live lead of this fleet already in that worktree (`Wn already leads <worktree>; stop it first: sl fleet stop Wn`), a path that is no plan without `--brief` (`pass a plan file, or --brief F`), and `--tier`, `--machine`, `--for-dispatch`, `--for-review`, `--package` or `--note`.",
    "- The report label defaults to `lead-<worktree folder>`. Spawn prints `Wn lead <worktree>: progress: sl fleet status; run state: sl status --plan <worktree>/.superlite; wait: sl fleet wait Wn --timeout 0 as a background command (no time limit; returns at DONE, NEEDS_DECISION or BLOCKED); answer: sl fleet send Wn --text T`.",
    "- Progress without stopping the lead: `sl fleet status` prints one `lead Wn <worktree>: ...` line per live lead (`status.lead_progress`, batch leads too): its plan and task count, the task groups (checkpointed, running, held, open), its busy workers, and `question: open <path>` while a question.json newer than the last message waits.",
    "- Decisions: `NEEDS_DECISION` is a report status; every lead's brief line lists it, and `fleet wait` ends the lead's line with ` question=<worktree>/.superlite/question.json` when that file exists. It is no wave-OK status, so `fleet wait --wave` and `--any` return on it. Main asks the user and answers with `sl fleet send Wn --text \"<answer>\"`.",
    "- `fleet stop Wn` stops the lead's own workers first, then the lead; `fleet restore` resumes it like any lead.",
]


def test_docs_b273_section():
    text = DOC.read_text(encoding="utf-8")
    head = "## Leads outside backlog mode"
    assert head in text
    assert text.index(head) < text.index("## Batch leads (backlog mode)")
    for b in BULLETS:
        assert b in text, b[:60]


def test_docs_b273_messages_match_code():
    lead = (SCRIPTS / "../../../src/superlite/fleet/lead.py").read_text(encoding="utf-8")
    for s in ("already leads", "not started:", "progress: sl fleet status", "pass a plan file, or --brief F"):
        assert s in lead, s
    assert "question=" in (SCRIPTS / "../../../src/superlite/fleet/io.py").read_text(encoding="utf-8")
    assert "NEEDS_DECISION" in (SCRIPTS / "../../../src/superlite/fleet/report.py").read_text(encoding="utf-8")
    assert "lead_progress" in (SCRIPTS / "../../../src/superlite/fleet/cli.py").read_text(encoding="utf-8")


def _row(start):
    lines = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
    return next((x for x in lines if x.startswith(start)), "")


def test_docs_1453_task_ids():
    bullets = [x for x in DOC.read_text(encoding="utf-8").splitlines() if x.startswith("- ") and "#1453" in x]
    assert any("--task-ids" in x and "+N more" in x for x in bullets)
    assert "status --task-ids" in _row("| `fleet` |")
    assert "--task-ids" in _row("| `fleet_io` |")
    for name in ("../../../src/superlite/fleet/cli.py", "../../../src/superlite/fleet/io.py"):  # moved there (W3.9)
        assert '"--task-ids"' in (SCRIPTS / name).read_text(encoding="utf-8"), name


def test_docs_1452_lead_archive_row():
    row = _row("| `backlog_ship` lead run archive (#1452) |")
    for s in ("orchestrator end", "maxapp ship", "_shipped", "drop_worktree", "sl orchestrator set ai --plan .superlite"):
        assert s in row, s
    ship = (SCRIPTS / "../../../src/superlite/backlog/ship.py").read_text(encoding="utf-8")
    assert "reopen the run first: sl orchestrator set ai --plan .superlite" in ship
