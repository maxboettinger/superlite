"""#1230: a link into the project made outside it is refused (main's ruling)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


@pytest.fixture
def T(tmp_path):
    t = (tmp_path / "t").resolve()
    t.mkdir()
    return str(t)


def run(cmd, P):
    return judge(cmd, P, P, "active")


@pytest.mark.parametrize("cmd, rel", [
    ('ln -s "$CLAUDE_PROJECT_DIR/src" "{T}/l"; echo y > "{T}/l/x.py"', "src"),
    ('t={T}; ln -s "$CLAUDE_PROJECT_DIR/src" "$t/l"; echo y > "$t/l/x.py"', "src"),
    ('ln -s "{P}/src" "{T}/l"', "src"),
    ('ln -sf "{P}/docs" "{T}/d"', "docs"),
    ('ln -s "{P}" "{T}/whole"', "."),
    ("cd {T} && ln -s ../p/src l && echo y > l/x.py", "src"),
    ('ln -s "{P}/src" ~/b370-l; echo y > ~/b370-l/x.py', "src"),
    ('ln -s "{P}/src" "{P}/docs" "{T}/"', "src"),
    ('cp -rs "{P}/src" "{T}/c"', "src"),
])
def test_link_into_project_made_outside_is_refused(P, T, cmd, rel):
    v = run(cmd.format(P=P, T=T), P)
    assert v is not None and v.rel == rel, v


def test_link_from_a_mktemp_folder_is_refused(P):
    v = run('t=$(mktemp -d); ln -s "$CLAUDE_PROJECT_DIR/src" "$t/l"', P)
    assert v is not None, v


@pytest.mark.parametrize("cmd", ['ln -s "$x" "{T}/l"', 'ln -s "$(cat f)" "{T}/l"'])
def test_unknown_link_source_outside_is_unknown(P, T, cmd):
    v = run(cmd.format(P=P, T=T), P)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd", [
    'ln -s /usr/bin "{T}/l"',
    'ln -s "{T}/a" "{T}/b"; echo y > "{T}/b/x.py"',
    'ln -s a "{T}/b"',
    "cd {T} && ln -s x y && echo hi > y",
])
def test_link_outside_to_outside_passes(P, T, cmd):
    assert run(cmd.format(P=P, T=T), P) is None
