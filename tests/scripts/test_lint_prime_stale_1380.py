"""Lint warns when Global constraints changed after build_prime wrote the prime (#1380)."""
import sys
import pytest
from test_plan_tools import SCRIPTS, make_plan, run

sys.path.insert(0, str(SCRIPTS))
import build_prime  # noqa: E402

PREFIX = "WARNING: PRIME: Global constraints changed since build_prime"


@pytest.fixture
def plan(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    (proj / ".git").mkdir(parents=True)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    p = make_plan(proj, [{"id": "T1", "owns": "src/a.py"}])
    p.write_text(p.read_text(encoding="utf-8") + "\n## Global constraints\n\n- keep a.py\n", encoding="utf-8")
    return p


def prime_lines(p):
    return [ln for ln in run(SCRIPTS / "plan_tools.py", "lint", "--plan", p).out.splitlines() if "PRIME:" in ln]


def test_lint_warns_stale_prime(plan):
    assert prime_lines(plan) == []
    assert build_prime.main(["--plan", str(plan)]) == 0
    assert prime_lines(plan) == []
    plan.write_text(plan.read_text(encoding="utf-8").replace("- keep a.py", "- drop a.py"), encoding="utf-8")
    lines = prime_lines(plan)
    assert len(lines) == 1 and lines[0].startswith(PREFIX)
    assert "build_prime --plan" in lines[0] and "sl task" in lines[0]
