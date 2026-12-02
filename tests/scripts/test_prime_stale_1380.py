# tests/scripts/test_prime_stale_1380.py: a Global constraints edit after build_prime reaches primed workers (#1380)
import sys
import pytest
from test_plan_tools import SCRIPTS, make_plan
sys.path.insert(0, str(SCRIPTS))
import build_prime  # noqa: E402
import plan_tools as pt  # noqa: E402
import state  # noqa: E402
import task as task_mod  # noqa: E402

NOTE = "Global constraints changed after your prime was built; this section is current and wins over your prime's."


@pytest.fixture
def plan(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    (proj / ".git").mkdir(parents=True)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    p = make_plan(proj, [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "src/b.py"}])
    p.write_text(p.read_text(encoding="utf-8") + "\n## Global constraints\n\n- keep a.py\n", encoding="utf-8")
    return p


def edit(p):
    p.write_text(p.read_text(encoding="utf-8").replace("- keep a.py", "- drop a.py from T2"), encoding="utf-8")


def test_build_prime_writes_digest(plan):
    assert build_prime.main(["--plan", str(plan)]) == 0
    f = state.plan_dir(str(plan)) / "prime-constraints.sha256"
    assert f.read_text(encoding="utf-8").strip() == build_prime.constraints_digest(pt.Plan.load(str(plan)))
    assert len(f.read_text(encoding="utf-8").splitlines()) == 1


def test_prime_stale_after_constraint_edit(plan):
    build_prime.main(["--plan", str(plan)])
    assert build_prime.prime_stale(str(plan)) is False
    edit(plan)
    assert build_prime.prime_stale(str(plan)) is True
    build_prime.main(["--plan", str(plan)])
    assert build_prime.prime_stale(str(plan)) is False


def test_prime_stale_without_prime(plan):
    assert build_prime.prime_stale(str(plan)) is False
    d = state.plan_dir(str(plan))
    d.mkdir(parents=True, exist_ok=True)
    (d / "prime.md").write_text("x", encoding="utf-8")
    assert build_prime.prime_stale(str(plan)) is False
    assert build_prime.prime_stale(str(plan.parent / "missing.md")) is False


def test_task_prints_current_constraints_when_stale(plan, capsys):
    build_prime.main(["--plan", str(plan)])
    capsys.readouterr()
    task_mod.main(["T2", "--plan", str(plan)])
    before = capsys.readouterr().out
    assert NOTE not in before and "- drop a.py from T2" not in before
    assert "`sl task T2 --constraints`" in before
    edit(plan)
    task_mod.main(["T2", "--plan", str(plan)])
    after = capsys.readouterr().out
    assert NOTE in after and "- drop a.py from T2" in after
    assert after.index("## Global constraints") < after.index(NOTE) < after.index("- drop a.py")


@pytest.mark.parametrize("flags", [["--tier", "haiku"], ["--prime", "mini"]])
def test_mini_only_build_keeps_prime_stale(plan, flags):
    build_prime.main(["--plan", str(plan)])
    edit(plan)
    assert build_prime.prime_stale(str(plan)) is True
    build_prime.main(["--plan", str(plan), *flags])
    assert build_prime.prime_stale(str(plan)) is True
    build_prime.main(["--plan", str(plan)])
    assert build_prime.prime_stale(str(plan)) is False
