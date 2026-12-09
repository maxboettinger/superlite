# B525: the research brief check finds prose run steps, names the implementer, and reads ssh only as an instruction (#1677)

**Goal:** `fleet brief check`, `fleet spawn --brief` and `fleet send --brief` warn when a research brief asks in prose to run a script, an interpreter or a build or test tool (python3, node, bash script.sh, pytest, make), the warning names who can run it, and the remote-read warning no longer fires on ssh used as a noun ("web, ssh, git/gh").
**Architecture:** two changes inside `fleet_roles`: `_scan` (behind `brief_commands`) gains prose run steps for interpreters and build or test tools, and the #1610 warning's tail names the implementer; a new `remote_ask` replaces the bare `REMOTE_ASK.search` in `brief_warnings` and counts ssh only in instruction forms.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1677.md (section 1 the issue body, section 2 main's ruling)
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files: skills/subagent-driven-development/scripts/fleet_roles.py, tests/scripts/test_fleet_roles_remote_1385.py, new tests/scripts/test_research_run_steps_1677.py, the `CMD_TAIL` constant of tests/scripts/test_research_bash_check_987.py, docs/fleet.md and the `REMOTE` constant of tests/scripts/test_docs_fleet_1385.py. Never edit any other file.
- Warnings keep their order (web, simulator, remote read, research commands) and their texts, except the #1610 tail (T1) and which ssh words count (T1). `RESEARCH_BASH`, `RESEARCH_DENY`, `research_bash_refusal`, `fleet_research_refusal` and hooks/researcher-bash stay unchanged.
- Every existing test in tests/scripts/test_research_bash_check_987.py, test_fleet_roles_remote_1385.py, test_fleet_roles_brief_1363.py, test_fleet_spawn_brief_rules_1363.py, test_fleet_brief_check_1250.py, test_fleet_spawn_brief_missing_1472.py, test_docs_fleet_1385.py and test_docs_fleet_1386.py stays green; only the two constants named above change.
- Standing note from main, binding: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b525-fleet-lint-run-script-noun/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Understanding: on main (53a83aa6, B523) the W43 brief's backticked `python3 ctxscan.py <files>` already warns, since python3 is on PATH. Three gaps stay. A prose step without backticks (`Run python3 ctxscan.py on the files`, `Run pytest`, `Run make test`, `with python3 ctxscan.py <files>`) gives no warning. The warning says only "run them yourself", while #1677 and main's ruling ask it to name the role that can run them. `REMOTE_ASK` matches every ssh word, so W43's category list "web, ssh, git/gh" warned. Success: the spec's five examples warn in prose, the warning names the implementer, and ssh as a list item or noun prints nothing while every pinned instruction form still warns.

Ruling: warn, never refuse (main's ruling, spec section 2).
Ruling: the warning names the implementer: `sl fleet spawn --role implementer --brief <file>` gives a one-turn worker whose Bash has only the git checkout, restore and stash denies (fleet.py brief-only spawn, B162). The checker's command check is for a reproduction that writes tracked files and answers PASS or FAIL (agents/checker.md), not for numbers (lead's ruling).
Ruling: one tail for every listed command, not a second warning line, so one warning keeps listing every command and its reason; the tag stays `(#1610)` because tests and callers filter on it (lead's ruling).
Ruling: prose runners are a fixed list in code, with no PATH lookup: a run cue or a following script file already marks the run, and a PATH lookup would make the result depend on the machine (lead's ruling).
Ruling: ssh counts in six instruction forms (T1 Notes); a list item, a noun and a negated ssh print nothing. "remote host" keeps counting as a phrase, since it names no tool and the issue names tool words only (lead's ruling).

## Main diagram

```mermaid
flowchart LR
  C["fleet brief check / spawn --brief / send --brief"] -->|"text, role, web, sd"| W["fleet_roles.brief_warnings"]
  W --> R["remote_ask: ssh instruction forms or remote host"]
  W --> B["brief_commands: spans, fence lines, prose run steps"]
  B --> F["fleet_research_refusal per command"]
  R --> L1["warning (#1385)"]
  F --> L2["warning (#1610) naming the implementer"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_roles.py: runner constants, the prose run-step patterns in `_scan`, `remote_ask`, the new #1610 tail in `brief_warnings`.
- tests/scripts/test_research_run_steps_1677.py: prose run steps, nouns, the W43 brief, the tail.
- tests/scripts/test_fleet_roles_remote_1385.py: ssh instruction and noun cases, appended.
- tests/scripts/test_research_bash_check_987.py: `CMD_TAIL` takes the new tail.
- docs/fleet.md: the `Remote systems (#1385)` and `Research commands (#1610)` paragraphs.
- tests/scripts/test_docs_fleet_1385.py: `REMOTE` takes the new paragraph.

## Task graph

```mermaid
flowchart LR
  T1[run steps and ssh instructions]
  T2[fleet docs]
  T3[plan-pass fixes]
  %% taskgraph
  T1 --> T3
  T3 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 run steps and ssh instructions :t1, 0, 914s
  T3 plan-pass fixes :t3, 914, 893s
  T2 fleet docs :t2, 1808, 828s
```

critical path: T1 → T3 → T2 (43.9 min) · peak width 1 · predicted build 43.9 min · predicted total ≈ 70.2 min

## Brief check

### T1 run steps and ssh instructions · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, tests/scripts/test_research_run_steps_1677.py, tests/scripts/test_fleet_roles_remote_1385.py, tests/scripts/test_research_bash_check_987.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Model:** sonnet
**Covers:** 1, 2
**Consumes:** fleet_roles.fleet_research_refusal(command: str) -> str | None (existing) · fleet_roles.brief_commands(text: str) -> list[str] (existing)
**Produces:** fleet_roles.remote_ask(text: str) -> str | None · fleet_roles.brief_commands(text: str) -> list[str] · fleet_roles.brief_warnings(text: str, role: str, web: bool, sd: Path | None = None) -> list[str]
  e.g. remote_ask("Kinds: web, ssh, git/gh.") -> None
  e.g. remote_ask("Read the log over ssh on mxn.") -> "ssh"
  e.g. brief_commands("Run make test, then read the log.") -> ["make test"]
**Review Focus:** encoding: backticks around ssh, CRLF line ends, `ssh` at a list marker; deep: `brief_warnings` on long lines of repeated runners and ssh words grows linearly; negation: "Do not run python3 x.py." stays quiet.
**Test code (verbatim):** new file tests/scripts/test_research_run_steps_1677.py:
```python
"""#1677: the research brief check finds prose run steps of interpreters and build or test tools and names who can run them."""
import time

import pytest
from test_plan_tools import ROOT  # noqa: F401  puts the scripts folder on sys.path
import fleet_roles as fr

TAIL = ("; a fleet research worker runs only git and gh reads, ls, cd and xcrun simctl list and searches with its Grep and Glob tools, "
        "so run them yourself, or spawn an implementer to run them (`sl fleet spawn --role implementer --brief <file>`; its brief names "
        "the output file), and put their output, or a file holding it, into the research brief (#1610)")
HEAD = "warning: the brief asks for commands a research worker cannot run: "
W43 = ("- A starter scanner is at /tmp/t3-subagents/ctxscan.py (`python3 ctxscan.py <files>`). Fix its category rules where they misfile; it is a sketch.\n"
       "- Tool-result characters in main by category: council round or findings files, plan-phase source reads, skill or template reads "
       "(SKILL.md, references/), orientation notes (max-core AGENTS.md, TOOLS.md, environment, workflow, stacks), web, ssh, git/gh, sl output, other.\n")


@pytest.fixture
def no_path(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: None)


@pytest.fixture
def on_path(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n if n in {"python3", "ssh", "git", "ls"} else None)


@pytest.mark.parametrize("text,cmds", [
    ("Run python3 ctxscan.py on the transcript files and report the numbers.", ["python3 ctxscan.py"]),
    ("Measure the context with python3 ctxscan.py <files>.", ["python3 ctxscan.py <files>"]),
    ("Run pytest on tests/scripts and report failures.", ["pytest"]),
    ("Run pytest -q tests/scripts/test_x.py.", ["pytest -q tests/scripts/test_x.py"]),
    ("Run make test, then read the log.", ["make test"]),
    ("Run node bench.js and record the time.", ["node bench.js"]),
    ("Run bash script.sh.", ["bash script.sh"]),
    ("Execute python3 -m pytest -x.", ["python3 -m pytest -x"]),
    ("Invoke cargo test --release once.", ["cargo test --release"]),
    ("Then sh scripts/count.sh <dir> gives the totals.", ["sh scripts/count.sh <dir>"]),
    ("Run the pytest suite.", ["pytest"]),
])
def test_prose_run_steps(no_path, text, cmds):
    assert fr.brief_commands(text) == cmds


@pytest.mark.parametrize("text", [
    "The python3 interpreter and pytest are installed.",
    "Count the make targets and the node modules.",
    "Do not run pytest.",
    "Never run node bench.js.",
    "Do not run python3 x.py.",
    "The pytest run failed in CI.",
    "Read ctxscan.py and explain its python3 rules.",
    "Run each node of the graph once.",
])
def test_tool_nouns_are_not_commands(no_path, text):
    assert fr.brief_commands(text) == []


def test_w43_brief_warns_on_the_script_only(on_path):
    assert fr.brief_warnings(W43, "research", False) == [HEAD + "`python3 ctxscan.py <files>` (not on the allowlist)" + TAIL]


def test_prose_warning_names_the_implementer(no_path):
    got = fr.brief_warnings("Run python3 ctxscan.py on the files.", "research", False)
    assert got == [HEAD + "`python3 ctxscan.py` (not on the allowlist)" + TAIL]


def _best(fn, arg):
    best = None
    for _ in range(3):
        t0 = time.perf_counter()
        fn(arg)
        d = time.perf_counter() - t0
        best = d if best is None else min(best, d)
    return best


@pytest.mark.parametrize("unit,role", [
    ("Run python3 -m x.py --a <b> ./c with node d.js then ", "research"),
    ("Kinds: web, ssh, git/gh; run ssh mac2 and the ssh output.\n", "checker"),
])
def test_scans_are_linear(no_path, unit, role):
    fn = lambda t: fr.brief_warnings(t, role, True)  # noqa: E731
    t1, t2 = _best(fn, unit * 5000 + "\n"), _best(fn, unit * 10000 + "\n")
    assert t2 < 3 * t1 + 0.05 and t2 < 10.0, (t1, t2)
```
Append to tests/scripts/test_fleet_roles_remote_1385.py (it already defines `TXT`):
```python
@pytest.fixture
def no_path(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: None)


@pytest.mark.parametrize("text, hit", [
    ("Read the log over ssh on mxn.", "ssh"),
    ("Fetch it via SSH.", "SSH"),
    ("ssh into mxn and read the log", "ssh"),
    ("SSH to the build host first.", "SSH"),
    ("Then ssh max@mxn uptime.", "ssh"),
    ("Read x on ssh <host>.", "ssh"),
    ("Read the log (`ssh mxn cat /var/log/x`).", "ssh"),
    ("- ssh mxn 'cat /var/log/x'", "ssh"),
    ("```bash\nssh mxn uptime\n```", "ssh"),
])
def test_ssh_instruction_warns(no_path, text, hit):
    assert [w for w in fr.brief_warnings(text, "research", True) if "(#1385)" in w] == [TXT.format(m=hit, r="research")]
    assert fr.remote_ask(text) == hit


@pytest.mark.parametrize("text", [
    "Count tool output by kind (web, ssh, git/gh).",
    "Kinds: web, ssh, git/gh, sl output, other.",
    "Group the ssh output by host.",
    "The brief named ssh only as a noun.",
    "You have no ssh, so read local files.",
    "Do not use ssh.",
    "- ssh output: 4000 characters",
    "ssh, git and web results",
    "The `ssh` category is large.",
])
@pytest.mark.parametrize("role", ["research", "checker"])
def test_ssh_noun_is_quiet(text, role):
    assert [w for w in fr.brief_warnings(text, role, True) if "(#1385)" in w] == []
    assert fr.remote_ask(text) is None
```
In tests/scripts/test_research_bash_check_987.py set `CMD_TAIL` to the `TAIL` string above; change nothing else there.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement, 4 run: PASS (`sl run_tests --fast` on the new file, test_fleet_roles_remote_1385.py, test_research_bash_check_987.py, test_fleet_roles_brief_1363.py, test_fleet_spawn_brief_rules_1363.py, test_fleet_brief_check_1250.py, test_fleet_spawn_brief_missing_1472.py).
**Notes:**
- Runners: interpreters `python`, `python3`, `python3.N` (`python3\.\d+`), `node`, `bun`, `deno`, `ruby`, `perl`, `bash`, `sh`, `zsh`; build and test tools `pytest`, `make`, `npm`, `npx`, `pnpm`, `yarn`, `cargo`, `go`, `swift`, `xcodebuild`, `tox`, `uv`, `uvx`, `bunx`, `maxapp`; subcommands `test`, `build`, `run`, `check`, `lint`, `bench`, `install`. Module constants next to `RUN_STEP`.
- A prose run step: `run`, `execute` or `invoke`, an optional `the` (never `a`, `each` or `all` before a runner), then a runner word. Try it before `RUN_STEP`'s option alternative, so `python3 -m pytest -x` is not cut to `python3 -m`. An interpreter followed by options and a script file word (`_SCRIPT_WORD`, also a bare `bench.js`-style dotted name for `node`, `bun` and `deno`) counts anywhere in prose with no cue. Both are found on the span-blanked line, both skip a clause NEGATION matches (as `RUN_STEP` does), and both feed `hits` in strict and non-strict `_scan`.
- Command text: the runner, then each following word while it is an option (`-x`, `--flag`, `--flag=v`), a path or dotted name (trailing `.,;:` dropped), a `<placeholder>`, the module word right after `-m`, or, only as the first word after a build or test tool, one subcommand. `Run pytest on tests/scripts` gives `pytest`.
- Tail: `brief_warnings` ends the #1610 warning with `TAIL` exactly as in the test.
- `remote_ask(text)`: the matched text of the first remote-read request, else None. The ssh word keeps `REMOTE_ASK`'s boundaries (not `.ssh`, `sshd`, `ssh-agent`, `--ssh`; case kept as written). An ssh counts when its clause is not negated (`NEGATION` on the text before it back to the sentence end) and one of these holds: 1 `ssh://`; 2 it is the first word of a backticked span of two or more words or of a shell fence line, with no PATH lookup; 3 the word before it (backticks ignored) is run, use, using, via, over, through, with, execute, invoke, then or after; 4 the next word is into, to or onto; 5 the next word is host-shaped: holds `@`, a digit or a dot, is a `<placeholder>` or an option; 6 it starts a line (after a list marker) or a sentence (after `.`, `;`, `!`, `?` or `:` and a space) and the next word does not end in `:`. `remote host` (any case) counts as now. `brief_warnings` calls `remote_ask` for research and checker briefs and keeps the warning text.
- Linear time: every check reads a bounded window around each ssh or runner word; no nested quantifiers over the line.

### T3 plan-pass fixes · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet_roles.py, tests/scripts/test_research_run_steps_1677.py, tests/scripts/test_fleet_roles_remote_1385.py, tests/scripts/test_research_bash_check_987.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Covers:** 1
**Consumes:** fleet_roles.remote_ask(text: str) -> str | None (T1) · fleet_roles.brief_commands(text: str) -> list[str] (T1)
**Produces:** none (fixes T1's fleet_roles.remote_ask and fleet_roles.brief_commands in place)
**Review Focus:** deep: `remote_ask` on one long line of ssh nouns grows linearly; encoding: a span `ssh output` in backticks.
**Test code (verbatim):** append to tests/scripts/test_research_run_steps_1677.py (add `from test_fleet import world  # noqa: F401` to its imports):
```python
@pytest.mark.parametrize("text", ["Run node health checks.", "Run go fast."])
def test_ambiguous_runner_alone_is_a_noun(no_path, text):
    assert fr.brief_commands(text) == []


def test_w43_brief_warns_without_python3_on_path(no_path):
    assert fr.brief_warnings(W43, "research", False) == [HEAD + "`python3 ctxscan.py <files>` (not on the allowlist)" + TAIL]


def test_path_argument_counts_mid_clause(no_path):
    assert fr.brief_commands("Run pytest -q tests/a.py and report.") == ["pytest -q tests/a.py"]


def test_brief_check_cli_warns_on_prose_run_and_not_on_ssh_noun(world, capsys, no_path):
    import fleet
    (world.sd / "briefs").mkdir(exist_ok=True)
    b = world.sd / "briefs" / "R1.md"
    b.write_text(f"Output: {world.sd}/briefs/R1-out.md\nRun python3 ctxscan.py on the transcripts.\nCount tool output by kind (web, ssh, git/gh).\n")
    assert fleet.main(["brief", "check", str(b), "--role", "research", "--plan", str(world.sd)]) == 0
    err = capsys.readouterr().err
    assert "(#1610)" in err and "`python3 ctxscan.py`" in err and "--role implementer" in err and "(#1385)" not in err
```
Append to tests/scripts/test_fleet_roles_remote_1385.py:
```python
@pytest.mark.parametrize("text", ["Please ssh mxn and read the log.", "ssh mxn uptime", "First ssh mxn, then read /var/log/x."])
def test_ssh_plain_host_instruction_warns(no_path, text):
    assert fr.remote_ask(text) == "ssh"


@pytest.mark.parametrize("text", [
    "SSH output was truncated.",
    "- ssh output by host",
    "The `ssh output` category grew.",
    "ssh sessions are counted per host.",
    "Sum the ssh calls.",
])
def test_ssh_compound_noun_is_quiet(text):
    assert fr.remote_ask(text) is None


@pytest.mark.parametrize("text", [
    "Count tool output by kind (web, ssh, git/gh).",
    "Group the ssh output by host.",
    "The brief named ssh only as a noun.",
    "SSH output was truncated.",
])
def test_ssh_noun_brief_has_no_warning_at_all(monkeypatch, text):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n if n in {"ssh", "git", "ls"} else None)
    assert fr.brief_warnings(text, "research", False) == []


def test_remote_ask_is_linear_on_one_long_line():
    import time

    def best(t):
        b = None
        for _ in range(3):
            t0 = time.perf_counter()
            assert fr.remote_ask(t) == "ssh"
            d = time.perf_counter() - t0
            b = d if b is None else min(b, d)
        return b

    make = lambda n: "web, ssh, git/gh, the ssh output, " * n + "then ssh mac2"  # noqa: E731
    t1, t2 = best(make(5000)), best(make(10000))
    assert t2 < 3 * t1 + 0.05 and t2 < 10.0, (t1, t2)
```
In tests/scripts/test_research_bash_check_987.py change line 338 to `    ("Run pytest -q tests/a.py and report.", ["pytest -q tests/a.py"]),`; change nothing else there.
**Steps:** 1 append the tests and change line 338, 2 run: FAIL, 3 implement, 4 run: PASS (`sl run_tests --fast` on the four owned test files plus test_fleet_roles_brief_1363.py, test_fleet_spawn_brief_rules_1363.py, test_fleet_brief_check_1250.py, test_fleet_spawn_brief_missing_1472.py).
**Notes:**
- `_runner_text`: a path or dotted name after any runner counts wherever it stands; drop the clause-end condition for build and test tools.
- `_scan`, strict span branch: a span whose first word is an interpreter (`_INTERP`) and whose next non-option word is a script file counts with no run cue and no PATH lookup, like a prose `INTERP_SCRIPT` match.
- `_ssh_counts`: add `please` and `first` to `_ASK_BEFORE`. New constant `SSH_NOUNS` (output, outputs, session, sessions, call, calls, command, commands, key, keys, config, connection, connections, access, traffic, tunnel, tunnels, server, client, agent, port, result, results, log, logs, read, reads, category, categories, usage, error, errors, transcript, transcripts, is, was, are, were, has, had, only, as, also): when the next word, lowercased with trailing `.,;:)` dropped, is in it, the span rule, the host-shaped rule and the line or sentence start rule do not count; the `ssh://`, cue and into/to/onto rules still do.
- Linear time: never slice or match `line[:s]` per ssh word; test the line-start rule on at most the 12 characters before ssh (a list marker, `$ ` and spaces), and keep every other window bounded.

## Docs

### T2 fleet docs · Complexity 1 (O-1) · Est. context 25k
**Owns:** docs/fleet.md, tests/scripts/test_docs_fleet_1385.py
**Components:** 1
**LOC owned:** 6
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** 1
**Consumes:** none (prose only)
**Produces:** none (docs)
**Review Focus:** none (prose; the pinned paragraph test and the research-commands test hold it)
**Test code (verbatim):** in tests/scripts/test_docs_fleet_1385.py set `REMOTE` to the new `Remote systems (#1385)` paragraph below, as one string, `test_remote_paragraph` and `test_brief_only_tools` then assert it. Append to that file:
```python
def test_research_commands_name_prose_runs_and_the_implementer():
    para = next(p for p in DOC.split("\n\n") if p.startswith("Research commands (#1610):"))
    assert "(`with python3 ctxscan.py <files>`)" in para and "`sl fleet spawn --role implementer --brief <file>`" in para
```
**Steps:** 1 replace the paragraph and the constant, 2 run `sl run_tests --fast tests/scripts/test_docs_fleet_1385.py tests/scripts/test_docs_fleet_1386.py`: PASS.
**Notes:**
- In docs/fleet.md replace the whole `Remote systems (#1385):` paragraph with this one line:
  Remote systems (#1385): research workers and checkers cannot read a remote system: they have no ssh, and a query to another host or a remote data store is refused (a refusal shows only in the report after the turn). The coordinator gathers that data itself and puts it, or a local file holding it, into the brief. For a research or checker brief that asks to run ssh or names a remote host, `fleet brief check`, `fleet spawn --brief` and `fleet send --brief` print `warning: the brief asks for a remote read ('<match>') but a <role> worker cannot read a remote system ...` on stderr; the brief still goes out. An ssh asks for a run in an `ssh://` URL, as the first word of a backticked command or a shell fence line, after run, use, using, via, over, through, with, execute, invoke, then, after, please or first, before into, to or onto, before a host-shaped word (`user@host`, a word holding a digit or a dot, a `<placeholder>` or an option), and at the start of a line or sentence before a word that does not end in a colon. An ssh in a list (`web, ssh, git/gh`), an ssh before a noun such as output, session, key, log or command (`the ssh output`, `SSH output was truncated`) and a negated one (`no ssh`, `do not use ssh`) print nothing (#1677).
- At the end of the `Research commands (#1610):` paragraph append, after its last sentence and one space:
  A prose step also counts an interpreter or a build or test tool right after run, execute or invoke, with an optional `the` between: python, python3, python3.N, node, bun, deno, ruby, perl, bash, sh, zsh, pytest, make, npm, npx, pnpm, yarn, cargo, go, swift, xcodebuild, tox, uv, uvx, bunx and maxapp; go, make, sh, swift, uv, node, perl, zsh and bun count there only with an argument (an option, a path, a script, a placeholder or a subcommand), since alone they read as nouns (`Run node health checks`). An interpreter followed by a script file counts anywhere in prose (`with python3 ctxscan.py <files>`) and in a backticked span with no PATH lookup; a tool name with neither stays a noun (#1677). The warning names who can run them: the coordinator, or an implementer spawned with `sl fleet spawn --role implementer --brief <file>` whose brief names the output file; that file then goes into the research brief (#1677).

## Review Focus

Package brief check: library; categories encoding, deep. Risks: false warnings on tool names used as nouns (the parametrized negatives), a negated run step that still warns, the arg walk swallowing sentence words or a trailing period, regex backtracking on long lines.
**Probe entry:** call=fleet_roles.brief_commands

## Self-review

Coverage: spec 1's first bullet is T1 (run steps, tail) and T2 (docs); its second bullet is T1 (`remote_ask`) and T2; spec 2 is the tail ruling. No placeholders. T1's Produces matches T2's docs text: the tail, the runner list and the six ssh forms. Edge T1 to T2: the docs describe T1's behaviour. No two tasks share a file.
