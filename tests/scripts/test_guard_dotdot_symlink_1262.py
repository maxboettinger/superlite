"""#1262: a `..` after an existing link climbs from the link's target, as the kernel does; the guard judges the write there, and where `..` folds lexically too."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402

S = ".superlite/scratch"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src/sub", "docs/plans", S, ".superlite/o/u"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


@pytest.fixture
def T(tmp_path, P):
    t = (tmp_path / "t").resolve()
    for d in ("s", "a/b"):
        (t / d).mkdir(parents=True)
    os.symlink(P + "/src/sub", t / "s" / "e")  # outside, into the project
    os.symlink(t / "a" / "b", t / "s" / "f")  # outside, to outside
    os.symlink(P + "/src/sub", Path(P, S, "e"))  # scratch, into src
    os.symlink(t / "a" / "b", Path(P, S, "f"))  # scratch, to outside
    os.symlink(P + "/.superlite/o/u", Path(P, S, "g"))  # scratch, to another .superlite folder
    os.symlink(t / "a" / "b", Path(P, "src", "o"))  # src, to outside
    return str(t)


def run(cmd, P, T):
    return judge(cmd.format(P=P, T=T, S=S), P, P, "active")


@pytest.mark.parametrize("cmd, rel", [
    ("echo y > {T}/s/e/../x.py", "src/x.py"),
    ("cd {T}/s && echo y > e/../x.py", "src/x.py"),
    ("echo y > {S}/e/../x.py", "src/x.py"),
    ("echo y > {P}/{S}/e/../../a.py", "a.py"),
    ("cp /etc/hosts {T}/s/e/../x.py", "src/x.py"),
    ("echo y | tee {T}/s/e/../x.py", "src/x.py"),
])
def test_dotdot_after_an_existing_link_is_judged_at_the_link_target(P, T, cmd, rel):
    v = run(cmd, P, T)
    assert v is not None and v.rel == rel, v


def test_unknown_name_after_a_climb_through_a_link_is_judged_in_the_project(P, T):
    v = run("python3 -c \"import sys; n = sys.argv[1]; open(f'{T}/s/e/../{{n}}.py', 'w')\" x", P, T)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("cmd, rel", [
    ('ln -s "{P}/src/sub" {S}/l; echo y > {S}/l/../x.py', "src/x.py"),
    ('mkdir -p {S}/d; ln -s "{P}/src/sub" {S}/l; echo y > {S}/d/../l/../x.py', "src/x.py"),
    ('ln -s "{T}/s/e/../sub" {S}/l; echo y > {S}/l/x.py', "src/sub/x.py"),
    ('ln -s "{P}/src" {S}/g/../l; echo y > .superlite/o/l/a.py', "src/a.py"),
])
def test_dotdot_through_a_link_made_in_this_call_is_judged_at_its_source(P, T, cmd, rel):
    v = run(cmd, P, T)
    assert v is not None and v.rel == rel, v


def test_outside_link_whose_source_climbs_into_the_project_is_refused(P, T):
    assert run('ln -s "{T}/s/e/../a.py" {T}/l2', P, T) is not None


def test_link_destination_that_is_a_folder_only_for_the_kernel_keeps_both_readings(P, T):
    Path(P, ".superlite", "o", "d").mkdir()  # where the kernel lands; {S}/d, the lexical place, does not exist
    v = run('ln -s "{P}/src" {S}/g/../d; echo y > {S}/d/a.py', P, T)
    assert v is not None and v.rel == "src/a.py", v


@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root reads every folder")
def test_dotdot_after_an_unreadable_folder_is_unknown(P, T):
    locked = Path(T, "locked")
    (locked / "e").mkdir(parents=True)
    locked.chmod(0)
    try:
        v = run("echo y > {T}/locked/e/../x.py", P, T)
    finally:
        locked.chmod(0o755)
    assert v is not None and v.rel == "?", v


def test_dotdot_after_a_link_loop_is_unknown(P, T):
    os.symlink(T + "/loop", T + "/loop")
    v = run("echo y > {T}/loop/../x.py", P, T)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd", [
    "echo y > {T}/s/f/../x.txt",
    "echo y > {S}/f/../x.txt",
    "echo y > {T}/s/missing/../x.txt",
    "mkdir -p {S}/d; echo y > {S}/d/../x.txt",
    'ln -s "{T}/a" {S}/l; echo y > {S}/l/../m.txt',
])
def test_harmless_dotdot_forms_pass(P, T, cmd):
    assert run(cmd, P, T) is None


def test_lexical_place_of_a_climb_is_still_judged(P, T):
    v = run("echo y > src/o/../x.txt", P, T)
    assert v is not None and v.rel == "src/x.txt", v


@pytest.fixture
def R(P):
    """P as a git repo with tracked src/a.py, an ignored build/ and a run plan, so housekeeping can pass a target."""
    p = Path(P)
    (p / "build" / "sub").mkdir(parents=True)
    (p / ".gitignore").write_text("build/\n")
    git = ["git", "-C", P, "-c", "user.email=t@t", "-c", "user.name=t"]
    for args in (["init", "-q"], ["add", "src/a.py", ".gitignore"], ["commit", "-qm", "i"]):
        subprocess.run(git + args, check=True, capture_output=True)
    os.symlink(P + "/build/sub", p / "src" / "i")  # src, into the ignored folder
    os.symlink(P + "/build/sub", p / S / "h")  # scratch, into the ignored folder
    os.symlink(P + "/.superlite/o/u", p / S / "g")  # scratch, to another .superlite folder
    (p / ".superlite" / "sd").mkdir()
    (p / "plan.md").write_text("# P\n\n### T1 x\n**Owns:** docs/owned.py\n")
    (p / ".superlite" / "sd" / "stable.json").write_text(json.dumps({"plan": P + "/plan.md"}))
    return P


def run_hk(cmd, R):
    return judge(cmd.format(P=R, S=S), R, R, "active", [R + "/.superlite/sd"])


@pytest.mark.parametrize("cmd", [
    "echo y > src/i/../a.py",
    "cp /etc/hosts src/i/../a.py",
    "rm src/i/../a.py",
    "ln -s {P}/src {S}/k; echo y > {S}/h/../k/a.py",
])
def test_housekeeping_of_one_place_does_not_pass_the_other(R, cmd):
    v = run_hk(cmd, R)
    assert v is not None and v.rel == "src/a.py", v


def test_housekeeping_passes_when_both_places_pass(R):
    assert run_hk("echo y > src/i/../gen.txt", R) is not None  # src/gen.txt is not git-ignored
    Path(R, ".gitignore").write_text("build/\ngen.txt\n")
    subprocess.run(["git", "-C", R, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "j"], check=True, capture_output=True)
    assert run_hk("echo y > src/i/../gen.txt", R) is None


def test_kernel_key_of_a_later_link_does_not_replace_an_earlier_one(R):
    assert run_hk("ln -s {P}/src .superlite/o/l; ln -s /tmp/zz {S}/g/../l; echo y > .superlite/o/l/a.py", R) is not None


def test_copy_of_a_link_made_in_this_call_named_after_a_climb_is_a_link(P, T):
    v = run('ln -s "{P}/src" .superlite/o/l; cp -P {S}/g/../l {S}/c; echo y > {S}/c/a.py', P, T)
    assert v is not None and v.rel == "?", v


def test_script_written_after_a_climb_through_a_link_drops_the_recorded_text(P, T):
    cmd = "cat > .superlite/o/x.sh <<'EOF'\necho hi\nEOF\necho 'echo y > src/a.py' > {S}/g/../x.sh\nbash .superlite/o/x.sh"
    assert run(cmd, P, T) != run(cmd.replace("{S}/g/../x.sh", "{S}/other.sh"), P, T)


def test_copy_of_a_tree_holding_a_link_named_after_a_climb_drops_recorded_texts(P, T):
    os.makedirs(P + "/.superlite/o/tree")
    os.symlink(P + "/src", P + "/.superlite/o/tree/in")
    cmd = "cat > {S}/x.sh <<'EOF'\necho hi\nEOF\ncp -R %s {S}/c\nbash {S}/x.sh"
    assert run(cmd % "{S}/g/../tree", P, T) == run(cmd % ".superlite/o/tree", P, T)


def test_link_source_with_a_climb_is_still_judged_as_its_lexical_folder(R):
    # lexically the source is src, so src/i is a folder and the name `..` lands inside it, which is src; the kernel stays below build/
    assert run_hk("ln -sfn {P}/src/i/.. .superlite/o/l/k/k/i", R) is not None
