"""#1277: a script run through `..` after a link is judged where the kernel runs it and where `..` folds lexically."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402

S = ".superlite/scratch"
BAD = "echo y > src/a.py\n"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", S + "/d", ".superlite/o/u", ".superlite/o/bin", "venv/bin"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    (p / ".superlite/o/x.sh").write_text(BAD)
    (p / ".superlite/o/x.py").write_text("open('src/a.py', 'w').write('y')\n")
    (p / ".superlite/o/up.sh").write_text("echo y > ../../src/a.py\n")
    (p / ".superlite/o/h.sh").write_text("echo hi\n")
    (p / ".superlite/o/bad.sh").write_text("echo hi\n")
    (p / S / "bad.sh").write_text(BAD)
    (p / ".superlite/o/bin/activate").write_text(BAD)
    (p / "venv/bin/activate").write_text(BAD)
    os.symlink(p / ".superlite/o/u", p / S / "g")
    return str(p)


def run(cmd, P):
    return judge(cmd.format(P=P, S=S), P, P, "active")


SH = "cat > {S}/x.sh <<'EOF'\necho hi\nEOF\n"
PY = "cat > {S}/x.py <<'EOF'\nprint(1)\nEOF\n"


@pytest.mark.parametrize("cmd", [
    SH + "bash {S}/g/../x.sh",
    SH + "sh {S}/g/../x.sh",
    SH + "zsh {S}/g/../x.sh",
    SH + "source {S}/g/../x.sh",
    SH + ". {S}/g/../x.sh",
    SH + "{S}/g/../x.sh",
    SH + "bash \"{P}/{S}/g/../x.sh\"",
    "cat > {S}/up.sh <<'EOF'\necho hi\nEOF\ncd {S} && bash g/../up.sh",
    PY + "python3 {S}/g/../x.py",
    "bash {S}/g/../bad.sh",
])
def test_script_run_through_a_link_and_dotdot_is_judged_at_both_places(P, cmd):
    v = run(cmd, P)
    assert v is not None and v.rel.startswith("src"), v


def test_activate_through_dotdot_is_judged(P):
    v = run(". {S}/g/../bin/activate", P)
    assert v is not None and v.rel.startswith("src"), v


def test_text_written_through_a_link_and_dotdot_is_not_the_lexical_files_text(P):
    v = run("cat > {S}/g/../bad.sh <<'EOF'\necho hi\nEOF\nbash {S}/bad.sh", P)
    assert v is not None, v


def test_link_made_in_the_call_before_dotdot_is_unknown(P):
    v = run(SH + "ln -s ../o/u {S}/h; bash {S}/h/../x.sh", P)
    assert v is not None, v


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every folder")
def test_unreadable_folder_before_dotdot_is_unknown(P):
    locked = Path(P) / S / "locked"
    (locked / "in").mkdir(parents=True)
    locked.chmod(0)
    try:
        v = run(SH + "bash {S}/locked/in/../../x.sh", P)
    finally:
        locked.chmod(0o755)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd", [
    SH + "bash {S}/x.sh",
    SH + "bash {S}/d/../x.sh",
    "cat > {S}/h.sh <<'EOF'\necho hi\nEOF\nbash {S}/g/../h.sh",
    ". venv/bin/activate",
])
def test_runs_without_a_different_kernel_place_pass(P, cmd):
    assert run(cmd, P) is None


OKDOC = "<<'EOF'\necho hi\nEOF\n"


def test_cat_append_through_dotdot_does_not_take_the_lexical_files_text(P):
    cmd = "cat > {S}/x.sh " + OKDOC + "cat > {S}/ok.sh " + OKDOC + "cat {S}/ok.sh >> {S}/g/../x.sh; bash .superlite/o/x.sh"
    assert run(cmd, P) is not None


@pytest.mark.parametrize("copy", ["cat {S}/g/../x.sh > {S}/run.sh", "cp {S}/g/../x.sh {S}/run.sh"])
def test_text_copied_through_dotdot_is_the_kernel_files_text(P, copy):
    v = run("cat > {S}/x.sh " + OKDOC + copy + "; bash {S}/run.sh", P)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("write", [
    "cat > {S}/g/../h.sh <<'EOF'\necho y > src/a.py\nEOF\n",
    "printf x > {S}/g/../h.sh; ",
])
def test_write_through_dotdot_counts_for_a_plain_run_in_a_linked_project(P, tmp_path, write):
    link = str(tmp_path / "lp")
    os.symlink(P, link)
    assert run(write + "bash .superlite/o/h.sh", link) is not None


def test_link_made_in_the_call_before_dotdot_still_judges_the_lexical_place_idle(P):
    (Path(P) / S / "x.sh").write_text("echo y > .superlite/orchestrator.json\n")
    v = judge("ln -s ../o/u {S}/h; bash {S}/h/../x.sh".format(S=S), P, P, "idle")
    assert v is not None and v.rel.endswith("orchestrator.json"), v
