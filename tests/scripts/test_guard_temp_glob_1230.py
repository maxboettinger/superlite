"""#1230: a brace word below a variable and a dot glob that may be `..` cannot climb into the project."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


@pytest.fixture
def T(tmp_path):
    t = (tmp_path / "t").resolve()
    (t / "x").mkdir(parents=True)
    return str(t)


def run(cmd, P):
    return judge(cmd, P, P, "active")


@pytest.mark.parametrize("cmd", [
    "t={T}/x; touch $t/{{..,a}}/{{..,a}}/p/src/n.py",
    't={T}/x; touch "$t"/{{..,a}}/{{..,a}}/p/src/n.py',
    "t={T}/x; touch ${{t}}/{{a,..}}/{{a,..}}/p/src/n.py",
])
def test_brace_word_below_a_variable_climbs(P, T, cmd):
    v = run(cmd.format(T=T), P)
    assert v is not None and v.rel == "src/n.py", v


@pytest.mark.parametrize("cmd", [
    "t={T}/x; touch $t/.*/.*/p/src/n.py",
    "t={T}/x; touch $t/.?/.?/p/src/n.py",
    "touch {T}/x/.*/.*/p/src/n.py",
    "t={T}/x; touch $t/{{..,a}}/.*/p/src/n.py",
    "t={T}/x; echo y > $t/.[.]/.*/p/src/a.py",
    "echo y > docs/.*/x.md",
])
def test_dot_glob_that_may_climb_blocks(P, T, cmd):
    assert run(cmd.format(T=T), P) is not None


@pytest.mark.parametrize("cmd", [
    "t={T}/x; touch $t/{{a,b}}.txt",
    "t={T}/x; rm -rf $t/.cache",
    "t={T}/x; rm -rf $t/.*",
    "rm -rf {T}/x/.*",
    "t={T}/x; touch $t/*/a.txt",
    "t={T}/x; touch $t/.c*/a.txt",
    "t={T}/x; touch $t/{{a,b}}/.cache/n.py",
    "echo y > docs/plans/.*.md",
])
def test_harmless_folder_forms_still_pass(P, T, cmd):
    assert run(cmd.format(T=T), P) is None


@pytest.mark.parametrize("cmd", ["touch {T}/.*", "t={T}; rm -rf $t/.*"])
def test_lone_dot_glob_whose_parent_holds_the_project_blocks(P, T, cmd):
    assert run(cmd.format(T=T), P) is not None


def test_link_into_a_folder_that_holds_the_project_is_refused(P):
    v = run(f"ln -s {P}/src {Path(P).parent}", P)
    assert v is not None and v.rel == "src", v


def test_relative_link_source_in_a_mktemp_folder_is_unknown(P, T, monkeypatch):
    monkeypatch.setenv("TMPDIR", T)  # a temp root that does not hold the project
    assert run('d=$(mktemp -d); ln -s ../x "$d/l"', P) is not None


def test_relative_hard_link_glob_from_above_the_project_blocks(tmp_path, T):
    proj = (tmp_path / "superlite").resolve()
    (proj / "src").mkdir(parents=True)
    (proj / "src" / "a.py").write_text("x = 1\n")
    assert judge(f"ln superl*/src/a.py {T}/x/h", str(tmp_path.resolve()), str(proj), "active") is not None
