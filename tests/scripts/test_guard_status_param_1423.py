"""#1423: `$?` reads as digits like `$$`; a script-line word (#1503) gets the script hint."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_judge  # noqa: E402
from guard_judge import judge  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/briefs", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    return str(p)


def run(cmd, P):
    return judge(cmd, P, P, "active")


@pytest.mark.parametrize("cmd", [
    "echo x > /tmp/r.$?",
    'echo x > "/tmp/r.$?"',
    "echo x > .superlite/scratch/c.$?",
    'true; echo "rc=$?" >> .superlite/scratch/log',
    'python3 -c 1 > .superlite/scratch/a.txt 2> .superlite/scratch/b.txt; echo "exit $?" > .superlite/scratch/c.txt',
    "R=/tmp/r.$?; echo x > \"$R\"",
])
def test_status_param_outside_or_allowed_passes(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("cmd, rel", [
    ("echo x > src/c.$?", "src/c.00"),
    ('echo x > "src/$?.py"', "src/00.py"),
    ("n=x; echo y > src/a$?n", "src/a00n"),
])
def test_status_param_in_project_code_blocks(P, cmd, rel):
    v = run(cmd, P)
    assert v is not None and v.kind == "code" and v.rel == rel


def test_braced_status_param_stays_unknown(P):
    v = run("echo x > /tmp/r.${?}", P)
    assert v is not None and v.word == "/tmp/r.${?}"


def test_script_word_gets_the_script_hint():
    w = '? (from python3: script line 19: with open(os.path.join(cdir, "d.png"), "wb") as g:)'
    assert guard_judge.SCRIPT_WORD.match(w)
    assert guard_judge._hint(w) == guard_judge.SCRIPT_HINT
    assert "script line" in guard_judge.SCRIPT_HINT and "sys.argv" in guard_judge.SCRIPT_HINT


@pytest.mark.parametrize("word, hint", [
    ("? (from python3)", "UNRESOLVED_HINT"),
    ("? (from python3: subprocess argument 2 is not a string literal)", "SUBPROCESS_HINT"),
    ("? (from node: subprocess program is not a string literal)", "SUBPROCESS_HINT"),
    ("src/x.$X", "UNRESOLVED_HINT"),
])
def test_other_words_keep_their_hint(word, hint):
    assert not guard_judge.SCRIPT_WORD.match(word)
    assert guard_judge._hint(word) == getattr(guard_judge, hint)


def test_node_script_line_hint_does_not_promise_argv(P, tmp_path, monkeypatch, capsys):
    import json
    import io
    cmd = """node -e 'require("fs").writeFileSync(p, "x")'"""
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = guard_judge.main(["--mode", "active", "--project", P, "--sd", str(sd)])
    lines = capsys.readouterr().err.splitlines()
    assert code == 2
    assert lines[-2] == 'Unresolved word: ? (from node: script line 1: require("fs").writeFileSync(p, "x"))'
    assert lines[-3] == guard_judge.SCRIPT_HINT
    assert "In Python, sys.argv[N]" in guard_judge.SCRIPT_HINT
