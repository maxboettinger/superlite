from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _lines(name):
    return (ROOT / "docs" / name).read_text(encoding="utf-8").splitlines()


def test_tools_brief_check_row():
    lines = _lines("tools.md")
    rows = [i for i, x in enumerate(lines) if x.startswith("| `fleet brief check` (#1250) |")]
    assert len(rows) == 1
    i = rows[0]
    assert lines[i - 1].startswith("| `fleet` brief checks (#1089")
    for s in ("brief ok:", "exit 2", "writes nothing"):
        assert s in lines[i]


def test_tools_wait_runs_line():
    hits = [x for x in _lines("tools.md") if x.startswith("`fleet wait --timeout 0` waits without a limit;")]
    assert len(hits) == 1
    assert "`fleet wait --plan A --plan B`" in hits[0] and "#1251" in hits[0]


def test_fleet_md_wait_runs():
    hits = [x for x in _lines("fleet.md") if x.startswith("- `fleet wait [--timeout 540000] [W1 ...]`")]
    assert len(hits) == 1
    assert "(`--plan A --plan B`, #1251)" in hits[0]


def test_no_one_run_only_claim():
    assert "one call covers one run's state dir (see" not in (ROOT / "docs/tools.md").read_text(encoding="utf-8")
    assert "one call covers one run's state dir because" not in (ROOT / "docs/fleet.md").read_text(encoding="utf-8")


def _skill_fleet():
    return (ROOT / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")


def test_skill_fleet_wait_several_runs():
    text = _skill_fleet()
    assert "One wait covers one run's state dir" not in text
    assert ("`fleet wait --plan A --plan B` waits on several runs in one call, and each line a run prints "
            "starts `<run folder>: `") in text
    assert "worker ids with several runs exit 2, #1251)" in text


def test_skill_fleet_brief_check_beside_1015():
    line = next(x for x in _skill_fleet().splitlines() if "(#1015, #1024)" in x)
    assert '`"$SL" fleet brief check FILE [--role R] [--label L] --plan $PLAN`' in line
    assert "`brief ok: <file> (role R)`" in line and "writes nothing (#1250)" in line
    assert line.index("(#1015, #1024)") < line.index("fleet brief check")
