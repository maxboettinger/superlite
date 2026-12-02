# B428: worker ps guard, guard incident command, wrapper runner match (#1376, #1378)

**Goal:** a fleet worker can no longer print other processes' command lines into its transcript; a coordinator guard incident for a named target names the refused command; a `maxapp remote` call that runs no test is not denied as a hidden test run.
**Architecture:** three independent edits: a worker rule in the bash hook `hooks/block-unsafe-kill` (beside `worker-git`), one extra field in the incident row that `skills/subagent-driven-development/scripts/guard_judge.py` writes, and the wrapped-command match of `hooks/rewrite-test-runs`.
**Tech stack:** bash 3.2 (hooks, builtins only), Python 3.10+ stdlib, pytest via `sl run_tests`.
**Spec:** issues #1376 and #1378 (bodies; no comments)
**Detail:** tests
**Wave0:** none
**Coverage:** off
**Max chars:** 30000

## Global constraints

- Hooks run under stock macOS `/bin/bash` 3.2 and Git Bash: no bash 4+ syntax (`tests/scripts/test_hooks_bash32.py` lints them); bash builtins only, no new external process; malformed input fails open (exit 0, no output); LF line endings.
- Python script lines keep the repo's `# O(...)` complexity comment as their neighbours do; stdlib only.
- Type check: `uv run ty check` must stay green.
- Tests never contain or run a real `pkill`/`killall`, and no test reaches the real process table: feed hook JSON on stdin, as the neighbouring tests do.
- Files this batch may touch: those the tasks Own. Never edit a file another started batch holds.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b428-worker-guards/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.
- Fleet workers never run git checkout, git restore or git stash (a hook refuses them).

## Design

**#1376.** No hook reads `ps`. `hooks/block-unsafe-kill` already matches Bash, PowerShell and Monitor, runs for fleet workers on every host, splits a command into simple commands (quotes, wrappers, `$(...)`, `sh -c`) and holds one worker-only rule (`worker-git`: `SUPERLITE_FLEET_WORKER` set, `SUPERLITE_FLEET_ROLE` not `lead`). The `ps` rule joins it under the same condition, gate rule `worker-ps`.

A worker's `ps` (bash mode) passes only when it names its columns with `-o`, `o`, `--format` and none of them holds arguments (`args`, `command`, `cmd`, AIX `%a`), without `-O` and without a format option that adds its own columns beside `-o` on macOS (`-f -F -j -l -v -M`; BSD `u j l s v X f`). Everything else is refused: `ps aux`, `ps -ef`, `ps ax`, but also bare `ps`, `ps -e`, `ps -p N`, because macOS prints full command lines there. `--help`, `--version` and `-V` pass. `pgrep` is refused with `-a` or `--list-full` (Linux: full command line) and with `-l` and `-f` together (macOS: full argument list); `pgrep -f` and `pgrep -l` pass. Text that is an argument of another command (`ssh host ps aux`, `echo ps aux`) stays data, as for the other rules. The message names `ps -o pid,comm`, `ps -eo pid,comm` and `pgrep -f`.

**#1378, incident.** `main()` of guard_judge.py gives a named-target row only the target. The row gets a `command` field (the name rule-rewrite rows use): `_flat(v.cmd or cmd, 400)`, only for a row whose target is a path (named, no `v.word`); the unresolved and `.`/`?` forms already carry the command in `target`.

**#1378, runner.** Reproduced with the hook at 388da1e9: with test-cmd.json `"test": "maxapp remote --timeout 40 'bun run verify'"`, `maxapp remote --timeout 30 bun install >/dev/null 2>&1` is denied, because the wrapped command has no known runner word and the hook then compares only its first plain word (`bun`). The same holds for `'bun install && bun run verify'`. The call form the issue quotes (redirect inside the remote quotes) passes, and so does every form with a known runner. Fix: compare the wrapped command's leading plain words of its last `&&`/`;` part (`bun run verify`), not its first word, with a word boundary behind them; a path word (`./scripts/ci.sh`) stands alone as before.

Ruling: the ps guard goes into hooks/block-unsafe-kill, not into the prime text: the issue offers both, and a hook holds where text does not (lead's ruling).
Ruling: [scope] pgrep -a, -fl and --list-full are refused too: they print the same command lines, and a worker refused `ps aux` tries them next (lead's ruling).
Ruling: a worker's ps must name its columns on every platform instead of branching on $OSTYPE: one rule, testable on any host, and bare `ps` on macOS prints arguments (lead's ruling).
Ruling: leads and the coordinator stay outside the rule, as for worker-git: the issue names the worker guard, and a lead inspects its own background runs (lead's ruling).
Ruling: the unresolved and whole-tree incident forms get no `command` field: their `target` already holds the command (lead's ruling).
Ruling: feedback triage does not show the new field yet: finish.py is held by B427 (follow-up in notes.md) (lead's ruling).
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  W["worker Bash call"] --> K["block-unsafe-kill: worker-ps"]
  C["coordinator Bash call"] --> G["guard_judge main"] --> I["incidents.jsonl row with command"]
  C --> R["rewrite-test-runs: wrapped command match"]
```

## File structure

- hooks/block-unsafe-kill: worker rule for ps and pgrep (T1). tests/scripts/test_block_unsafe_kill_ps_1376.py: its tests (T1). docs/hooks.md: one bullet per change (T1).
- skills/subagent-driven-development/scripts/guard_judge.py: `command` field of a named-target row (T2). tests/scripts/test_guard_incident_command_1378.py (T2).
- hooks/rewrite-test-runs: wrapped command match (T3). tests/scripts/test_rewrite_wrapped_words_1378.py (T3).

## Task graph

```mermaid
flowchart LR
  T1[worker ps guard]
  T2[incident command]
  T3[wrapped words]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 Worker ps guard :t1, 0, 505s
  section lane 2
  T3 Wrapped command match :t3, 0, 478s
  section lane 3
  T2 Incident row names the refused comman :t2, 0, 470s
```

critical path: T1 (8.4 min) · peak width 3 · predicted build 8.4 min · predicted total ≈ 22.9 min

## Guards

App type: CLI hook (protocol, encoding, state). Risks: case-sensitive options under `nocasematch` (`-o`/`-O`, `-f`/`-F`), JSON-escaped newlines before `ps` in the fast path, a value word read as a BSD option cluster, a wrapper command hidden in quotes.
**Probe entry:** none (bash hooks fed JSON on stdin; the named tests below drive them)

### T1 Worker ps guard · Complexity 4 (O-1) · Est. context 40k
**Owns:** hooks/block-unsafe-kill, tests/scripts/test_block_unsafe_kill_ps_1376.py, docs/hooks.md
**Components:** 1
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Est. time:** 5 min (1 component, about 190 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_worker_args_forms_blocked` and `test_worker_safe_forms_pass` (case-sensitive options, value words, quoting, wrappers, JSON newline); `test_only_fleet_workers`; `test_telemetry_rule`
**Test code (verbatim):**
```python
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "hooks" / "block-unsafe-kill"
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
WORKER = {"SUPERLITE_FLEET_WORKER": "W2", "SUPERLITE_FLEET_ROLE": "fixer"}


def run(command, tool="Bash", env=WORKER, home=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    e.update(env)
    if home is not None:
        e["SUPERLITE_HOME"] = str(home)
    raw = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    return subprocess.run([BASH, str(HOOK)], input=raw, capture_output=True, text=True, env=e)


BLOCKED = [
    "ps", "ps aux", "ps auxww", "ps ax", "ps -aux", "ps -ef", "ps -e", "ps -A", "ps -p 123", "ps -fp 123", "ps -u root", "ps --user root",
    "ps -o args", "ps -o pid,args", "ps -opid,args", "ps -eo pid,command", "ps -axo pid,cmd", "ps axo pid,args", "ps ax o pid,args",
    "ps -o pid -o args= -p 1", "ps -o args=CMD", "ps -o args:50", "ps -o 'pid args'", "ps --format pid,args", "ps --format=args",
    "ps -o '%p %a'", "ps -O comm", "ps -f -o pid,comm", "ps -lo pid,comm", "ps -Fo pid,comm", "ps aux -o pid,comm",
    "ps -C node", "ps -e --sort -pcpu", "ps aux | grep node", "ps aux | awk '{print $2}'",
    "/bin/ps aux", "sudo ps aux", "env X=1 ps -ef", "watch -n 1 ps aux", "echo 12 | xargs ps -fp", "bash -c 'ps aux'", "echo $(ps -ef)",
    "cd /tmp && ps aux", "true\nps aux", "true;\tps aux", "cat <<EOF | sh\nps aux\nEOF", "PS aux",
    "pgrep -a node", "pgrep -af node", "pgrep -fl node", "pgrep -lf node", "pgrep -l -f node", "pgrep node -a", "pgrep --list-full node", "pgrep -u root -fl x",
]

PASSES = [
    "ps -o pid,comm", "ps -o pid,comm -p 123", "ps -eo pid,comm", "ps -axo pid,comm", "ps axo pid,comm", "ps ax o pid,comm",
    "ps -o comm= -p $PID", "ps -o stat= -p \"$PID\"", "ps -p $! -o pid,etime,comm", "ps -o pid -o ppid,comm", "ps -o pid,comm $$",
    "ps -u root -o pid,comm", "ps -C node -o pid,comm", "ps --format pid,comm", "ps --format=pid,comm:30 --sort=-etime", "ps -eo pid,comm --sort -pcpu",
    "ps --no-headers -o pid,comm -p 3", "ps -o pid,%cpu,%mem,comm | sort", "ps --help", "ps -V", "ps --version",
    "pgrep node", "pgrep -f 'run_tests --full'", "pgrep -l node", "pgrep -F /tmp/x.pid -l", "pgrep -P 12 -f x", "pgrep -d, -f a", "pgrep -u al -f x",
    "echo ps aux", "grep 'ps -ef' notes.md", "man ps", "which ps", "cat ps.txt", "git log --grep 'ps aux'", "ls apps ops", "ssh host ps aux",
    "cat <<'EOF' > n.md\nps aux\nEOF", "steps=1; echo $steps", "# ps aux",
]


@pytest.mark.parametrize("command", BLOCKED)
def test_worker_args_forms_blocked(command):
    r = run(command)
    assert r.returncode == 2, command
    assert "ps -o pid,comm" in r.stderr and "ps -eo pid,comm" in r.stderr and "pgrep -f" in r.stderr, r.stderr


@pytest.mark.parametrize("command", PASSES)
def test_worker_safe_forms_pass(command):
    r = run(command)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), command


@pytest.mark.parametrize("env", [{}, {"SUPERLITE_FLEET_WORKER": "W15", "SUPERLITE_FLEET_ROLE": "lead"}])
def test_only_fleet_workers(env):
    for command in ("ps aux", "pgrep -fl node"):
        assert run(command, env=env).returncode == 0, command


def test_monitor_is_judged_like_bash():
    assert run("ps aux", tool="Monitor").returncode == 2


def test_powershell_ps_is_get_process():
    assert run("ps -Name node", tool="PowerShell").returncode == 0


def test_git_and_kill_rules_keep_their_case_rules():
    # the ps rule switches case-insensitive matching off only for its own options
    assert run("ps -o pid,comm; GIT stash").returncode == 2
    assert run("pgrep -f x; git status").returncode == 0


def test_telemetry_rule(tmp_path):
    r = run("ps aux", home=tmp_path)
    assert r.returncode == 2
    text = "".join(p.read_text(encoding="utf-8") for p in tmp_path.rglob("*.jsonl"))
    assert '"worker-ps"' in text


def test_hooks_doc_names_the_rules():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    ps = next(ln for ln in text.splitlines() if "`worker-ps`" in ln)
    assert "#1376" in ps and "`ps -o pid,comm`" in ps and "`pgrep -f`" in ps
    assert any("`command`" in ln and "#1378" in ln for ln in text.splitlines())
    assert any("leading plain words" in ln and "#1378" in ln for ln in text.splitlines())
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 add the rule and the docs, 4 run it: PASS, 5 run tests/scripts/test_block_unsafe_kill.py, test_block_unsafe_kill_git_889.py, test_kill_shared.py and test_hooks_bash32.py: PASS
**Notes:**
- Read hooks/block-unsafe-kill whole. Rename `WORKERGIT` to `WORKER` (it now gates two rules) and keep `git`'s behaviour. The telemetry test's home layout: look at the telemetry test in tests/scripts/test_block_unsafe_kill_git_889.py and use its variable if it differs from `SUPERLITE_HOME`.
- Fast path: a worker's command also goes on when it holds `ps` or `pgrep` as a word. The text there is still JSON-escaped, so a newline is the two characters `\n`: use a variable regex such as `re_ps='(^|[^a-z0-9_]|\\[nrtbf])(ps|pgrep)([^a-z0-9_]|$)'` with `[[ $cmd =~ $re_ps ]]` (nocasematch is on).
- `judge_words`, case `ps`: PowerShell mode keeps `PGP=1`; in bash mode with `WORKER` run the new check on the words after `ps` and block. New case `pgrep` (bash mode and `WORKER` only). Then `return 0`, as today.
- The check runs with `shopt -u nocasematch` and restores `shopt -s nocasematch` on every return path: `-o`/`-O`, `-f`/`-F`, `-l`/`-L` differ. Put it in its own function; bash 3.2, no external process.
- `ps` words, left to right. `--help*`, `--version`, `-V`: passes. `--format V` and `--format=V`: columns. Another `--name` without `=`: the next word is its value unless it starts with `-`. A `-` cluster, letter by letter: `o` columns (the rest of the word, else the next word) and stop; `O` refuses; `f F j l v M` are format options; `C G g p q s t U u k` take a value (the rest, else the next word unless it starts with `-`) and stop; other letters are ignored. A word without `-`: one that starts with a digit or `$` is a PID; else a BSD cluster: `o` columns, `O` refuses, `u j l s v X f` format options, `p q t U k` take a value and stop, other letters are ignored. Columns split at commas and blanks, each cut at `=` or `:`; `args`, `command`, `cmd` or any text with `%a` refuses. Refuse unless at least one column list was read, none refused and no format option was seen.
- `pgrep` words: `--list-full` refuses; a cluster with `a` refuses; `l` and `f` (in one or several clusters) together refuse; `d G g P s t U u F r` take a value and stop; `--` ends the options; a word without `-` is the pattern, later options still count.
- Message, one line on stderr, exit 2, `tel_gate block worker-ps "$TOOLN" "$cmd"`: `Blocked: fleet workers never print other processes' arguments: they can hold credentials, and the output goes into your transcript. Name the columns: ps -o pid,comm (every process: ps -eo pid,comm; one: ps -o pid,comm -p <PID>), without args, command, cmd, -O or a format option such as -f or u. To find a PID: pgrep -f <pattern>, which prints PIDs only (not -a, not -l with -f).` The header comment of the hook gets one line for the rule.
- docs/hooks.md (one line per bullet, long lines are the file's style; edit only these): a new bullet after the one starting ``- `block-unsafe-kill` also blocks a fleet worker's``, text ``- `block-unsafe-kill` also refuses a fleet worker's (not a lead's) `ps` and `pgrep` forms that print other processes' arguments (gate rule `worker-ps`, #1376): a `ps` passes only with its columns named (`ps -o pid,comm`, `ps -eo pid,comm`, `--format`), none of them `args`, `command`, `cmd` or `%a`, without `-O` and without a format option (`-f`, `-F`, `-j`, `-l`, `-v`, `-M`, BSD `u`) that adds its own columns; bare `ps`, `ps -p N` and `ps -e` are refused too, since macOS prints the full command line there. `pgrep -a`, `--list-full` and `-l` with `-f` are refused, `pgrep -f` and `pgrep -l` pass. Text another command gets as an argument (`ssh host ps aux`) is not read.``; a new bullet after the one starting ``- `block-coordinator-edits`, subprocess arguments (#705)``, text ``- `block-coordinator-edits`, incident rows (#1378): a `rule-block` row whose target is a path also holds `command`, the refused command on one line, at most 400 characters; the `unresolved ... in:` and whole-command rows carry the command in `target`.``; in the bullet ``- `rewrite-test-runs`, wrapper runners (#1297)`` replace "that command's first plain word (`./scripts/ci.sh`)" with "that command's leading plain words in its last `&&` or `;` part (`bun run verify`; a path such as `./scripts/ci.sh` stands alone), followed by a blank, a quote or a separator (#1378)".
- Verify: `<abs sl> run_tests --fast tests/scripts/test_block_unsafe_kill_ps_1376.py tests/scripts/test_block_unsafe_kill.py tests/scripts/test_block_unsafe_kill_git_889.py tests/scripts/test_kill_shared.py tests/scripts/test_hooks_bash32.py --task T1 --background`

### T2 Incident row names the refused command · Complexity 2 (O-1) · Est. context 25k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_incident_command_1378.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (1 component, about 60 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_named_target_row_holds_the_refused_command`, `test_long_command_is_cut_not_dropped`, `test_other_rows_have_no_command_field`
**Test code (verbatim):** the fixture `P` and the module import as tests/scripts/test_judge_housekeeping.py has them (copy its fixture and its `run_main`), then:
```python
def test_named_target_row_holds_the_refused_command(P, monkeypatch, capsys):
    rc, rows, _ = run_main(P, monkeypatch, capsys, "echo hi && printf x > src/a.py", P)
    assert rc == 2
    assert rows[-1]["target"] == "src/a.py" and rows[-1]["rule"] == "code"
    assert rows[-1]["command"] == "printf x > src/a.py"


def test_command_is_one_line(P, monkeypatch, capsys):
    rc, rows, _ = run_main(P, monkeypatch, capsys, "rm 'src/a\tb.py'", P)
    assert rc == 2 and "\t" not in rows[-1]["command"] and rows[-1]["command"].startswith("rm ")


def test_long_command_is_cut_not_dropped(P, monkeypatch, capsys):
    rc, rows, _ = run_main(P, monkeypatch, capsys, "rm src/a.py " + "b" * 600, P)
    assert rc == 2
    assert rows[-1]["command"].startswith("rm src/a.py bbb") and len(rows[-1]["command"]) == 400


def test_protected_row_holds_the_command(P, monkeypatch, capsys):
    rc, rows, _ = run_main(P, monkeypatch, capsys, "rm .superlite/orchestrator.json", P)
    assert rc == 2 and rows[-1]["rule"] == "protected" and rows[-1]["command"] == "rm .superlite/orchestrator.json"


def test_other_rows_have_no_command_field(P, monkeypatch, capsys):
    rc, rows, _ = run_main(P, monkeypatch, capsys, 'rm "$X"', P)
    assert rc == 2 and rows[-1]["target"].startswith("unresolved $X in: ") and "command" not in rows[-1]
    gj._incident(str(P / ".superlite"), "guard-error", "Bash", "x")
    row = json.loads((P / ".superlite" / "incidents.jsonl").read_text().splitlines()[-1])
    assert "command" not in row
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 add the field in `_incident` and `main`, 4 run it: PASS, 5 run tests/scripts/test_guard_judge.py, test_judge_housekeeping.py and test_guard_for_loop_289.py: PASS
**Notes:** `_incident(sd, kind, tool, target, rule=None, cwd=None, command=None)` adds `row["command"] = _flat(command, 400)` when command is given; `main` passes `v.cmd or cmd` when the verdict is named and has no `v.word`, else None. The expected strings above are what the refused segment's text reads (`_seg_text`); if the segment text differs in spacing from the test's literal, adapt the literal to the text the `Refused command:` stderr line prints, never the field. Verify: `<abs sl> run_tests --fast tests/scripts/test_guard_incident_command_1378.py tests/scripts/test_guard_judge.py tests/scripts/test_judge_housekeeping.py tests/scripts/test_guard_for_loop_289.py --task T2 --background`

### T3 Wrapped command match · Complexity 3 (O-1) · Est. context 35k
**Owns:** hooks/rewrite-test-runs, tests/scripts/test_rewrite_wrapped_words_1378.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (1 component, about 90 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_call_without_the_test_passes` (setup calls through the wrapper), `test_configured_test_hidden_is_denied` (the test itself in every quoting), `test_word_boundary`
**Test code (verbatim):**
```python
import json

import pytest

from test_rewrite_test_runs import denied, proj, run  # noqa: F401


def configure(proj, test):
    (proj / ".superlite" / "test-cmd.json").write_text(json.dumps({"test": test}))
    return proj


CONFIGS = [
    "maxapp remote --timeout 40 'bun run verify'",
    'maxapp remote --timeout 40 "bun run verify"',
    "maxapp remote 'bun install --frozen-lockfile && bun run verify'",
    "maxapp remote 'cd web; bun run verify'",
    "maxapp remote 'CI=1 bun run verify --ci'",
    "maxapp remote 'bash -lc \"bun run verify\"'",
    "maxapp remote 'bun run verify | tee out.log'",
]


@pytest.mark.parametrize("test", CONFIGS)
@pytest.mark.parametrize("cmd", [
    "maxapp remote --timeout 30 bun install --frozen-lockfile >/dev/null 2>&1",
    "maxapp remote 'bun install' >/dev/null 2>&1 && maxapp remote 'bunx prettier --check . && bun run typecheck && bun run lint'",
    "maxapp remote 'bun install >/dev/null 2>&1 && bunx prettier --check . && bun run typecheck && bun run lint && bun run docs:check'",
    "until maxapp remote 'bun run typecheck'; do sleep 5; done",
])
def test_call_without_the_test_passes(proj, test, cmd):
    r = run(configure(proj, test), cmd)
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)


@pytest.mark.parametrize("test", CONFIGS)
@pytest.mark.parametrize("cmd", [
    "maxapp remote 'bun run verify' >/dev/null",
    'maxapp remote --timeout 40 "bun run verify" >/dev/null 2>&1',
    "maxapp remote bun run verify >/dev/null",
    "maxapp remote 'bun install && bun run verify' >/dev/null",
    "until maxapp remote 'bun run verify'; do sleep 5; done",
])
def test_configured_test_hidden_is_denied(proj, test, cmd):
    denied(run(configure(proj, test), cmd))


@pytest.mark.parametrize("cmd,hit", [
    ("maxapp remote bun run verify:docs >/dev/null", False),
    ("maxapp remote bun run verify>/dev/null", True),
    ("maxapp remote 'bun run verify;true' >/dev/null", True),
])
def test_word_boundary(proj, cmd, hit):
    r = run(configure(proj, CONFIGS[0]), cmd)
    if hit:
        denied(r)
    else:
        assert r.returncode == 0 and r.stderr == "", r.stderr


@pytest.mark.parametrize("cmd", ["maxapp remote ./scripts/ci.sh >/dev/null", "maxapp remote ./scripts/ci.sh slow >/dev/null"])
def test_path_word_stands_alone(proj, cmd):
    denied(run(configure(proj, "maxapp remote './scripts/ci.sh fast'"), cmd))


def test_the_issue_call_passes_with_a_known_inner_runner(proj):
    configure(proj, "maxapp remote --timeout 40 'bun install && bun run test'")
    for cmd in ("maxapp remote --timeout 30 bun install >/dev/null 2>&1", "maxapp remote 'bun install' >/dev/null 2>&1 && maxapp remote 'bun run typecheck'"):
        r = run(proj, cmd)
        assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 change the hook, 4 run it: PASS, 5 run tests/scripts/test_rewrite_hidden_wrapper_1297.py, test_rewrite_hidden_quoted_635.py, test_rewrite_test_runs.py and test_hooks_bash32.py: PASS
**Notes:** in `load_project_runner`, the `known=0` branch that sets `tok`: `rest` is raw JSON text (`\"` for a quote). Drop the quotes (`\"`, `"`, `'`), take the text after the last `&&` or `;` that still holds a word (a trailing separator does not count), then read its words: before the first kept word skip flags, digits, `NAME=value`, and a shell (`bash`, `sh`, `zsh`) whose next word is a flag; keep the first word; a first word holding `/` stands alone; else go on with the next words until a flag, `|`, a redirect, or a word with `{`, `$`, `*`, `?`, `[` or `\`. `tok` is the kept words joined by one blank; none: `wrap=0`, as today. In `proj_hit`, a `tok` hit needs a boundary behind it: a blank, a control character (the `>&` placeholders), one of `" ' ; & | ) > <`, or the end (`" $rem "` already ends in a blank). Change the comment above that block and nothing else in the hook: the runner, wrapper and known-runner checks stay. Bash 3.2, builtins only. Verify: `<abs sl> run_tests --fast tests/scripts/test_rewrite_wrapped_words_1378.py tests/scripts/test_rewrite_hidden_wrapper_1297.py tests/scripts/test_rewrite_hidden_quoted_635.py tests/scripts/test_rewrite_test_runs.py tests/scripts/test_hooks_bash32.py --task T3 --background`

## Review Focus

- Guards (CLI hook: protocol, encoding, state): case-sensitive options under `nocasematch`, JSON-escaped newline before `ps`, value words read as BSD clusters, wrapper and quote forms (T1); the 400-character cut and rows that must not change (T2); quoting forms of the configured command, word boundary, unchanged known-runner and path cases (T3).

## Self-review

- Coverage: #1376 expected (blocked forms, substitute, the issue's test idea) T1; #1378 incident row T2; #1378 "To check" T3 (reproduced, fixed and pinned).
- Types: no task consumes another's output; no shared files; no edges.
