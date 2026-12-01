"""#1242: a link source holding the project is unknown; links made by interpreter code pass the same gates as ln."""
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


@pytest.mark.parametrize("src", ['"$CLAUDE_PROJECT_DIR/.."', '"{P}/.."', "/", '"{P}/../.."', "~"])
def test_link_source_holding_the_project_is_unknown(P, T, src, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    v = run(f'ln -s {src.format(P=P)} "{T}/l"', P)
    assert v is not None and v.rel == "?", v


def test_issue_parent_link_then_write_blocks(P, T):
    v = run(f'ln -s "$CLAUDE_PROJECT_DIR/.." "{T}/l"; echo y > "{T}/l/p/src/a.py"', P)
    assert v is not None, v


@pytest.mark.parametrize("cmd", [
    "python3 -c \"import os; os.symlink('{P}/src', '{T}/l')\"",
    "python3 -c \"import os; os.link('{P}/src/a.py', '{T}/h')\"",
    "python3 -c \"from pathlib import Path; Path('{T}/l').symlink_to('{P}/src')\"",
    "python3 -c \"import os; os.system('ln -s {P}/src {T}/l')\"",
    "python3 -c \"import subprocess; subprocess.run(['ln', '-s', '{P}/src', '{T}/l'])\"",
    "node -e \"require('fs').symlinkSync('{P}/src', '{T}/l')\"",
    "python3 - <<'EOF'\nimport os\nos.symlink('{P}/src', '{T}/l')\nEOF",
])
def test_code_link_into_project_made_outside_is_refused(P, T, cmd):
    v = run(cmd.format(P=P, T=T), P)
    assert v is not None and v.rel.startswith("src"), v


def test_issue_code_link_then_write_blocks(P, T):
    v = run(f"python3 -c \"import os; os.symlink('{P}/src', '{T}/l')\"; echo y > {T}/l/a.py", P)
    assert v is not None, v


@pytest.mark.parametrize("cmd", [
    "python3 -c \"import os; os.symlink(input(), '{T}/l')\"",
])
def test_unreadable_code_link_is_unknown(P, T, cmd):
    v = run(cmd.format(P=P, T=T), P)
    assert v is not None and v.rel == "?", v


def test_aliased_code_link_into_project_is_refused_at_its_source(P, T):
    v = run(f"python3 -c \"from os import symlink as s; s('{P}/src', '{T}/l')\"", P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("cmd", [
    "python3 -c \"import os; os.symlink('{T}/a', '{T}/b')\"",
    "python3 -c \"import os; os.symlink('/usr/bin', '{T}/b')\"",
    "node -e \"require('fs').symlinkSync('{T}/a', '{T}/b')\"",
    "python3 -c \"import shutil; shutil.copytree('{T}/a', '{T}/b', symlinks=True)\"",
    "python3 -c \"import os; os.symlink('{P}/src', '.superlite/scratch/l')\"",
    'ln -s /usr/bin "{T}/l"',
    'ln -s "{T}/a" "{T}/b"',
])
def test_harmless_links_pass(P, T, cmd):
    assert run(cmd.format(P=P, T=T), P) is None
