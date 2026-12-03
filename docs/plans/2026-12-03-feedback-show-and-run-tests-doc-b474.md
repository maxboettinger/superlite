# B474: `sl feedback show` (#1496) and the run_tests row's #1491 rule (#1493)

**Goal:** `sl feedback show <id>...` prints feedback entries in full by id or id prefix, `sl feedback list` names it when it cut an entry, and docs/tools.md (run_tests and feedback rows) plus AGENTS.md's triage step document #1491 and the new verb.
**Architecture:** feedback.py gains `cmd_show` (a `show` subparser) built from its existing helpers (`local_entries`, `hosts`, `remote_entries`, `triaged`, `scrub`, `scrub_command`), and `cmd_list` prints one `next:` line when it cut a text. Docs are text inserts into existing rows and lines; a doc pin test holds them.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** .superlite/spec-b474.md
**Detail:** tests
**Wave0:** none
**Coverage:** off
**Read first:** skills/subagent-driven-development/scripts/feedback.py (only: module docstring 1-31, hosts ~141, remote_entries ~168, cmd_list ~472, cmd_mark ~569, main ~606)

## Global constraints

- Files this batch may touch: AGENTS.md, docs/tools.md, skills/subagent-driven-development/scripts/feedback.py, tests/scripts/test_docs_run_tests_1493.py, tests/scripts/test_feedback_show_1496.py. Touch no other file.
- feedback.py style: every code line ends with its `# O(...)` cost comment, every function is fully typed (`uv run ruff check` and `uv run ty check` must pass), stdlib only.
- Keep every existing test green (tests/scripts/test_feedback_*.py included).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b474-feedback-show-and-run-tests-doc/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Ruling: `show` reads this machine's inbox first and the hosts (`--host H`, else `feedback-hosts`) once, only when an id matched nothing locally, as `mark` does (because a local lookup needs no ssh; a prefix that matches one local and one remote entry is then not called ambiguous, the local one wins).
Ruling: `show` prints the entries it found and still exits 2 when any id is unknown or ambiguous, one stderr line per bad id (because it is read-only: the found entries help, the exit code still flags the miss).
Ruling: an ambiguous prefix names at most 5 matching ids, sorted, then ` (+K more)` (because a one-letter prefix can match hundreds).
Ruling: [scope] the skill text that names the verb is AGENTS.md's `- Triage:` step, the agent text that tells agents to check for a duplicate before filing; skills/using-superlite/SKILL.md stays unchanged (its line is about `feedback add`, it sits at its 1,500-character cap and an edit there costs the headless and evals layers).
Ruling: the #1493 sentence goes at the end of the run_tests row, before its closing ` |` (no test pins that end; B67's pin sits mid-row).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  CLI["sl feedback show ID..."] --> SH["cmd_show"]
  SH --> LE["local_entries()"]
  SH -->|"an id matched nothing locally"| RE["remote_entries(host) per hosts()"]
  SH --> TR["triaged()"]
  SH --> OUT["stdout: ## id blocks; stderr: unknown or ambiguous ids, exit 2"]
  LIST["sl feedback list"] --> CL["cmd_list"] -->|"a text was cut"| HINT["last line: next: ... sl feedback show ..."]
```

## File structure

- skills/subagent-driven-development/scripts/feedback.py: `cmd_show`, the `show` subparser, the docstring usage lines, `cmd_list`'s hint line (T1).
- tests/scripts/test_feedback_show_1496.py: T1's tests.
- docs/tools.md: the run_tests row sentence (#1493) and the feedback row's `show` clause (T2).
- AGENTS.md: the triage step names `sl feedback show` (T2).
- tests/scripts/test_docs_run_tests_1493.py: T2's doc pins.

## Task graph

```mermaid
flowchart LR
  T1[feedback show verb and list hint]
  T2[docs run_tests row and feedback show]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 feedback show verb and list hint :t1, 0, 455s
  section lane 2
  T2 docs run_tests row and feedback show :t2, 0, 404s
```

critical path: T1 (7.6 min) · peak width 2 · predicted build 7.6 min · predicted total ≈ 23.5 min

## Feedback

### T1 feedback show verb and list hint · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/feedback.py, tests/scripts/test_feedback_show_1496.py
**Components:** 2
**LOC owned:** 190
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 190 LOC, fast tests)
**Covers:** 2, 3
**Consumes:** feedback.local_entries() -> list[dict[str, Any]] (existing) · feedback.hosts(given: Iterable[str] | None) -> list[str] (existing) · feedback.remote_entries(host: str) -> list[dict[str, Any]] (existing) · feedback.triaged() -> set[str] (existing) · feedback.scrub(text: str) -> str (existing) · feedback.scrub_command(command: str) -> str (existing)
**Produces:** feedback.cmd_show(a: argparse.Namespace) -> int
**Review Focus:** state: `test_show_unknown_and_known` (found entries print, exit 2, stderr names the bad id); `test_show_ambiguous_caps_at_five`; `test_show_local_id_starts_no_ssh`; `test_list_hint_only_when_cut`
**Test code (verbatim):** tests/scripts/test_feedback_show_1496.py

```python
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (Path(__file__).resolve().parents[2] / "skills"
          / "subagent-driven-development" / "scripts" / "feedback.py")
POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="fake ssh is an sh script")
REMOTE_ID = "abcdefabcdef"
LONG = "start " + "word " * 60 + "the end"
HINT = ("next: 1 of 3 entries cut at 100 characters; sl feedback show <id> [<id> ...] prints an entry in full"
        " (an id prefix works)")


def entry(eid, text, kind="bug", **extra):
    return {"v": 1, "id": eid, "date": "2026-12-01T10:00:00Z", "host": "near-box", "kind": kind, "text": text,
            "version": "1.9.2", "harness": "claude-code", "project": "proj-a", "session": "s1", "plan": "", **extra}


FIXTURE = [
    entry("aaa111000001", LONG),
    entry("aaa111000002", "second entry\nwith a second line", kind="idea"),
    entry("bbb222000003", "third entry", kind="auto", tool="guard", command="rm -rf build"),
]


def setup(tmp_path, entries=FIXTURE, triaged=()):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    if triaged:
        (home / "feedback-triaged.json").write_text(json.dumps({"ids": list(triaged)}), encoding="utf-8")
    return home


def run(tmp_path, *args, env=None):
    e = dict(os.environ, SUPERLITE_HOME=str(tmp_path / "home"))
    e.update(env or {})
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=tmp_path, env=e, encoding="utf-8")


def blocks(out):
    return [ln[3:] for ln in out.splitlines() if ln.startswith("## ")]


def fake_ssh(tmp_path, body):
    fake = tmp_path / "fake-ssh"
    fake.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    return fake


def remote_ssh(tmp_path):
    remote = entry(REMOTE_ID, "remote slowness in run_tests", kind="slow", host="mini")
    return fake_ssh(tmp_path, f"case \"$*\" in *mini*) echo '{json.dumps(remote)}';; *) exit 255;; esac\n")


def test_show_one_id_prints_the_entry_in_full(tmp_path):
    setup(tmp_path, triaged=["aaa111000001"])
    r = run(tmp_path, "show", "aaa111000001")
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert lines[0] == "feedback show: 1 entry"
    assert lines[2:7] == ["## aaa111000001", "- kind: bug", "- date: 2026-12-01T10:00:00Z", "- version: 1.9.2",
                          "- status: triaged"]
    for want in ("- host: near-box", "- harness: claude-code", "- project: proj-a", "- session: s1"):
        assert want in lines, want
    assert not any(ln.startswith("- plan:") for ln in lines)
    assert lines[-2:] == ["- text:", LONG]
    assert "…" not in r.stdout


def test_show_several_ids_keep_argument_order(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", "bbb222000003", "aaa111000002")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback show: 2 entries"
    assert blocks(r.stdout) == ["bbb222000003", "aaa111000002"]
    assert r.stdout.count("- status: untriaged") == 2
    assert "- tool: guard" in r.stdout.splitlines() and "- command: rm -rf build" in r.stdout.splitlines()
    assert "second entry\nwith a second line" in r.stdout


def test_show_splits_a_space_joined_argument(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", "aaa111000002 bbb222000003")
    assert r.returncode == 0, r.stderr
    assert blocks(r.stdout) == ["aaa111000002", "bbb222000003"]


def test_show_prefix_and_repeat_print_once(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", "bbb", "bbb222000003")
    assert r.returncode == 0, r.stderr
    assert blocks(r.stdout) == ["bbb222000003"]


def test_show_unknown_id(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", "zzz999")
    assert r.returncode == 2
    assert "feedback show: unknown feedback id zzz999" in r.stderr
    assert blocks(r.stdout) == []


def test_show_unknown_and_known(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", "bbb", "zzz999")
    assert r.returncode == 2
    assert blocks(r.stdout) == ["bbb222000003"]
    assert "feedback show: unknown feedback id zzz999" in r.stderr
    assert "bbb" not in r.stderr


def test_show_ambiguous_prefix(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", "aaa111")
    assert r.returncode == 2
    assert ("feedback show: ambiguous feedback id aaa111: matches 2 entries: aaa111000001, aaa111000002"
            in r.stderr)
    assert blocks(r.stdout) == []


def test_show_ambiguous_caps_at_five(tmp_path):
    setup(tmp_path, [entry(f"ccc00000000{i}", f"entry {i}") for i in range(1, 8)])
    r = run(tmp_path, "show", "ccc")
    assert r.returncode == 2
    assert ("matches 7 entries: ccc000000001, ccc000000002, ccc000000003, ccc000000004, ccc000000005 (+2 more)"
            in r.stderr)


def test_show_no_ids(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", " ")
    assert r.returncode == 2
    assert "feedback show: no feedback ids given" in r.stderr


@POSIX_ONLY
def test_show_reads_a_host_for_an_id_not_found_here(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", REMOTE_ID, "--host", "mini", env={"SUPERLITE_SSH": str(remote_ssh(tmp_path))})
    assert r.returncode == 0, r.stderr
    assert blocks(r.stdout) == [REMOTE_ID]
    assert "- host: mini" in r.stdout.splitlines()
    assert r.stdout.splitlines()[-1] == "remote slowness in run_tests"


@POSIX_ONLY
def test_show_local_id_starts_no_ssh(tmp_path):
    setup(tmp_path)
    fake = fake_ssh(tmp_path, f"touch '{tmp_path / 'ssh-ran'}'\nexit 255\n")
    r = run(tmp_path, "show", "bbb", "--host", "mini", env={"SUPERLITE_SSH": str(fake)})
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / "ssh-ran").exists()


@POSIX_ONLY
def test_show_unknown_names_the_searched_hosts(tmp_path):
    setup(tmp_path)
    fake = fake_ssh(tmp_path, "exit 255\n")
    r = run(tmp_path, "show", "zzz999", "--host", "gone", env={"SUPERLITE_SSH": str(fake)})
    assert r.returncode == 2
    assert "feedback show: unknown feedback id zzz999 (searched hosts: gone)" in r.stderr


def test_list_hint_only_when_cut(tmp_path):
    setup(tmp_path)
    assert run(tmp_path, "list").stdout.splitlines()[-1] == HINT
    setup(tmp_path, [entry("ddd000000001", "short text")])
    out = run(tmp_path, "list").stdout
    assert out.splitlines()[-1].startswith("ddd000000001  ")
    assert "feedback show" not in out


def test_show_is_documented():
    doc = SCRIPT.read_text(encoding="utf-8")
    assert "feedback.py show ID... [--host H]..." in doc
    r = subprocess.run([sys.executable, str(SCRIPT), "show", "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "--host" in r.stdout
```

**Steps:** 1 write the test file above, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** Output shape: line 1 `feedback show: N entry|entries` (`1 entry`, else `N entries`); per entry, in argument order and once each: an empty line, `## <id>`, `- kind: K`, `- date: D`, `- version: V`, `- status: triaged|untriaged`, then `- <key>: <value>` for every other key in stored order whose value is not empty (skip `v`, `id`, `text` and the four above; `command` through `scrub_command`, every other value through `scrub(str(value))`), then `- text:` and the full `scrub(text)` on the following lines. stderr per bad id: `feedback show: unknown feedback id X`, plus ` (searched hosts: a, b)` when hosts were read; `feedback show: ambiguous feedback id X: matches N entries: <up to 5 sorted ids, ", "-joined>` plus ` (+K more)` when N > 5. No id after the split: `feedback show: no feedback ids given`, exit 2. List hint, printed last only when K > 0 texts were cut: `next: K of N entries cut at 100 characters; sl feedback show <id> [<id> ...] prints an entry in full (an id prefix works)`. Docstring usage block: add `feedback.py show ID... [--host H]...` with a two-line description in the existing column layout; the subparser takes `ids` (nargs="+"), `--host` (append) and `--plan` (accepted and ignored, #336).

## Docs

### T2 docs run_tests row and feedback show · Complexity 1 (O-1) · Est. context 30k
**Owns:** docs/tools.md, AGENTS.md, tests/scripts/test_docs_run_tests_1493.py
**Components:** 2
**LOC owned:** 50
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (2 components, about 50 LOC, fast tests)
**Covers:** 1, 4
**Consumes:** none (text inserts; run_tests.py's cause texts exist already)
**Produces:** none (docs and a pin test)
**Review Focus:** `test_run_tests_row_ends_with_the_1491_rule`; `test_feedback_row_names_show_1496`; `test_agents_triage_names_show_1496`
**Test code (verbatim):** tests/scripts/test_docs_run_tests_1493.py

```python
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
AGENTS = (ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines()
RUN_TESTS = (ROOT / "skills" / "subagent-driven-development" / "scripts" / "run_tests.py").read_text(encoding="utf-8")

RT_1491 = ("A test command that exits nonzero while its JUnit report or output holds no failed test is red for every"
           " runner (#1491): one failure names the cause from pytest's own output (`pytest interrupted (exit N): ...`,"
           " `pytest collection error (exit N): ...`, `pytest usage error (exit N): ...`, `pytest internal error"
           " (exit N): ...`), else ``exit code N from `<cmd>`: <last line>``; such a run writes no `verified`"
           " incident, closes no failure and takes no unit stamp; the built-in pytest runner's exit 2 or 3 after its"
           " JUnit report counted a test is such a red result (exit 1), not the no-result stop, which stays for a run"
           " that counted no test.")
FEEDBACK_SHOW = ("`show ID... [--host H]...` (read-only, #1496) prints each entry in full: id, kind, date, version,"
                 " status (`triaged` or `untriaged`), every other stored field and the whole text; an id prefix"
                 " matches, each argument is split on whitespace, this machine's inbox is read first and the hosts"
                 " (each `--host H`, else `feedback-hosts`) only for an id that matched nothing there; an unknown id"
                 " (`feedback show: unknown feedback id X`) or an ambiguous prefix (`feedback show: ambiguous"
                 " feedback id X: matches N entries: ...`) exits 2 after the entries it found are printed; a `list`"
                 " that cut an entry ends with `next: K of N entries cut at 100 characters; sl feedback show <id>"
                 " [<id> ...] prints an entry in full (an id prefix works)`;")
AGENTS_SHOW = ("Before drafting, check each group for a duplicate issue: `sl feedback show <id>...` prints an entry"
               " in full (an id prefix works).")


def row(name):
    return next(l for l in TOOLS if l.startswith(f"| `{name}`"))


def test_run_tests_row_ends_with_the_1491_rule():
    assert row("run_tests").endswith(" (#1413). " + RT_1491 + " |")


def test_run_tests_row_1491_causes_exist_in_run_tests():
    for s in ('f"pytest interrupted (exit {rc}): ', 'f"pytest collection error (exit {rc}): ',
              'f"pytest usage error (exit {rc}): ', 'f"pytest internal error (exit {rc}): ',
              'f"exit code {rc} from `{command}`: {last}"'):
        assert s in RUN_TESTS, s


def test_feedback_row_names_show_1496():
    assert "`(triaged)` marks triaged ones); " + FEEDBACK_SHOW + " `triage --since VERSION`" in row("feedback")


def test_agents_triage_names_show_1496():
    line = next(l for l in AGENTS if l.startswith("- Triage:"))
    assert "sorted by count. " + AGENTS_SHOW + " The repo is public" in line
```

**Steps:** 1 write the test file above, 2 run: FAIL, 3 make the three inserts below, 4 run: PASS
**Notes:** Three inserts, each exactly the test's constant, nothing else changed. (a) docs/tools.md, the line starting `| \`run_tests\` |`: replace its ending `(#1413). |` with `(#1413). ` + RT_1491 + ` |`. (b) docs/tools.md, the line starting `| \`feedback\` |`: replace `\`(triaged)\` marks triaged ones); \`triage --since VERSION\`` with `\`(triaged)\` marks triaged ones); ` + FEEDBACK_SHOW + ` \`triage --since VERSION\``. (c) AGENTS.md, the `- Triage:` line: replace `sorted by count. The repo is public` with `sorted by count. ` + AGENTS_SHOW + ` The repo is public`. The run_tests line is very long: anchor each Edit on the short unique strings named here. Also run tests/scripts/test_docs_tools_1386.py, tests/scripts/test_docs_b67_tools.py and tests/scripts/test_feedback_cli_1388.py after the edit (they pin other parts of these lines).

## Review Focus

Package `feedback` (app type: CLI script; categories: state, input). **Probe entry:** `sl feedback show <prefix>` against a tmp `SUPERLITE_HOME` inbox: an exact id, a prefix, an unknown id, an ambiguous prefix. Package `docs`: no runnable entry (text pins only).

## Self-review

Two independent tasks, no edge: T2's doc text is fixed here verbatim and its tests read only docs and run_tests.py (existing code), so it never runs T1's code; the final review checks the docs against T1's messages. Spec 1 and 4 map to T2, 2 and 3 to T1. No placeholders.
