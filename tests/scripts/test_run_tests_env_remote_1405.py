"""#1405: run_tests --env reaches a `maxapp remote` test command as a prefix of its quoted remote command; one it cannot reach exits 2; a local command keeps today's behaviour."""
import json
import os
import shlex
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402
from _fixtures import DISK_FREE  # noqa: E402

PYTEST = f"{sys.executable} -m pytest tests -q -rs --no-fold-skipped -p no:cacheprovider"
NEEDS_K = '''import os

import pytest


@pytest.mark.skipif(os.environ.get("FAKE_K") != "v 1", reason="needs FAKE_K")
def test_needs_k():
    pass


def test_plain():
    pass
'''
FAKE_MAXAPP = '''#!/bin/sh
# a fake `maxapp remote`: logs its words, then runs its last word without FAKE_K, as a remote host would
for w in "$@"; do printf '%s\\n' "$w" >> "$FAKE_LOG"; done
[ "$1" = remote ] || exit 9
for w in "$@"; do last="$w"; done
exec env -u FAKE_K sh -c "$last"
'''
FULL = {"mode": "full", "started": 1763560000.5, "passed": 1, "failed": 0, "skipped": 1, "skipped_tests": ["tests/test_k.py::test_needs_k"]}


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    r = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def make_repo(tmp_path, test):
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (repo / "tests" / "test_k.py").write_text(NEEDS_K, encoding="utf-8")
    sd = repo / ".superlite"
    sd.mkdir()
    cmd = {"language": "python", "test": test, "test_file": f"{sys.executable} -m pytest {{files}} -q -p no:cacheprovider -o junit_family=xunit1 --junitxml={{junit}}", "junit": "{junit}", "lock": False}
    (sd / "test-cmd.json").write_text(json.dumps(cmd), encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "maxapp"
    fake.write_text(FAKE_MAXAPP, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return repo, tmp_path / "maxapp.log"


def with_base_run(repo):
    sd = repo / ".superlite"
    base = git(repo, "rev-parse", "HEAD")
    (sd / "checkpoints.json").write_text(json.dumps({"base": base, "entries": []}), encoding="utf-8")
    (repo / "README.md").write_text("change\n", encoding="utf-8")
    git(repo, "add", "README.md")
    git(repo, "commit", "-q", "-m", "change")
    (sd / "test-summary-full.json").write_text(json.dumps(FULL), encoding="utf-8")


def rt(repo, log, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "FAKE_K")}
    env.update(DISK_FREE)
    env["SUPERLITE_SHIP_TOOL"] = "maxapp"
    env["PATH"] = f"{log.parent / 'bin'}{os.pathsep}{env.get('PATH', '')}"
    env["FAKE_LOG"] = str(log)
    return subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), *args], cwd=repo, capture_output=True, text=True, timeout=180, env=env)


def summary(repo, name="test-summary.json"):
    return json.loads((repo / ".superlite" / name).read_text(encoding="utf-8"))


def words(log):
    return log.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("command, env, expected", [
    ("maxapp remote --timeout 40 'uv run pytest tests -q'", {"SUPERLITE_REAL": "1"}, "maxapp remote --timeout 40 'SUPERLITE_REAL=1 uv run pytest tests -q'"),
    ("maxapp remote --timeout 40 'cd sub && pytest -q'", {"K": "1"}, "maxapp remote --timeout 40 'export K=1; cd sub && pytest -q'"),
    ("maxapp remote '! pytest'", {"K": "1"}, "maxapp remote 'export K=1; ! pytest'"),
    ("maxapp remote 'pytest a\npytest b'", {"K": "1"}, "maxapp remote 'export K=1; pytest a\npytest b'"),
    ('maxapp remote "pytest $HOME"', {"K": "1"}, "maxapp remote 'K=1 '\"pytest $HOME\""),
    ("maxapp remote pytest", {"K": "1"}, "maxapp remote 'K=1 'pytest"),
    ("X=1 maxapp remote --host mini --no-cache --fetch r.xml -- 'pytest -q'", {"K": "1", "L": "2"}, "X=1 maxapp remote --host mini --no-cache --fetch r.xml -- 'K=1 L=2 pytest -q'"),
])
def test_remote_env_rewrites_the_command_word(command, env, expected):
    assert run_tests.remote_env(command, env) == (expected, "")


def test_remote_env_quotes_values():
    out, why = run_tests.remote_env("maxapp remote --timeout 40 'pytest'", {"A": "x y", "B": "it's"})
    assert why == ""
    word = shlex.split(out)[-1]
    assert word == "A='x y' B='it'\"'\"'s' pytest"
    shown = subprocess.run(["sh", "-c", word.replace(" pytest", " env")], capture_output=True, text=True).stdout.splitlines()
    assert "A=x y" in shown and "B=it's" in shown


def test_remote_env_refuses_no_command_word():
    command = "maxapp remote --timeout 40"
    assert run_tests.remote_env(command, {"SUPERLITE_REAL": "1"}) == (command, (
        "--env SUPERLITE_REAL cannot reach the maxapp remote command: it has no command word, so maxapp runs the .maxapp ci command; "
        "give test-cmd.json the form maxapp remote [options] '<command>' so run_tests prefixes SUPERLITE_REAL=1 to it, "
        "or run maxapp remote [options] 'SUPERLITE_REAL=1 <command>' yourself (#1405)"))


def test_remote_env_refuses_several_words():
    out, why = run_tests.remote_env("maxapp remote --timeout 40 uv run pytest", {"A": "1", "B": "x y"})
    assert out == "maxapp remote --timeout 40 uv run pytest"
    assert why.startswith("--env A, B cannot reach the maxapp remote command: its command is 3 words, not one quoted word; ")
    assert "so run_tests prefixes A=1 B='x y' to it" in why


def test_remote_env_leaves_local_commands():
    assert run_tests.remote_env("uv run pytest", {"K": "1"}) == ("uv run pytest", "")
    assert run_tests.remote_env("cd x && maxapp remote 'pytest'", {"K": "1"}) == ("cd x && maxapp remote 'pytest'", "")
    assert run_tests.remote_env("maxapp remote 'pytest'", {}) == ("maxapp remote 'pytest'", "")


def test_full_run_env_reaches_the_remote_command(tmp_path):
    repo, log = make_repo(tmp_path, f"maxapp remote --timeout 40 '{PYTEST}'")
    r = rt(repo, log, "--full", "--env", "FAKE_K=v 1")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary(repo)
    assert (s["passed"], s["skipped"]) == (2, 0)
    assert words(log) == ["remote", "--timeout", "40", f"FAKE_K='v 1' {PYTEST}"]
    assert "run_tests: --env FAKE_K goes into the maxapp remote command as a prefix (#1405)" in r.stderr


def test_full_run_without_env_skips_on_the_remote_host(tmp_path):
    repo, log = make_repo(tmp_path, f"maxapp remote --timeout 40 '{PYTEST}'")
    r = rt(repo, log, "--full")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary(repo)
    assert (s["passed"], s["skipped"]) == (1, 1)
    assert words(log) == ["remote", "--timeout", "40", PYTEST]
    assert "goes into the maxapp remote command" not in r.stderr


def test_remote_command_without_a_word_exits_2_and_runs_nothing(tmp_path):
    repo, log = make_repo(tmp_path, "maxapp remote --timeout 40")
    r = rt(repo, log, "--full", "--env", "FAKE_K=1")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "run_tests: --env FAKE_K cannot reach the maxapp remote command: it has no command word" in r.stderr
    assert "or run maxapp remote [options] 'FAKE_K=1 <command>' yourself (#1405)" in r.stderr
    assert not log.exists()


def test_local_command_keeps_the_env_and_its_text(tmp_path):
    repo, log = make_repo(tmp_path, PYTEST)
    r = rt(repo, log, "--full", "--env", "FAKE_K=v 1")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary(repo)
    assert (s["passed"], s["skipped"]) == (2, 0)
    assert "maxapp remote" not in r.stderr
    assert not log.exists()


def test_base_skips_passes_env_to_the_remote_rerun(tmp_path):
    repo, log = make_repo(tmp_path, f"maxapp remote --timeout 40 '{PYTEST}'")
    with_base_run(repo)
    r = rt(repo, log, "--base-skips", "--env", "FAKE_K=v 1")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary(repo, "test-summary-base.json")
    assert s["host"] == "remote"
    assert s["skipped_tests"] == []
    assert words(log)[-1].startswith("FAKE_K='v 1' ")


def test_base_skips_passes_env_to_a_local_base_run(tmp_path):
    repo, log = make_repo(tmp_path, PYTEST)
    with_base_run(repo)
    r = rt(repo, log, "--base-skips")
    assert r.returncode == 0, r.stdout + r.stderr
    assert summary(repo, "test-summary-base.json")["skipped_tests"] == ["tests/test_k.py::test_needs_k"]
    r = rt(repo, log, "--base-skips", "--env", "FAKE_K=v 1")
    assert r.returncode == 0, r.stdout + r.stderr
    s = summary(repo, "test-summary-base.json")
    assert s["host"] == "local"
    assert s["skipped_tests"] == []
    assert not log.exists()


def test_full_run_with_env_takes_no_stamp_hit(tmp_path, monkeypatch):
    repo, _log = make_repo(tmp_path, PYTEST)
    calls = []

    def hit(a, spec, label):
        calls.append(label)
        return 7

    monkeypatch.setattr(run_tests, "stamp_hit", hit)
    for key in [k for k in os.environ if k.startswith("SUPERLITE_") or k == "FAKE_K"]:
        monkeypatch.delenv(key)
    for k, v in DISK_FREE.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(repo)
    assert run_tests.main(["--full"]) == 7
    assert calls == ["full"]
    assert run_tests.main(["--full", "--env", "FAKE_K=v 1"]) == 0
    assert calls == ["full"]
    s = summary(repo)
    assert (s["passed"], s["skipped"]) == (2, 0)


def test_docs_name_the_remote_prefix():
    doc = " ".join(run_tests.__doc__.split())
    assert "`--env K=V` also reaches a `maxapp remote` test command (test, test_file, the --base-skips rerun)" in doc
    assert "takes no maxapp test stamp, and `--base-skips` passes `--env` to its base run (#1405)" in doc
    shown = subprocess.run([sys.executable, str(SCRIPTS / "run_tests.py"), "--help"], capture_output=True, text=True).stdout
    assert "a ship tool remote command gets it as a prefix of its quoted remote command" in " ".join(shown.split())


@pytest.mark.parametrize("word", ["echo $K", "echo ${K}", 'echo "${K:-x}"', "echo ${#K}"])
def test_remote_env_exports_before_a_command_that_expands_the_key(word):
    out, why = run_tests.remote_env(f"maxapp remote {shlex.quote(word)}", {"K": "1"})
    assert why == ""
    assert shlex.split(out)[-1] == f"export K=1; {word}"


def test_remote_env_keeps_the_prefix_for_another_variable():
    assert run_tests.remote_env("maxapp remote 'echo $KEY'", {"K": "1"}) == ("maxapp remote 'K=1 echo $KEY'", "")


@pytest.mark.parametrize("mode", ["--full", "--base-skips"])
def test_remote_env_value_is_not_path_rewritten(tmp_path, mode):
    repo, log = make_repo(tmp_path, f"maxapp remote --timeout 40 '{PYTEST}'")
    with_base_run(repo)
    r = rt(repo, log, mode, "--env", "FAKE_K=v 1", "--env", "OTHER={junit} .superlite/x")
    assert r.returncode == 0, r.stdout + r.stderr
    assert words(log)[-1].startswith("FAKE_K='v 1' OTHER='{junit} .superlite/x' ")
