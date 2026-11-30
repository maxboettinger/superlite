"""#1242: a write at or below a link the same call made is judged at the link's source too."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402

S = ".superlite/scratch"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", S):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


@pytest.fixture
def T(tmp_path):
    t = (tmp_path / "t").resolve()
    (t / "a").mkdir(parents=True)
    return str(t)


def run(cmd, P):
    return judge(cmd, P, P, "active")


@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l; echo y > {S}/l/a.py',
    'ln -s "$CLAUDE_PROJECT_DIR/src" {S}/l && echo y > "{P}/{S}/l/a.py"',
    'ln -sfn "{P}/src" {S}/l; cp /etc/hosts {S}/l/a.py',
    'mkdir -p {S}/d; ln -s "{P}/src" {S}/d; echo y > {S}/d/src/a.py',
    'ln -s "{P}/src" "{P}/docs" {S}/; echo y > {S}/src/a.py',
    'cp -rs "{P}/src" {S}/c; echo y > {S}/c/a.py',
    'ln -s "{P}/src" {S}/a; ln -s "{P}/{S}/a" {S}/b; echo y > {S}/b/a.py',
    'cd {S} && ln -s ../../src l && echo y > l/a.py',
    'ln "{P}/src/a.py" {S}/h; echo y > {S}/h',
    'for i in 1 2; do echo y > {S}/l/a.py; ln -s "{P}/src" {S}/l; done',
    'while true; do echo y > {S}/l/a.py; ln -s "{P}/src" {S}/l; done',
    "python3 -c \"import os; os.symlink('{P}/src', '{S}/l')\"; echo y > {S}/l/a.py",
    "python3 -c \"import os; os.symlink('{P}/src', '{S}/l'); open('{S}/l/a.py', 'w')\"",
    "ln -s \"{P}/src\" {S}/l; python3 -c \"open('{S}/l/a.py', 'w')\"",
])
def test_write_through_a_link_made_in_this_call_is_judged_at_its_source(P, cmd):
    v = run(cmd.format(P=P, S=S), P)
    assert v is not None and v.rel.startswith("src"), v


def test_write_below_a_link_with_unknown_source_is_unknown(P):
    v = run(f'ln -s "$x" {S}/l; echo y > {S}/l/a.py', P)
    assert v is not None and v.rel == "?", v


def test_long_link_chain_is_unknown(P):
    hops = "; ".join(f'ln -s "{P}/{S}/l{i}" {S}/l{i + 1}' for i in range(9))
    v = run(f'ln -s "{P}/docs" {S}/l0; {hops}; echo y > {S}/l9/x.md', P)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l',
    'ln -s "{P}/src" {S}/l; ln -sfn "{T}/a" {S}/l',
    'ln -s "{P}/src" {S}/l; rm {S}/l',
    'ln -s "{T}/a" {S}/l; echo y > {S}/l/x.py',
    'ln -s /tmp {S}/t; echo y > {S}/t/b378-x.txt',
    'ln -s "{P}/src" {S}/l; echo y > {S}/m.txt',
    'ln -s "{P}/src" {S}/l; cat {S}/l/a.py',
    'echo y > {S}/l/a.py; ln -s "{P}/src" {S}/m',
    'ln -s "{P}/docs" {S}/a; ln -s "{P}/{S}/a" {S}/b; echo y > {S}/b/x.md',
    "python3 -c \"import os; os.symlink('{T}/a', '{S}/l')\"; echo y > {S}/l/x.py",
])
def test_harmless_link_forms_pass(P, T, cmd):
    assert run(cmd.format(P=P, T=T, S=S), P) is None


@pytest.mark.parametrize("cmd", [
    'ln -s -t {S} "{P}/src"; echo y > {S}/src/a.py',
    'ln -s -t {S} "{P}/src" "{P}/docs"; echo y > {S}/src/a.py',
    'cd "$x"; ln -s "{P}/src" {S}/l; echo y > {S}/l/a.py',
    'cd "$x"; ln -s "{P}/src" {P}/{S}/l; echo y > {S}/l/a.py',
    'ln -s "{P}/src" {S}/l; bash -c "echo y > {S}/l/a.py"',
    'ln -s "{P}/src" {S}/l; eval "echo y > {S}/l/a.py"',
    'ln -s "{P}/src" {S}/l; echo $(echo y > {S}/l/a.py)',
    'ln -s "{P}/src" {S}/l; python3 - <<EOF\nopen("{S}/l/a.py", "w")\nEOF',
])
def test_target_folder_unknown_directory_and_nested_judges_see_the_link(P, cmd):
    assert run(cmd.format(P=P, S=S), P) is not None


@pytest.mark.parametrize("cmd", [
    'ln -s -t {S} "{T}/a"; echo y > {S}/a/x.py',
    'cd "$x"; ln -s "{T}/a" {S}/l; echo y > {S}/l/x.py',
])
def test_target_folder_and_unknown_directory_harmless_twins_pass(P, T, cmd):
    assert run(cmd.format(P=P, T=T, S=S), P) is None


@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l; cp -a {S}/l {S}/m; echo y > {S}/m/a.py',
    'ln -s "{P}/src" {S}/l; cp -P {S}/l {S}/m; echo y > {S}/m/a.py',
    'ln -s "{P}/src" {S}/l; cp -r {S}/l {S}/m; echo y > {S}/m/a.py',
    'ln -s "{P}/src" {S}/l; rsync -a {S}/l {S}/m; echo y > {S}/m/a.py',
])
def test_link_keeping_copy_of_a_link_made_in_this_call_is_unknown(P, cmd):
    v = run(cmd.format(P=P, S=S), P)
    assert v is not None and v.rel == "?", v


def test_copy_of_a_plain_file_with_no_link_made_passes(P):
    (Path(P) / S / "x.txt").write_text("x\n")
    assert run(f"cp -a {S}/x.txt {S}/y.txt; echo y > {S}/y.txt", P) is None


@pytest.mark.parametrize("cmd", [
    'cp "$f" /tmp/b378w; echo y > /tmp/b378w/x',
    'cp -r "$d" /tmp/b378w; echo y > /tmp/b378w/x',
    'cp -a "$d" .superlite/scratch/w; echo y > .superlite/scratch/w/n.txt',
    "python3 -c \"import subprocess, sys; subprocess.run(['cp', sys.argv[1], '/tmp/b378w']); open('/tmp/b378w/x', 'w')\"",
])
def test_copy_with_an_unknown_word_and_one_other_operand_makes_no_alias(P, cmd):
    assert run(cmd, P) is None


def test_known_operand_beside_an_unknown_possible_link_option_stays_an_alias(P):
    v = run(f'cp "$f" "{P}/src/a.py" {S}/; echo y > {S}/a.py', P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("code", [
    "import os, sys; os.symlink('a', sys.argv[1])",
    "import os, sys; os.symlink(sys.argv[1], '.superlite/scratch/l')",
])
def test_code_link_with_an_unknown_end_names_the_unknown_word(P, code):
    v = run(f'python3 -c "{code}"', P)
    assert v is not None and v.word.startswith("? (from python3"), v


@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l; rm -rf {S}/l/',
    'ln -s "{P}/src" {S}/l; rm -rf {S}/l/.',
    'ln -s "{P}/src" {S}/l; rmdir {S}/l/',
])
def test_remove_of_a_link_with_a_trailing_slash_is_judged_at_its_source(P, cmd):
    v = run(cmd.format(P=P, S=S), P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("cmd", [
    'ln -s "{P}/src" {S}/l; mkdir {S}/m; tar -cf - -C {S} l | tar -xf - -C {S}/m; echo y > {S}/m/l/a.py',
    'ln -s "{P}/src" {S}/l; mkdir {S}/m; tar -cf - -C {S} l | bsdtar -xf - -C {S}/m; echo y > {S}/m/l/a.py',
    'ln -s "{P}/src" {S}/l; mkdir {S}/m; tar -cf {S}/x.tar -C {S} l; tar -xf {S}/x.tar -C {S}/m; echo y > {S}/m/l/a.py',
])
def test_tar_copy_of_a_link_made_in_this_call_is_unknown_below_the_copy(P, cmd):
    v = run(cmd.format(P=P, S=S), P)
    assert v is not None and v.rel == "?", v


def test_tar_extract_with_no_link_made_passes(P):
    (Path(P) / S / "x.txt").write_text("x\n")
    assert run(f"mkdir {S}/m; tar -cf - -C {S} x.txt | tar -xf - -C {S}/m; echo y > {S}/m/x.txt", P) is None
