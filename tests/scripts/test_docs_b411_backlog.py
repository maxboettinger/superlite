"""B411 pins: the lead's ship step 3 and main's step 6 name the #1291 stuck-check stop (#1344)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDD = ROOT / "skills" / "subagent-driven-development"


def _line(name: str, head: str) -> str:
    hits = [x.strip() for x in (SDD / name).read_text(encoding="utf-8").splitlines() if x.strip().startswith(head)]
    assert len(hits) == 1, (name, head, len(hits))
    return hits[0]


def test_lead_ship_step3_names_stuck_stop():
    s = _line("backlog.md", "3. `merge [--title T] [--body-file F]`")
    assert ("Exit 3 `BLOCKED: PR #N stuck check: ...; lock released, B parked: main runs the rerun, then sl backlog "
            "ship B merge --from-main` is a stuck check (a check run with a conclusion whose status never reaches "
            "COMPLETED, #1291)") in s
    assert "merge already parked the batch and released the lock, so run no `release` and no rerun yourself" in s
    assert "end with `Status: BLOCKED` plus that line, and main reruns the check and ships the batch with `merge --from-main`." in s
    assert s.index("exit 6 is RED") < s.index("Exit 3 `BLOCKED: PR #N stuck check") < s.index("A denied merge")


def test_main_step6_names_stuck_stop():
    s = _line("backlog-main.md", "6. A batch whose lead could not merge")
    assert ("A check run with a conclusion whose status is not COMPLETED is stuck and never finishes (#1291): after a "
            "`maxapp ship` timeout on an open PR, the lead's `merge` and main's `merge --from-main` stop with exit 3 "
            "`BLOCKED: PR #N stuck check: <name> (status S, conclusion C); rerun: gh run rerun <id> -R <repo>`") in s
    assert "park the batch and release the ship lock, counting neither as a run nor as a wait." in s
    assert ('Main runs the named rerun (a check with no run id: rerun it from its page), then '
            '`"$SL" backlog ship B merge --from-main`; `"$SL" backlog start B` cannot help, since a lead cannot '
            'rerun a check.') in s
    assert (s.index("is a healthy wait, up to 30 not counted toward the 5 runs.")
            < s.index("is stuck and never finishes (#1291)") < s.index("`ship B done --pr N` cleans up"))


def test_stuck_texts_match_backlog_ship():
    code = (SDD / "scripts" / "../../../src/superlite/backlog/ship.py").read_text(encoding="utf-8")
    for s in ("(status {status}, conclusion {conclusion})", "gh run rerun ", " on GitHub", " at {url}",
              "lock released, {bid} parked: main runs the rerun, then sl backlog ship {bid} merge --from-main"):
        assert s in code, s
