"""#1413: run_tests -- ARGS reach a `maxapp remote` command inside its one quoted word; a command it cannot rewrite exits 2."""
import json
import shlex
import sys
from pathlib import Path

import pytest

from test_run_tests_env_remote_1405 import make_repo, rt, summary, words  # noqa: F401

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402

TWO = "def test_plain():\n    pass\n\n\ndef test_other():\n    pass\n"
PY = f"{sys.executable} -m pytest tests -q -p no:cacheprovider"


def test_remote_args_go_inside_the_quoted_word():
    assert run_tests.remote_args("maxapp remote --timeout 40 'uv run pytest tests -q'", ["-k", "name"]) == \
        ("maxapp remote --timeout 40 'uv run pytest tests -q -k name'", "")


def test_remote_args_leave_local_commands():
    assert run_tests.remote_args("uv run pytest tests", ["-k", "x"]) == ("uv run pytest tests -k x", "")


def test_remote_args_refuse_no_command_word():
    assert run_tests.remote_args("maxapp remote --timeout 40", ["-k", "x"]) == (
        "maxapp remote --timeout 40",
        "-- -k x cannot reach the maxapp remote command: it has no command word, so maxapp runs the .maxapp ci command; "
        "give test-cmd.json the form maxapp remote [options] '<command>' so run_tests puts them inside it (#1413)")


def test_remote_args_quote_values():
    new, why = run_tests.remote_args("maxapp remote 'pytest tests -q'", ["-k", "a and b"])
    assert why == "" and shlex.split(new)[-1] == "pytest tests -q -k 'a and b'"


def test_remote_args_before_an_inner_pipe():
    new, why = run_tests.remote_args("maxapp remote 'pytest tests -q | tee out.log'", ["-x"])
    assert why == "" and shlex.split(new) == ["maxapp", "remote", "pytest tests -q -x | tee out.log"]


def test_remote_args_keep_double_quoted_text():
    new, why = run_tests.remote_args('maxapp remote "pytest $DIR -q"', ["-x"])
    assert why == "" and new.startswith('maxapp remote "pytest $DIR -q"')
    assert shlex.split(new)[-1] == "pytest $DIR -q -x"


def test_remote_args_refuse_several_words():
    new, why = run_tests.remote_args("maxapp remote --timeout 40 pytest tests", ["-x"])
    assert new == "maxapp remote --timeout 40 pytest tests"
    assert "its command is 2 words, not one quoted word" in why


def repo_for(tmp_path, test):
    repo, log = make_repo(tmp_path, test)
    (repo / "tests" / "test_k.py").write_text(TWO, encoding="utf-8")
    return repo, log


def test_passthrough_reaches_one_remote_word(tmp_path):
    repo, log = repo_for(tmp_path, f"maxapp remote --timeout 40 '{PY}'")
    r = rt(repo, log, "--full", "--", "-k", "plain")
    assert r.returncode == 0, r.stdout + r.stderr
    assert summary(repo)["passed"] == 1
    got = words(log)
    assert got[-1].endswith(" -k plain") and "-k" not in got


def test_env_and_passthrough_share_the_word(tmp_path):
    repo, log = repo_for(tmp_path, f"maxapp remote --timeout 40 '{PY}'")
    r = rt(repo, log, "--full", "--env", "K=1", "--", "-k", "plain")
    assert r.returncode == 0, r.stdout + r.stderr
    last = words(log)[-1]
    assert last.startswith("K=1 ") and last.endswith(" -k plain")


def test_unknown_wrapper_shape_exits_2_and_runs_nothing(tmp_path):
    repo, log = repo_for(tmp_path, "maxapp remote --timeout 40")
    r = rt(repo, log, "--full", "--", "-k", "plain")
    assert r.returncode == 2, r.stdout + r.stderr
    assert not log.exists()
    assert "cannot reach the maxapp remote command" in summary(repo)["error"]


@pytest.mark.parametrize("command, local", [
    ("""maxapp remote 'cd app && '"pytest $DIR\"""", '"pytest $DIR"'),
    ("maxapp remote $TESTCMD", "$TESTCMD"),
])
def test_remote_args_keep_a_mixed_or_bare_word_expandable(command, local):
    new, why = run_tests.remote_args(command, ["-x"])
    assert why == "" and new.startswith(command) and local in new
    assert shlex.split(new)[-1] == shlex.split(command)[-1] + " -x"


def test_remote_args_reach_every_xcodebuild_segment():
    word = "xcodebuild test -scheme A && xcodebuild test -scheme B"
    new, why = run_tests.remote_args(f"maxapp remote '{word}'", ["-quiet"])
    assert why == "" and shlex.split(new) == ["maxapp", "remote", "xcodebuild test -scheme A -quiet && xcodebuild test -scheme B -quiet"]
