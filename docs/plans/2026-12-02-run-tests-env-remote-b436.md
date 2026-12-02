# B436: run_tests --env reaches a maxapp remote test command (#1405)

**Goal:** `sl run_tests --env K=V` reaches a test command that runs through `maxapp remote`: K=V goes in front of the quoted remote command (main's ruling); a remote command with no single command word exits 2 naming the way to run it; a local command keeps today's behaviour.
**Architecture:** run_tests.py only: a new pure helper `remote_env(command, env)` rewrites the remote command word in place; run_other and run_base_tests call it right after `remote_junit`; the stamp-hit gate skips a run with `--env`. Docs: run_tests.py docstring and `--env` help; the docs/tools.md `run_tests` row is a follow-up (B419's run owns docs/tools.md).
**Tech stack:** Python 3 stdlib (shlex, re), pytest via `sl run_tests`.
**Spec:** .superlite/spec-1405.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_env_remote_1405.py. Never edit docs/tools.md (B419's running batch owns it; its row change is a Follow-up line), testcmd.py or any file another started batch holds (backlog*.py, commit_task.py, fleet*.py, feedback.py, finish.py, pyproject.toml).
- `maxapp remote` (max-core tools/maxapp-remote:211-226) runs one command word verbatim through `bash -lc` on the remote host, %q-joins several words, runs the `.maxapp` `ci` key with none, and forwards no local variable (R1, .superlite/research/R1.md).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b436-run-tests-env-remote-wrapper/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Issue: "`sl run_tests --full --env SUPERLITE_REAL=1` ran the normal suite (12 skipped, no REAL skips) because the `test` command in test-cmd.json goes through a remote wrapper: `--env` sets the variable for the local process only, and the result still reads as green. Expected: either the variable reaches the remote command (for a command whose remote part is a quoted shell string, prefixed as `K=V <command>`), or run_tests refuses `--env` there with a message that names the way to run it."

`remote_env(command, env)`: for a `maxapp remote` command (testcmd.is_remote_command) and a non-empty env, find the one word after the `maxapp remote` options (REMOTE_VALUE_OPTS take a value, REMOTE_FLAGS none, one `--` ends them). Build `assigns` = `K=<shlex.quote(V)>` per key in insertion order, joined by spaces. The prefix is `assigns + " "` for a simple command, `"export " + assigns + "; "` when the word holds a newline, a shell operator (`_has_shell_op`), cannot be split, or its first word is a bash reserved word. The prefix is glued to the word as written (`shlex.quote(prefix)` directly before it; when the word starts with `'`, the quote pair in between is dropped), so the rest of the command line, the word's own quoting and its local expansions stay as they are. The result must shlex-split to the old head words plus `prefix + word`; otherwise it is a refusal.

Ruling: only `--env` (a.cli_env) is prefixed, not test-cmd.json `env` (because its entries are often local paths, such as SUPERLITE_DERIVED_DATA_PATH and SNAPSHOT_ARTIFACTS, that mean nothing on the remote host) (lead's ruling).
Ruling: `K=V <command>` for a simple command, `export K=V; <command>` for a compound one (because the issue names the `K=V <command>` form, and `K=V a && b` would set K for `a` only) (lead's ruling).
Ruling: no command word (the `.maxapp` `ci` key) or several words exit 2 (because there is no single string to prefix: maxapp %q-quotes each of several words, so a glued `K=V` would become part of a program name) (lead's ruling).
Ruling: setup and `check` commands keep the local environment only (because `--env` is the test command's environment; neither was asked for) (lead's ruling).
Ruling: `maxapp test` needs no change (because a `TEST_RUNNER_*` variable keeps it on this machine, maxapp:1508, and only those reach an xcodebuild test) (lead's ruling).
Ruling: adjacent fix: a full run with `--env` takes no maxapp test stamp hit, and `--base-skips` passes `--env` to its base run, locally and as the remote prefix (because both returned a result the variable never reached) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  E["--env K=V (a.cli_env)"] --> RE["remote_env(command, env)"]
  RO["run_other: after remote_junit"] --> RE
  BS["run_base_tests: remote branch"] --> RE
  RE -->|"prefixed word"| RUN["maxapp remote ... 'K=V command'"]
  RE -->|"refusal"| U["exit 2: usage_error / --base-skips line"]
  SH["stamp-hit gate"] -->|"skipped when cli_env"| RUN
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: REMOTE_RESERVED, `remote_env`, its calls in run_other and run_base_tests, `--env` in the base run's env, the stamp-hit condition, docstring line and `--env` help (T1).
- tests/scripts/test_run_tests_env_remote_1405.py: the tests below (T1).

## Task graph

```mermaid
flowchart LR
  T1[remote env prefix]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 remote env prefix :t1, 0, 544s
```

critical path: T1 (9.1 min) · peak width 1 · predicted build 9.1 min · predicted total ≈ 23.6 min

## Run tests

### T1 remote env prefix · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_run_tests_env_remote_1405.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 190 LOC, fast tests)
**Covers:** 1, 2, 3, 4, 5
**Consumes:** testcmd.is_remote_command(command: str) -> bool (existing) · testcmd.remote_at(words: list) -> int (existing) · run_tests._has_shell_op(text: str) -> bool (existing) · run_tests.usage_error(a, label, reason) -> int (existing)
**Produces:** run_tests.remote_env(command: str, env: dict) -> tuple[str, str] · run_tests.REMOTE_RESERVED: frozenset
e.g. remote_env("maxapp remote --timeout 40 'uv run pytest tests -q'", {"SUPERLITE_REAL": "1"}) -> ("maxapp remote --timeout 40 'SUPERLITE_REAL=1 uv run pytest tests -q'", "")
e.g. remote_env("maxapp remote --timeout 40 'cd sub && pytest -q'", {"K": "1"}) -> ("maxapp remote --timeout 40 'export K=1; cd sub && pytest -q'", "")
e.g. remote_env("uv run pytest", {"K": "1"}) -> ("uv run pytest", "")
**Review Focus:** protocol and shell quoting: `test_remote_env_rewrites_the_command_word`, `test_remote_env_quotes_values`, `test_remote_env_refuses_no_command_word`, `test_remote_env_refuses_several_words`, `test_remote_env_leaves_local_commands`; CLI state: `test_full_run_env_reaches_the_remote_command`, `test_full_run_without_env_skips_on_the_remote_host`, `test_remote_command_without_a_word_exits_2_and_runs_nothing`, `test_local_command_keeps_the_env_and_its_text`, `test_base_skips_passes_env_to_the_remote_rerun`, `test_base_skips_passes_env_to_a_local_base_run`, `test_full_run_with_env_takes_no_stamp_hit`, `test_docs_name_the_remote_prefix`
**Test code (verbatim):** tests/scripts/test_run_tests_env_remote_1405.py:
```python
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
    assert "a maxapp remote command gets it as a prefix of its quoted remote command" in " ".join(shown.split())
```
**Steps:** 1 write the test file, 2 run it: FAIL (`Red run:` line), 3 implement the run_tests.py edits in Notes, 4 run the verify command: PASS
**Notes:**
- `REMOTE_RESERVED = frozenset("! { } [[ ]] case coproc do done elif else esac fi for function if in select then time until while".split())`, beside REMOTE_FLAGS (run_tests.py:2284).
- `remote_env(command, env)` after `remote_junit`, pure (no output): return `(command, "")` when `not env` or `not is_remote_command(command)`. Else `words = shlex.split(command)`, `i = _remote_at(words)`, `j = i + 2`; skip REMOTE_VALUE_OPTS (2 words) and REMOTE_FLAGS (1 word); then one `--`. `rest = words[j:]`. `names = ", ".join(env)`, `assigns = " ".join(f"{k}={shlex.quote(v)}" for k, v in env.items())`. Refusal text, exactly: `f"--env {names} cannot reach the maxapp remote command: {why}; give test-cmd.json the form maxapp remote [options] '<command>' so run_tests prefixes {assigns} to it, or run maxapp remote [options] '{assigns} <command>' yourself (#1405)"` with `why` = `it has no command word, so maxapp runs the .maxapp ci command` (no rest), `its command is {len(rest)} words, not one quoted word` (2+), `its command word cannot be rewritten in place` (no split point or failed self-check); return `(command, refusal)`.
- One word: compound when `"\n" in word`, `_has_shell_op(word)`, `shlex.split(word)` raises ValueError, or its first word is in REMOTE_RESERVED; `prefix = f"export {assigns}; "` if compound else `f"{assigns} "`. Split point: scan `p` from the end, only where `command[p - 1]` is whitespace and `command[p]` is not; take the first `p` where `shlex.split(command[p:]) == [word]` and `shlex.split(command[:p]) == words[:j]` (ValueError: next p). `q = shlex.quote(prefix)`; `new = command[:p] + q[:-1] + command[p + 1:]` when `command[p] == "'"`, else `command[:p] + q + command[p:]`. Self-check `shlex.split(new) == words[:j] + [prefix + word]` (ValueError counts as a miss).
- run_other (run_tests.py:2620): right after `rcommand, fetch_report = remote_junit(...)`: `cli = getattr(a, "cli_env", None) or {}`; `prefixed, why = remote_env(rcommand, cli)`; on `why` return `usage_error(a, label, why)` (before the gui check, setup and any run); when `prefixed != rcommand` print `f"run_tests: --env {', '.join(cli)} goes into the maxapp remote command as a prefix (#1405)"` to stderr; `rcommand = prefixed`.
- run_base_tests (run_tests.py:2399-2405): the built-in runner gets `env=child_env(getattr(a, "cli_env", None))`; the command branch adds `**(getattr(a, "cli_env", None) or {})` after the spec env entries (before `SUPERLITE_DERIVED_DATA_PATH`, which stays last), and right after its `remote_junit` call runs `command, why = remote_env(command, cli)`; on `why` print `f"run_tests: --base-skips: {why}"` to stderr and return 2.
- Stamp gate (run_tests.py:3267): add `and not getattr(a, "cli_env", None)` to the `stamp_hit` condition, with a `# a stamped result ran without --env (#1405)` comment.
- `--env` help (run_tests.py:1965): `"set K=V in the test command's environment (repeatable; beats test-cmd.json env; a maxapp remote command gets it as a prefix of its quoted remote command, #1405)"`.
- run_tests.py docstring: after the line that starts "Every test subprocess (pytest, a test-cmd.json command and its setup)" add the line: "`--env K=V` also reaches a `maxapp remote` test command (test, test_file, the --base-skips rerun): `K=V <command>` goes in front of its one quoted remote command word (`export K=V; <command>` before a compound command); one with no command word (the `.maxapp` `ci` key) or several words exits 2 naming that form. A full run with `--env` takes no maxapp test stamp, and `--base-skips` passes `--env` to its base run (#1405)."
- Every new code line keeps the file's ` # O(...)` comment convention.
- Verify: `<abs sl> run_tests --fast tests/scripts/test_run_tests_env_remote_1405.py tests/scripts/test_run_tests_base_skips_999.py tests/scripts/test_run_tests_env_args_598.py tests/scripts/test_run_tests_record_1176.py tests/scripts/test_run_tests_check_1299.py tests/scripts/test_run_tests_fast_filter_remote_1119_1120.py tests/scripts/test_run_tests_gui_session_561.py tests/scripts/test_suite_stamp_639.py tests/scripts/test_run_tests_mutate_1178.py tests/scripts/test_docs_tools_1087.py tests/scripts/test_docs_tools_1106.py tests/scripts/test_docs_tools_1130.py tests/scripts/test_docs_480_full_suite_lock.py tests/scripts/test_docs_475_task_cmd.py tests/scripts/test_run_tests_command_1266.py --task T1 --background --plan .superlite`, then its `wait:` line.

**Probe entry:** none (a CLI flag of the test runner; its cases are the named tests above)

## Review Focus

Package run_tests (CLI, subprocess, shell quoting): protocol (the remote command word after `maxapp remote` options and `--`), shell quoting (values with spaces and quotes, a double-quoted word keeps its local expansion, the self-check), state (a refusal exits 2 before setup or any run; a stamp never answers an `--env` run). Cases are in T1.

## Self-review

Coverage: spec 1-5 map to T1. No placeholders. One task, no edges; three files no other started batch holds.
