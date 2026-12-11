"""#1213: the docs name what #1197, #1203, #1201, #1204, #1219 and #1220 shipped."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLEET = (ROOT / "docs" / "fleet.md").read_text(encoding="utf-8")
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
SDD = (ROOT / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")

RECORD = ("A `run_tests --task Tn --record` summary is GREEN when it copied or removed a reference, whatever its counts, and prints its "
          "`run_tests: record:` lines (#1197); a RED run without `--record` prints `tests <summary> snapshot images: <dir> (N files)` (#1203).")
REMOVES = ("| `plan_tools lint` REMOVES (#1204) | Lint prints `WARNING: REMOVES: <Tn> lists <name>, ...` for a `**Removes:**` entry no other task's Produces "
           "declares, and for one whose producer the removing task does not depend on. |")
CONTRACT = ("| `pt_review contract` declarations and removals (#1201, #1204) | Function-valued keys of `.js`, `.mjs`, `.jsx` and `.cjs` objects and JS/TS class "
            "fields declare (#1201); once the removing task is committed (its `- commit Tn` line in the ledger `contract --ledger` names, default "
            "`.superlite/progress.md`), a name its `**Removes:**` line lists is skipped with `note: part1: <Tn> Produces <name>: removed by <Tr>; not checked` (#1204). |")
OFF = ("A line that starts with `Do not touch:` or `Off-limits:` (after an optional list bullet, quote mark, number or bold) names a path the worker must "
       "not read or write: the check skips that line, and the refusal names this route and the fenced-block one (#1219).")
TIMEOUT = "A TIMEOUT that still waits on a lead prints the lead's `lead Wn <worktree>: ...` progress line (`status.lead_progress`) after it (#1220)."
HINT = ("Spawn prints `Wn lead <worktree>: progress: sl fleet status; run state: sl status --plan <worktree>/.superlite; wait: sl fleet wait Wn --timeout 0 "
        "as a background command (no time limit; returns at DONE, NEEDS_DECISION or BLOCKED); answer: sl fleet send Wn --text T`.")


def test_each_clause_is_in_its_doc():
    assert RECORD in SDD and RECORD in FLEET
    assert REMOVES in TOOLS and CONTRACT in TOOLS
    assert OFF in FLEET and OFF in SDD and OFF in TOOLS
    assert TIMEOUT in FLEET and TIMEOUT in SDD and TIMEOUT in TOOLS


def test_lead_hint_bullet_matches_the_code():
    assert HINT in FLEET
    code = (ROOT / "skills" / "subagent-driven-development" / "scripts" / "../../../src/superlite/fleet/lead.py").read_text(encoding="utf-8")
    assert "wait: sl fleet wait {wid} --timeout 0 as a background command (no time limit; returns at DONE, NEEDS_DECISION or BLOCKED); answer: sl fleet send {wid} --text T" in code


def test_off_limits_marker_is_in_the_code():
    import re, sys
    sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
    import fleet
    assert isinstance(fleet.OFF_LIMITS, re.Pattern) and fleet.OFF_LIMITS.match("- **Do not touch:** /x")
