from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLEET = (ROOT / "docs" / "fleet.md").read_text(encoding="utf-8")
RESEARCHER = (ROOT / "agents" / "researcher.md").read_text(encoding="utf-8")
LS = "`ls` works only inside the project and the run folder; outside them use Read or Glob"


def test_ls_bounded():
    assert LS in FLEET
    assert LS in RESEARCHER


def test_1158_exemption_covers_read_paths_only():
    assert "exempt from the path check for the paths its brief reads (#1158), not for its `Output:` file" in FLEET


def test_brief_rules_1363():
    for s in ("Brief rules (#1363)", "a list marker, bold label, backticks or a trailing note may stay",
              "has an Output: line without a file path", "a research worker's write rule is fixed at spawn",
              "spawn it with --web", "names simulator", "fleet brief check", "--web",
              "research worker: writes", "web: on", "brief rules (#1363):"):
        assert s in FLEET, s
