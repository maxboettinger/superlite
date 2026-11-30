# B348: a usage reading that says "not signed in" no longer stands in a stale reading for a signed-out account (#1182)

**Goal:** fleet placement never picks an account whose on-disk login is gone because its stored usage reading (B243, #909) stood in for a failed `not signed in` reading; spawn names that account as signed out.
**Architecture:** `accounts.with_fallback` gains one check before the stored-reading substitution: a failed reading whose error starts `not signed in` runs `claude auth status --json` in that account's config dir (`accounts.logged_in`). `loggedIn` false: the account stays failed, gains `signed_out: True`, takes no stored reading (own account too), and `_skip` names it `signed out: <error>`, so `pick_account`, `reasons`, `skip_line`, `sl accounts` and `backlog_cap.account_state` all skip and name it. `loggedIn` true or unreadable: today's #917/#909 fallback, unchanged (#917 saw the same error text on signed-in accounts, so the text alone never decides). fleet.py needs no change: `choose_account` re-reads usage on every pick.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1182 (body quoted in Global constraints); #917 and #909 for the fallback it must keep.
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/accounts.py, skills/subagent-driven-development/scripts/fleet.py, tests/scripts/conftest.py (one env line), new tests/scripts/test_accounts_signed_out_1182.py, docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md, this plan. Never edit fleet_io.py, fleet_report.py, fleet_placement.py, fleet_remote_worker.py, plan_tools.py, run_tests.py, trees.py, SKILL.md, orchestrator.md, finish.py, commit_task.py, pt_review.py, mutate.py (other batches own them). An existing test that breaks and is not in your Owns: name it in the report, do not edit it.
- Issue #1182 expected: a usage read that fails with "not signed in" marks the account signed out and skips it, as #782/#932 do for a seen sign-in screen; spawn names the account to sign in again. #917 expected (keep): an account whose usage cannot be read is unknown, not full; BLOCKED only when every account is known full or signed out.
- Sign-in error test: `str(error).strip().lower().startswith("not signed in")` (constant `accounts.SIGNED_OUT_ERROR = "not signed in"`). claude-profile's text is `not signed in with a Claude subscription (run claudeN auth login)`.
- `accounts.logged_in(cdir, env=None) -> bool | None`: returns None at once when `os.environ.get("SUPERLITE_AUTH_STATUS_LIVE") == "0"`; else runs `[binary, "auth", "status", "--json"]` with `binary = e.get("SUPERLITE_CLAUDE_BIN") or "claude"` (`e` = `env` or `os.environ`), `capture_output=True, text=True, timeout=10, check=False`, child env = copy of `e` with `CLAUDE_CONFIG_DIR` removed when `is_default_dir(cdir, e)` else set to `os.path.expanduser(cdir)`; parses stdout with `json.loads`; returns `loggedIn` when it is a bool, else None; OSError, TimeoutExpired and ValueError give None. Exit code is ignored.
- Exact stderr line for a signed-out account (one per account, from with_fallback): `<name>: signed out (claude auth status: not logged in; usage: <error>); skipped, its stored reading is not used`.
- Exact `_skip` reason: `signed out: <error>`, checked before the `usage unreadable` reason. So `reasons` gives `claude1: signed out: <error>`, `skip_line` gives `claude1 (signed out: <error>)`, `sl accounts` prints `claude1 skip signed out: <error>`.
- tests/scripts/conftest.py autouse fixture gains `monkeypatch.setenv("SUPERLITE_AUTH_STATUS_LIVE", "0")  # no test reaches the real claude auth status (#1182)` after the SUPERLITE_IN_PROGRESS_LIVE line; tests of #1182 stub `accounts.logged_in` or set the variable to `1` with a fake binary.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b348-signed-out-placement/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: the error text alone never marks an account signed out: #917 saw `not signed in with a Claude subscription` on four signed-in accounts for 20 min, so `claude auth status --json` (0.12-0.19 s per account, measured on this Mac) confirms it, only for that error (lead's ruling).
Ruling: no fleet.json `signed_out` mark from a usage error: choose_account re-reads usage on every pick, so the skip lasts exactly while the account is signed out, and a 15-min mark would keep a re-signed-in account out (lead's ruling).
Ruling: the coordinator's own account with a confirmed sign-out is skipped too: a session alive on an account says nothing about a new start, which reads the on-disk login (lead's ruling).
Ruling: the whole-report rebuild path (`usage gave no report`) is unchanged: it has no per-account error, and the #782 sign-in-screen retry still catches a start there (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CP["claude-profile usage --json"] --> WF["accounts.with_fallback"]
  WF -- "error starts 'not signed in'" --> LI["accounts.logged_in: claude auth status --json"]
  LI -- "loggedIn false" --> SO["account: error kept, signed_out True"]
  LI -- "true or unreadable" --> FB["stored reading / own account (#917, #909)"]
  SO --> SK["accounts._skip: 'signed out: error'"]
  SK --> CA["fleet.choose_account / sl accounts / backlog_cap"]
  FB --> CA
```

## File structure

- skills/subagent-driven-development/scripts/accounts.py: SIGNED_OUT_ERROR, logged_in, the with_fallback check, the _skip reason, docstrings (T1).
- tests/scripts/conftest.py: the SUPERLITE_AUTH_STATUS_LIVE=0 line (T1).
- tests/scripts/test_accounts_signed_out_1182.py: new tests (T1).
- docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md: one clause each (T2).

## Task graph

```mermaid
flowchart LR
  T1[signed-out usage error skips the account]
  T2[docs name the signed-out skip]
  %% taskgraph
  T1 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 signed-out usage error skips the acco :t1, 0, 406s
  T2 docs name the signed-out skip :t2, 406, 349s
```

critical path: T1 → T2 (12.6 min) · peak width 1 · predicted build 12.6 min · predicted total ≈ 25.1 min

## Accounts

**Probe entry:** none (logged_in runs a subprocess per call; every case is a named test in T1)
Package: library; categories state, encoding. Risks: the #917 fallback lost for signed-in accounts; the default config dir checked with CLAUDE_CONFIG_DIR set (always `loggedIn` false, measured); a real `claude` reached from the suite.

### T1 signed-out usage error skips the account · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/accounts.py, tests/scripts/conftest.py, tests/scripts/test_accounts_signed_out_1182.py
**Components:** 1
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (1 component, about 190 LOC, fast tests)
**Consumes:** none
**Produces:** accounts.logged_in(cdir: str, env: dict | None = None) -> bool | None · accounts.SIGNED_OUT_ERROR: str
**Review Focus:** `test_error_text_case_and_space`: error `"  Not Signed In with a Claude subscription"` counts; `test_non_string_error_never_runs_status`: error `{"code": 401}` or `500` keeps the old path, logged_in not called; `test_status_noise_or_string_bool_is_unknown`: stdout `warning\n{"loggedIn": false}` and `{"loggedIn": "false"}` give None.
**Steps:** 1 add the conftest line, write the test file below verbatim; 2 run it: FAIL; 3 implement in accounts.py per Global constraints: `SIGNED_OUT_ERROR`, `logged_in`, in with_fallback's per-account loop a sign-in error first loads the listing once (the same lazy `listing`/`own` pair the loop already has), takes `account_dir(listing, name, env)` and, when that is not None and `logged_in(...) is False`, appends `{**a, "signed_out": True}`, prints the exact stderr line and continues, before the stored-reading lookup; `_skip` returns `"signed out: %s" % a["error"]` for `a.get("signed_out")` first; update the module and with_fallback docstrings (#1182); 4 run the new file plus tests/scripts/test_fleet_usage_unknown_917.py, test_accounts_fallback_909.py, test_accounts.py, test_accounts_cli_b54.py, test_fleet_signed_out_782.py: PASS.
**Notes:** keep each code line's `# O(...)` complexity comment like the rest of accounts.py. A non-string error is not a sign-in error (`isinstance(err, str)` first).

**Test code (verbatim):** tests/scripts/test_accounts_signed_out_1182.py
```python
"""#1182: a usage reading that failed with `not signed in` takes no stored reading when `claude auth status` says the
account is not logged in: the account is signed out, skipped and named; a logged-in or unreadable status keeps #917."""
import json
import os
import stat

import pytest
from test_fleet import world  # noqa: F401
from test_fleet_usage_unknown_917 import ERR, DIRS, unreadable, remember, usage  # noqa: F401
from test_accounts import acc
import fleet

ac = fleet.ac


def status(by_dir, calls=None):
    """A logged_in stub: the bool or None `by_dir` holds for a config dir; records each dir asked."""
    def f(cdir, env=None):
        if calls is not None:
            calls.append(cdir)
        return by_dir.get(cdir)
    return f


def test_signed_out_account_takes_no_stored_reading(world, usage, monkeypatch, capsys):
    remember("claude1", 10, weekly_all=5)
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: False}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    got = {a["name"]: a for a in ac.read_usage()["accounts"]}
    assert got["claude1"]["signed_out"] is True and got["claude1"]["error"] == ERR.format("claude1")
    assert "stale_s" not in got["claude1"]
    line = "claude1: signed out (claude auth status: not logged in; usage: %s); skipped, its stored reading is not used" % ERR.format("claude1")
    assert line in capsys.readouterr().err.splitlines()
    u = {"accounts": list(got.values())}
    assert ac.pick_account(u, ["claude1", "claude3"]) == "claude3"
    assert ac.reasons(u, ["claude1", "claude3"]) == ["claude1: signed out: " + ERR.format("claude1")]


def test_spawn_skips_the_signed_out_account_and_names_it(world, usage, monkeypatch, capsys):
    remember("claude1", 67, weekly_all=5)  # the issue's 67-min-old reading would rank claude1 first
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: False}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude3"
    err = capsys.readouterr().err
    assert "accounts skipped: claude1 (signed out: %s)" % ERR.format("claude1") in err
    assert "using its reading from" not in err


def test_logged_in_status_keeps_the_917_fallback(world, usage, monkeypatch, capsys):
    remember("claude1", 10, weekly_all=5)
    calls = []
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: True}, calls))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"
    assert calls == [DIRS["claude1"]]
    assert f"claude1: usage unreadable ({ERR.format('claude1')}); using its reading from 10 min ago" in capsys.readouterr().err.splitlines()


def test_unreadable_status_keeps_the_917_fallback(world, usage, monkeypatch):
    remember("claude1", 10, weekly_all=5)
    monkeypatch.setattr(ac, "logged_in", status({}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), acc("claude3", 3, weekly_all=50)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"


def test_other_errors_never_run_status(world, usage, monkeypatch):
    remember("claude1", 10, weekly_all=5)
    calls = []
    monkeypatch.setattr(ac, "logged_in", status({}, calls))
    for err in ("claude timed out after 30 s", {"code": 401}, 500):
        a = acc("claude1", 1)
        a["error"], a["limits"] = err, []
        usage["report"] = {"accounts": [a, acc("claude3", 3, weekly_all=50)]}
        assert ac.read_usage()["accounts"][0].get("stale_s") is not None
    assert calls == []


def test_error_text_case_and_space(world, usage, monkeypatch):
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: False}))
    a = acc("claude1", 1)
    a["error"], a["limits"] = "  Not Signed In with a Claude subscription", []
    usage["report"] = {"accounts": [a, acc("claude3", 3, weekly_all=50)]}
    assert ac.read_usage()["accounts"][0]["signed_out"] is True


def test_coordinators_own_account_signed_out_is_skipped(world, usage, monkeypatch, capsys):
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude3"]: False}))
    usage["report"] = {"accounts": [acc("claude1", 1, weekly_all=80), unreadable("claude3", 3)]}
    assert fleet.spawn(world.sd, world.plan, "sonnet", world.proj)["account"] == "claude1"
    assert "usable as the coordinator's own account" not in capsys.readouterr().err


def test_every_account_signed_out_blocks_and_names_each(world, usage, monkeypatch, capsys):
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: False, DIRS["claude3"]: False}))
    usage["report"] = {"accounts": [unreadable("claude1", 1), unreadable("claude3", 3)]}
    with pytest.raises(SystemExit) as e:
        fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    out = capsys.readouterr().out.splitlines()
    assert e.value.code == 3 and "BLOCKED: no account with headroom" in out
    assert "claude1: signed out: " + ERR.format("claude1") in out and "claude3: signed out: " + ERR.format("claude3") in out
    assert not any(c[0] == "start_agent" for c in world.fh.calls)


def test_sl_accounts_prints_signed_out(monkeypatch, capsys):
    monkeypatch.setattr(ac, "_run", lambda sub, env: {"accounts": [unreadable("claude1", 1)]} if sub == "usage" else {"accounts": [{"name": "claude1", "dir": DIRS["claude1"]}]})
    monkeypatch.setattr(ac, "logged_in", status({DIRS["claude1"]: False}))
    assert ac.main([]) == 0
    assert "claude1 skip signed out: " + ERR.format("claude1") in capsys.readouterr().out.splitlines()


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    """A fake `claude` that records CLAUDE_CONFIG_DIR (or `unset`) and prints the FAKE_STATUS text."""
    seen = tmp_path / "seen.txt"
    exe = tmp_path / "claude"
    exe.write_text('#!/bin/sh\nprintf "%%s" "${CLAUDE_CONFIG_DIR-unset}" > "%s"\nprintf "%%s" "$FAKE_STATUS"\nexit 1\n' % seen)
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("SUPERLITE_AUTH_STATUS_LIVE", "1")
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path), "SUPERLITE_CLAUDE_BIN": str(exe), "CLAUDE_CONFIG_DIR": "/u/.claude-other"}
    return env, seen


def test_logged_in_reads_the_status_of_the_named_dir(fake_claude):
    env, seen = fake_claude
    env["FAKE_STATUS"] = json.dumps({"loggedIn": False, "authMethod": "none"})
    assert ac.logged_in("/u/.claude-account1", env) is False and seen.read_text() == "/u/.claude-account1"
    env["FAKE_STATUS"] = json.dumps({"loggedIn": True})
    assert ac.logged_in("/u/.claude-account1", env) is True


def test_logged_in_leaves_the_variable_unset_for_the_default_dir(fake_claude):
    env, seen = fake_claude
    env["FAKE_STATUS"] = json.dumps({"loggedIn": True})
    assert ac.logged_in(os.path.join(env["HOME"], ".claude"), env) is True and seen.read_text() == "unset"


def test_status_noise_or_string_bool_is_unknown(fake_claude):
    env, _ = fake_claude
    for text in ('warning\n{"loggedIn": false}', '{"loggedIn": "false"}', "[]", ""):
        env["FAKE_STATUS"] = text
        assert ac.logged_in("/u/.claude-account1", env) is None


def test_missing_binary_or_gate_off_is_unknown(fake_claude, monkeypatch):
    env, seen = fake_claude
    env["FAKE_STATUS"] = json.dumps({"loggedIn": False})
    assert ac.logged_in("/u/.claude-account1", {**env, "SUPERLITE_CLAUDE_BIN": env["HOME"] + "/missing"}) is None
    monkeypatch.setenv("SUPERLITE_AUTH_STATUS_LIVE", "0")
    assert ac.logged_in("/u/.claude-account1", env) is None and not seen.exists()
```

## Docs

**Probe entry:** none (docs only)

### T2 docs name the signed-out skip · Complexity 1 (O-1) · Est. context 25k
**Owns:** docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md
**Components:** 1
**LOC owned:** 6
**Tests:** fast cmd=grep -q "#1182" docs/fleet.md && grep -q "skip signed out: <error>" docs/tools.md && grep -q "#1182" skills/subagent-driven-development/fleet.md
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 6 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** none (docs; the full suite runs the docs pins)
**Steps:** 1 run the cmd check: FAIL; 2 make the four replacements below exactly (each old text occurs once); 3 run the cmd check: PASS.
**Notes:** docs/tools.md rows stay one table line: never write a bare `|`.

Docs edits (verbatim, old -> new):

1. docs/fleet.md line 45: replace `Any other failed account is skipped as \`usage unreadable: <error>\`.` with `Any other failed account is skipped as \`usage unreadable: <error>\`. A failed reading whose error starts \`not signed in\` (claude-profile's \`not signed in with a Claude subscription (run claudeN auth login)\`, which #917 also saw on signed-in accounts) first runs \`claude auth status --json\` in that account's config dir: \`loggedIn\` false makes the account signed out, own account included, with no stored reading, skipped as \`signed out: <error>\` (stderr \`claude1: signed out (claude auth status: not logged in; usage: <error>); skipped, its stored reading is not used\`); true, or a status that cannot be read, keeps the fallback above (#1182).`
2. docs/fleet.md line 46: replace `a single failed reading also takes its stored reading of any age (#909).` with `a single failed reading also takes its stored reading of any age (#909), unless \`claude auth status\` says that account is signed out (#1182).`
3. docs/tools.md `| \`accounts\` |` row: replace `any other prints \`skip usage unreadable: <error>\` |` with `any other prints \`skip usage unreadable: <error>\`; a \`not signed in\` error whose \`claude auth status --json\` says \`loggedIn\` false prints \`skip signed out: <error>\` and takes no stored reading (#1182) |`
4. skills/subagent-driven-development/fleet.md line 15: replace `A failed usage check falls back to each account's last stored reading with its age (\`using its reading from N h ago\`), and` with `A failed usage check falls back to each account's last stored reading with its age (\`using its reading from N h ago\`), except an account \`claude auth status\` shows signed out (skipped as \`signed out: ...\`, #1182), and`

## Review Focus

- Accounts (library; state, encoding): the cases in T1's Review Focus; plus `test_logged_in_status_keeps_the_917_fallback` (no #917 regression) and `test_logged_in_leaves_the_variable_unset_for_the_default_dir` (default-dir rule of fleet spawn).
- Docs: each quoted message matches the code T1 wrote.

## Self-review

Coverage: #1182 expected (skip, name) -> T1; #917 kept -> T1 tests; docs -> T2. No placeholders. T2 quotes only strings fixed in Global constraints. One edge, T1 -> T2 (docs wait for the code they describe). Every task has Components, LOC owned, Tests, Model.
