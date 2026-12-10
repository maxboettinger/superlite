"""SDD fleet.md names the gate refusal, the bounded override, the usage fallback, the unsent brief and the waits-on suffix (B243: #902, #909, #903),
and the one-call spawn, the BUSY wait line and the reported, dead and stop texts (#578, #579; moved from test_fleet_docs_578_579.py, #1527)."""
from pathlib import Path

FLEET = (Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "fleet.md").read_text()

# Held elsewhere, so not here: "`findings=N` of a research or writer worker is its answer" (test_docs_b251.py), the missing-brief
# and failed-send clause (test_docs_b285_fleet.py), the send, resume, status clauses (test_docs_b251.py,
# test_docs_fleet_stop_wait_1170.py).
PHRASES = (
    "--over-limit --max-workers N --min-swap-free-mb M",
    "gave up after",
    "a waiting review spawn",
    "accounts skipped:",
    "using its reading from",
    "BLOCKED: Wn L not sent (brief not taken after one resend)",
    " waits on <command>",
    "One call does all three: `fleet spawn --role R [--tier T] --brief <abs file> [--label L] --wait [--timeout 540000] --plan $PLAN`",
    "`BUSY Wn Wm (reported: Wk <json>)` lists the workers still running and names this call's finishers",
    "`--timeout` is in ms (a bare number under 1000 is read as seconds; `540s` and `9m` work too)",
    "Each report is returned once: `Wn <label> already collected: <json>` means another wait got it.",
    "`reported` means the turn ended and `fleet wait Wn` collects it (`fleet report Wn` reads it first)",
    "`dead` (also `Wn <label> DEAD` from wait) means its agent is gone: the line names the fresh `fleet spawn`",
    "`fleet stop Wn` or `--all` closes them.",
    "At freeze, `\"$SL\" fleet stop --all` runs before `trees clean`",
)


def test_fleet_md_names_its_texts():
    for phrase in PHRASES:
        assert phrase in FLEET, phrase
