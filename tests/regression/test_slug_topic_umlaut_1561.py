import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(HERE))
import run_archive  # noqa: E402


def test_slug_topic_folds_umlauts_and_eszett(tmp_path):
    plan = tmp_path / "p.md"
    plan.write_text("# Größe Übersicht\n", encoding="utf-8")
    assert run_archive._slug_topic(plan) == "grosse-ubersicht"
