"""Lead-cap and backlog docs: backlog-main.md, docs/tools.md, docs/config.md, commands/backlog.md and docs/fleet.md (#748, #761),
plus the SDD backlog.md and fixing.md pins moved from deleted duplicate docs tests (#1527)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAIN = (ROOT / "skills" / "subagent-driven-development" / "backlog-main.md").read_text(encoding="utf-8")
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
CONFIG = (ROOT / "docs" / "config.md").read_text(encoding="utf-8")
CMD = (ROOT / "commands" / "backlog.md").read_text(encoding="utf-8")
FLEET_DOC = (ROOT / "docs" / "fleet.md").read_text(encoding="utf-8")
SDD = ROOT / "skills" / "subagent-driven-development"


def step(n):
    return next(l for l in MAIN.splitlines() if l.startswith(f"{n}. "))


def row(name):
    return next(l for l in TOOLS.splitlines() if l.startswith(f"| `{name}` |"))


def test_main_step4_names_cap():
    s = step(4)
    for w in ("[--cap N]", "`cap:`", "`room`", "`lead_units`", "`leads_per_repo`", "`leads_per_machine`", "`lead_weekly_max`", "fixed cap 2"):
        assert w in s, w
    assert "[--cap 2]" not in MAIN


def test_main_step5_rereads_cap():
    assert "before each start round" in step(5)


def test_main_status_texts():
    assert "`start, or after Bx`" in step(1)
    assert "`B has no open question`" in step(3)


def test_main_step2_depends_lines():
    s = step(2)
    assert "`depends: B no longer waits for D: no shared file and no reason`" in s
    assert "`B waits for D: <reason>`" in s


def test_tools_rows():
    r = row("backlog")
    for w in ("`cap:`", "`room`", "`lead_units`", "`leads_per_repo`", "`leads_per_machine`", "`lead_weekly_max`", "start, or after B", "B has no open question"):
        assert w in r, w
    r = row("backlog_run")
    assert "[--cap N]" in r and "--cap 2" not in r


def test_config_lead_cap_section():
    sec = CONFIG.split("\n## Lead cap\n")[1].split("\n## ")[0]
    for w in ("room", "lead_units", "leads_per_repo", "leads_per_machine", "fixed cap 2", "cap:"):
        assert w in sec, w
    assert "worker" in next(l for l in sec.splitlines() if l.startswith("- `lead_weekly_max`"))


def test_tools_backlog_run_row_punctuation():
    r = row("backlog_run")
    assert "rest.; without" not in r
    assert "for the rest. Without `--cap` start reads the cap: line's limit" in r


def test_build_lead_keys_named():  # from test_docs_build_lead_699.py (#1527)
    assert "lead.build_model" in TOOLS
    assert "lead.build_model" in CONFIG and "lead.build_effort" in CONFIG


def test_backlog_command_no_fixed_cap():  # from test_docs_lead_cap_748.py (#1527)
    assert "capped at 2" not in CMD and "cap:" in CMD and "--cap N" in CMD


def test_fleet_doc_machine_gate_points_to_config():  # from test_docs_lead_cap_748.py (#1527)
    line = next(ln for ln in FLEET_DOC.splitlines() if ln.startswith("- Machine gate"))
    assert "docs/config.md" in line and "room" in line


def test_lead_skill_names_the_build_lead():  # from test_docs_build_lead_699.py (#1527)
    t = (SDD / "backlog.md").read_text(encoding="utf-8")
    assert "lead.build_model" in t and "Status: DONE planned: <plan>" in t


def test_fixing_names_the_plain_commit():  # from test_docs_580_fleet.py (#1527)
    assert "plain git commit" in (SDD / "fixing.md").read_text(encoding="utf-8")
