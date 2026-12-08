"""#1503: a redirect may name a brief or scratch file by a variable file name; the guard names the accepted shape for a subprocess or eval it cannot read."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_judge  # noqa: E402
import guard_tools  # noqa: E402
from guard_judge import main  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/briefs", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    return str(p)


def _main(P, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = main(["--mode", "active", "--project", P, "--sd", P + "/.superlite"])
    return code, capsys.readouterr().err


def _no_guard_error(P):  # main exits 0 after an internal error too; a pass must not come from one
    log = Path(P) / ".superlite" / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows


@pytest.mark.parametrize("cmd", [
    "for t in $(ls x); do printf x > .superlite/briefs/$t.md; done",  # test_loop_redirect_passes
    "for t in $(ls x); do cat > .superlite/briefs/$t.md <<'E'\nhi\nE\ndone",  # test_heredoc_loop_passes
    'printf x > ".superlite/briefs/fix-sweep-$slug.md"',  # test_quoted_slug_passes
    "printf x > .superlite/briefs/snip-$t-${k}.md",  # test_two_vars_passes
    "printf x > .superlite/scratch/$n.py",  # test_scratch_name_passes
    "cat > .superlite/scratch/mk.sh <<'E'\nfor t in \"$@\"; do printf x > .superlite/briefs/$t.md; done\nE\nbash .superlite/scratch/mk.sh a b",  # test_script_run_passes
], ids=["loop_redirect", "heredoc_loop", "quoted_slug", "two_vars", "scratch_name", "script_run"])
def test_variable_brief_name_passes(P, monkeypatch, capsys, cmd):
    code, err = _main(P, monkeypatch, capsys, cmd)
    assert code == 0, err
    _no_guard_error(P)


def test_absolute_state_folder_passes(P, monkeypatch, capsys):
    code, err = _main(P, monkeypatch, capsys, f"printf x > {P}/.superlite/briefs/$t.md")
    assert code == 0, err
    _no_guard_error(P)


def test_dir_var_blocks(P, monkeypatch, capsys):  # pins the block this pass keeps: a variable folder stays unknown
    cmd = "printf x > .superlite/briefs/$d/x.md"
    code, err = _main(P, monkeypatch, capsys, cmd)
    assert code == 2
    assert err.splitlines()[-2:] == ["Unresolved word: .superlite/briefs/$d/x.md", "Blocked command: " + cmd]


def test_protected_mention_still_blocks(P, monkeypatch, capsys):
    code, err = _main(P, monkeypatch, capsys, "printf x > .superlite/briefs/$t.md; cat .superlite/orchestrator.json")
    assert code == 2
    assert any(x.startswith("Why protected: the command names a protected file") for x in err.splitlines())


def test_other_folder_blocks(P, monkeypatch, capsys):
    cmd = "printf x > .superlite/other/$s.md"
    code, err = _main(P, monkeypatch, capsys, cmd)
    assert code == 2
    assert err.splitlines()[-2:] == ["Unresolved word: .superlite/other/$s.md", "Blocked command: " + cmd]


@pytest.mark.parametrize("cmd", [
    "printf x > .superlite/$d/x.md",  # test_state_var_blocks
    "printf x > .superlite/briefs/$(cat n).md",  # test_subst_name_blocks
    "printf x > .superlite/briefs/../../src/$t.py",  # test_literal_dotdot_blocks
    "tee .superlite/briefs/$t.md < /dev/null",  # test_tee_blocks
    "printf x > src/$t.py",  # test_src_var_blocks
], ids=["state_var", "subst_name", "literal_dotdot", "tee", "src_var"])
def test_unknown_target_blocks(P, monkeypatch, capsys, cmd):
    code, _ = _main(P, monkeypatch, capsys, cmd)
    assert code == 2


def test_subprocess_program_hint(P, monkeypatch, capsys):
    cmd = ("cat > .superlite/scratch/mk.py <<'E'\nimport subprocess, sys\nbase = ['/x/sl', 'fleet']\n"
           "for t in sys.argv[1:]:\n    subprocess.run(base + ['spawn', '--brief', t])\nE\n"
           "python3 .superlite/scratch/mk.py a")
    code, err = _main(P, monkeypatch, capsys, cmd)
    lines = err.splitlines()
    assert code == 2
    assert guard_judge.SUBPROCESS_HINT in lines and guard_judge.UNRESOLVED_HINT not in lines


def test_subprocess_argument_hint(P, monkeypatch, capsys):
    cmd = ("cat > .superlite/scratch/mk.py <<'E'\nimport subprocess, sys\nextra = []\n"
           "for p in sys.argv[1:]:\n    extra += ['--also', p]\nsubprocess.run(['/x/sl', 'findings', 'route'] + extra)\nE\n"
           "python3 .superlite/scratch/mk.py a")
    code, err = _main(P, monkeypatch, capsys, cmd)
    assert code == 2
    assert guard_judge.SUBPROCESS_HINT in err.splitlines()


def test_subprocess_hint_names_accepted_shapes():  # the hint names every shape the guard reads, and claims no blanket pass for name arguments
    hint = guard_judge.SUBPROCESS_HINT
    assert "a list name bound once to a literal list counts too" in hint
    assert "every argument that names code or a write target" in hint
    assert "is fine" not in hint


def test_eval_hint_names_shape(P, monkeypatch, capsys):
    code, err = _main(P, monkeypatch, capsys, "ALSO=$(ls x); eval sl findings route $ALSO")
    assert code == 2
    assert guard_judge.EVAL_HINT in err.splitlines()
    assert "one `--also PATH` per path" in guard_judge.EVAL_HINT


@pytest.mark.parametrize("cmd", [
    'SL=/x/sl; for f in $(ls x); do $SL findings route --also "$f"; done',
    "cat > .superlite/scratch/mk.py <<'E'\nimport subprocess, sys\nSL = '/x/sl'\n"
    "for p in sys.argv[1:]:\n    subprocess.run([SL, 'fleet', 'spawn', '--brief', p])\nE\npython3 .superlite/scratch/mk.py a",
], ids=["shell_loop", "py_list"])
def test_pins_that_pass(P, monkeypatch, capsys, cmd):
    code, err = _main(P, monkeypatch, capsys, cmd)
    assert code == 0, err
    _no_guard_error(P)


def test_variable_name_write_changes_folder_script(P, monkeypatch, capsys):  # a `?` name written into the folder may be the script, so its disk text is stale (B464)
    (Path(P) / ".superlite/scratch/x.sh").write_text("echo hi\n")
    code, err = _main(P, monkeypatch, capsys, "printf 'rm -rf src' > .superlite/scratch/$n.sh; bash .superlite/scratch/x.sh")
    lines = err.splitlines()
    assert code == 2
    assert guard_judge.CHANGED_HINT in lines
    assert "Unresolved word: .superlite/scratch/x.sh" + guard_judge.CHANGED in lines


def test_eval_capture_keeps_also_hint(P, monkeypatch, capsys):  # the capture hint wins, but the `--also PATH` sentence stays
    code, err = _main(P, monkeypatch, capsys, "ALSO=$(sl findings route x --plan .superlite); eval sl findings route $ALSO")
    assert code == 2
    assert guard_tools.ROUTE_CAPTURE_HINT in err
    assert "For several paths, write one `--also PATH` per path in the command." in err
