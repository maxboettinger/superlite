"""#1780: writing-plans names the ruling forms plan lint reads (#1567, B157)."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WP = ROOT / "skills" / "writing-plans"
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import plan_tools  # noqa: E402

CHAIN = "`Ruling: sequential [chain-<id>] - <why>`"
ACCEPT = "`Ruling: accept predicted N min - <why>`"
CHAIN_RE = re.compile(r"sequential\s*\[(chain-[0-9a-f]+)\]\s*-\s*(.*)$", re.I)  # the match plan_tools lint's CHAIN check applies


def _ruling(form, values):
    line = form.strip("`")
    for old, new in values.items():
        line = line.replace(old, new)
    m = plan_tools.RULING_LINE_RE.match(line)
    assert m, line
    return m.group(1)


def test_split_names_the_chain_ruling_with_its_id():
    s = (WP / "split.md").read_text(encoding="utf-8")
    assert CHAIN in s and "`CHAIN [chain-<id>]:`" in s
    assert "`Ruling: sequential - <why>`" not in s
    m = CHAIN_RE.match(_ruling(CHAIN, {"<id>": "9632", "<why>": "migration first"}))
    assert m and m.groups() == ("chain-9632", "migration first")


def test_split_names_where_lint_reads_rulings():
    s = (WP / "split.md").read_text(encoding="utf-8")
    assert ACCEPT in s
    assert "from the plan or `.superlite/progress.md`, each on its own line outside a code fence" in s


def test_skill_names_the_accept_ruling():
    s = (WP / "SKILL.md").read_text(encoding="utf-8")
    assert ACCEPT in s and "`Ruling: <why>`" not in s
    m = plan_tools.ACCEPT_TARGET_RE.match(_ruling(ACCEPT, {"N min": "30 min", "<why>": "a forced chain"}))
    assert m and m.groups() == ("30", "a forced chain")
