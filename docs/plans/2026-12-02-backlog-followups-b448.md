# B448: sl backlog followups drafts, lints, files and marks owed follow-ups; owed --drop (#1411)

**Goal:** `sl backlog followups` drafts one issue per open follow-up of the round, leaves out another repository's, refuses a draft holding private text (the #1388 lint), prints by default and with `--file` files each clean draft through `gh issue create` and marks it filed; `sl backlog owed --drop ID [ID ...] --reason TEXT` closes an item that needs no issue; `--filed` takes several `ID=KEY` pairs per flag.
**Architecture:** backlog.py keeps `owed` (new `_mark_dropped`, a `dropped` key on dropped items, the `dropped:` listing) and gains the `followups` subparser, which lazily calls the new module backlog_followups.py (title, other-repository test, draft, lint, `gh issue create`, marking through `backlog._mark_filed`). backlog_state `_undone_ids` skips dropped steps; backlog_undo `CLEARED` gains `dropped`. Docs: one docs/tools.md row, one sentence each in SDD backlog.md and backlog-main.md.
**Tech stack:** Python 3 stdlib (argparse, re, subprocess), pytest via `sl run_tests`; `uv run ty check` must stay clean.
**Spec:** .superlite/spec-1411.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/backlog.py, backlog_state.py, backlog_undo.py, the new backlog_followups.py, docs/tools.md (append-only: add the one row, never edit other rows), skills/subagent-driven-development/backlog.md, skills/subagent-driven-development/backlog-main.md (add sentences only; tests/scripts/test_backlog_rules_split_684.py pins every existing sentence), the new tests/scripts/test_backlog_owed_drop_1411.py, tests/scripts/test_backlog_followups_1411.py, tests/scripts/test_docs_followups_1411.py. Never edit feedback.py, feedback_privacy.py (import only), backlog_brief.py, fleet*.py, run_tests.py, commands/backlog.md.
- Every product line keeps this repo's `# O(...)` complexity comment style; a new module gets a docstring naming #1411.
- Existing outputs stay byte-identical when nothing is dropped: the `owed:` header and its hint (tests/scripts/test_backlog_owed_1389.py and test_backlog_owed_done_1377.py pin them) and the `owed_items` dict shape (no `dropped` key on an item that is not dropped).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b448-backlog-followups-drafts-owed-drop/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Rulings (lead's, AI orchestrator):
Ruling: `followups` prints by default and is read-only, so any session may run it; `--file` is main only (`refused: sl backlog followups --file runs only in the main session`), files GitHub issues only (a Jira backlog is refused, its drafts print) and needs backlog.json `repo` (because a lead's auto mode denies outside writes, #815, and `gh issue create` needs a repository).
Ruling: a draft's title is the follow-up's first sentence (up to `.`, `!` or `?` before a blank or the end; the end mark dropped), cut at a whole word to 80 characters with `...`; its body is the full text, a blank line and `Follow-up from superlite batch B1 (PR #12, version 1.7.40), owed item B1.f1.` (a missing PR or version is left out of the parentheses) (because the issue asks for the batch, PR and version and leads write each follow-up as one self-contained line).
Ruling: the privacy lint (`feedback_privacy.private_hits` with `private_names(repo)` and `allowed(--allow)`) runs over the follow-up text, which holds the title; the generated footer holds no free text and is not linted; a hit refuses the draft whatever the repository's visibility (because a lead wrote the text unchecked; `--allow TEXT` drops a false hit; unlike `sl feedback file`, no private-repo exception).
Ruling: a follow-up whose text starts `other repository <name>:` (any case) is left out with one line naming `owed --drop` (the documented prefix, main's ruling).
Ruling: each issue is marked right after gh created it, by `backlog._mark_filed` under the state lock, so a later failure keeps earlier marks; gh output without `/issues/<n>` is reported and left unmarked; exit 1 when a filing failed, else 2 when a draft was refused, else 0.
Ruling: `owed --drop` takes any owed kind, several ids and one `--reason` (whitespace collapsed, 1 to 300 characters), main only, all marks of one call in one locked write; listing precedence filed, then done, then dropped; the header adds `, N dropped` only when N > 0, so its hint stays unchanged.
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  O["sl backlog owed"] --> I["backlog.owed_items(data)"]
  D["owed --drop IDS --reason R"] --> MD["_mark_dropped: batch.dropped"]
  F["sl backlog followups [--file]"] --> BF["backlog_followups.cmd_followups"]
  BF --> I
  BF --> L["feedback_privacy.private_hits"]
  BF --> G["create_issue: gh issue create"]
  G --> MF["backlog._mark_filed: batch.filed"]
```

## File structure

- skills/subagent-driven-development/scripts/backlog.py: `owed` flags, `_mark_dropped`, `dropped` on items, listing, `followups` subparser, docstring (T1).
- skills/subagent-driven-development/scripts/backlog_state.py: `_undone_ids` skips dropped steps (T1).
- skills/subagent-driven-development/scripts/backlog_undo.py: `CLEARED` gains `dropped` (T1).
- tests/scripts/test_backlog_owed_drop_1411.py: T1's tests.
- skills/subagent-driven-development/scripts/backlog_followups.py: drafts, lint, filing (T2).
- tests/scripts/test_backlog_followups_1411.py: T2's tests.
- docs/tools.md, skills/subagent-driven-development/backlog.md, skills/subagent-driven-development/backlog-main.md, tests/scripts/test_docs_followups_1411.py: T3.

## Task graph

```mermaid
flowchart LR
  T1[owed drop and filed pairs]
  T2[followups drafts and filing]
  T3[docs for followups and drop]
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
  T1 owed drop and filed pairs :t1, 0, 873s
  T2 followups drafts and filing :t2, 873, 890s
  section lane 2
  T3 docs for followups and drop :t3, 0, 816s
```

critical path: T1 → T2 (29.4 min) · peak width 2 · predicted build 29.4 min · predicted total ≈ 51.9 min

## Backlog owed

### T1 owed drop and filed pairs · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/backlog.py, skills/subagent-driven-development/scripts/backlog_state.py, skills/subagent-driven-development/scripts/backlog_undo.py, tests/scripts/test_backlog_owed_drop_1411.py
**Components:** 2
**LOC owned:** 80
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 80 LOC, fast tests)
**Covers:** 2
**Consumes:** none (backlog.cmd_followups imports backlog_followups by name at call time; T2 builds that module)
**Produces:** backlog.owed_items(data: dict) -> list · backlog.cmd_followups(a: argparse.Namespace) -> int
e.g. owed_items({"round": ["B1"], "batches": [{"id": "B1", "state": "shipped", "followups": ["fix a", "fix b"], "dropped": {"f2": "dup"}}]}) -> [{"id": "B1.f1", "batch": "B1", "kind": "follow-up", "text": "fix a", "filed": None, "done": False}, {"id": "B1.f2", "batch": "B1", "kind": "follow-up", "text": "fix b", "filed": None, "done": False, "dropped": "dup"}]
**Review Focus:** CLI protocol and state: `test_drop_refusals_write_nothing` (each refusal exit 2, backlog.json bytes unchanged), `test_mixed_marks_are_one_write` (a bad `--drop` id also drops the valid `--filed` mark of that call), `test_owed_header_keeps_its_shape_without_drops`
**Test code (verbatim):** tests/scripts/test_backlog_owed_drop_1411.py:
```python
"""sl backlog owed --drop ID --reason R closes an item without an issue; --filed takes several ID=KEY pairs (#1411)."""
import pytest

from backlog_fixtures import APPROVED, batch
from test_backlog_cli import bk, cli, load  # noqa: F401
import backlog as bl
import backlog_state as bs
import backlog_undo

HINT = " (sl backlog owed --filed ID=KEY marks one filed, --done ID marks a left-undone step done)\n"


@pytest.fixture(autouse=True)
def main_session(monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False)


def seed(bk, *batches):
    d = {**bs.default(), "repo": "o/r", "batches": list(batches), "approved_ship": APPROVED, "round": [b["id"] for b in batches]}
    bs.update(bs.path(bk.root), lambda cur: cur.update(d))


def two(bk):
    seed(bk, batch("B1", ["B1.py"], "shipped", followups=["fix a", "other repository pix: add b"], unverified=["check c (#3)"]),
         batch("B2", ["B2.py"], "shipped", undone=["main runs this: x", "main runs this: y"]))


def test_drop_marks_items_with_reason(bk, capsys):
    two(bk)
    rc, out = cli(capsys, "owed", "--drop", "B1.f2", "b2.D1", "--reason", "  the user   takes it ")
    assert rc == 0
    assert out == ("dropped: B1.f2: the user takes it\ndropped: B2.d1: the user takes it\n"
                   "owed: 3 open, 0 filed, 0 done, 2 dropped" + HINT
                   + "B1.u1 unverified: check c (#3)\nB1.f1 follow-up: fix a\nB2.d2 left undone: main runs this: y\n"
                   "dropped:\nB1.f2 follow-up: other repository pix: add b -> dropped: the user takes it\n"
                   "B2.d1 left undone: main runs this: x -> dropped: the user takes it\n")
    assert bs.batch(load(bk), "B1")["dropped"] == {"f2": "the user takes it"}
    assert bs.batch(load(bk), "B2")["dropped"] == {"d1": "the user takes it"}


def test_owed_header_keeps_its_shape_without_drops(bk, capsys):
    two(bk)
    assert cli(capsys, "owed")[1].splitlines()[0] == "owed: 5 open, 0 filed, 0 done" + HINT.rstrip("\n")


@pytest.mark.parametrize("argv,line", [
    (["--drop", "B1.f1"], "--drop needs --reason TEXT"),
    (["--drop", "B1.f1", "--reason", "   "], "--drop needs --reason TEXT"),
    (["--reason", "x"], "--reason goes with --drop"),
    (["--drop", "B1.f1", "--reason", "x" * 301], "--reason takes 1 to 300 characters"),
    (["--drop", "B1.f9", "--reason", "x"], "unknown item B1.f9; sl backlog owed lists the ids"),
])
def test_drop_refusals_write_nothing(bk, capsys, argv, line):
    two(bk)
    before = bs.path(bk.root).read_bytes()
    assert cli(capsys, "owed", *argv) == (2, f"refused: {line}\n")
    assert bs.path(bk.root).read_bytes() == before


def test_mixed_marks_are_one_write(bk, capsys):
    two(bk)
    before = bs.path(bk.root).read_bytes()
    assert cli(capsys, "owed", "--filed", "B1.f1=#10", "--drop", "B1.f9", "--reason", "x")[0] == 2
    assert bs.path(bk.root).read_bytes() == before


def test_drop_in_fleet_worker_refused(bk, capsys, monkeypatch):
    two(bk)
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "1")
    assert cli(capsys, "owed", "--drop", "B1.f1", "--reason", "x") == (
        2, "refused: sl backlog owed --drop runs only in the main session\n")


def test_filed_takes_several_pairs(bk, capsys):
    two(bk)
    rc, out = cli(capsys, "owed", "--filed", "B1.f1=#10", "B1.u1=11", "--filed", "b2.d1=PIX-3")
    assert rc == 0
    assert out.startswith("filed: B1.f1 -> #10\nfiled: B1.u1 -> #11\nfiled: B2.d1 -> PIX-3\n"
                          "owed: 2 open, 3 filed, 0 done" + HINT)
    assert bs.batch(load(bk), "B1")["filed"] == {"f1": "#10", "u1": "#11"}


def test_filed_wins_over_dropped_in_the_listing(bk, capsys):
    two(bk)
    assert cli(capsys, "owed", "--drop", "B1.f1", "--reason", "dup")[0] == 0
    rc, out = cli(capsys, "owed", "--filed", "B1.f1=#4")
    assert rc == 0 and "dropped:" not in out and "B1.f1 follow-up: fix a -> #4\n" in out


def test_owed_items_names_dropped_only_when_dropped():
    d = {"round": ["B1"], "batches": [{"id": "B1", "state": "shipped", "followups": ["fix a", "fix b"], "dropped": {"f2": "dup"}}]}
    assert bl.owed_items(d) == [
        {"id": "B1.f1", "batch": "B1", "kind": "follow-up", "text": "fix a", "filed": None, "done": False},
        {"id": "B1.f2", "batch": "B1", "kind": "follow-up", "text": "fix b", "filed": None, "done": False, "dropped": "dup"}]


def test_dropped_undone_step_leaves_the_undone_count():
    b = {"id": "B2", "undone": ["x", "y", "z"], "undone_done": ["z"], "dropped": {"d1": "r"}}
    assert bs._undone_ids(b) == ["B2.d2"]


def test_reset_clears_dropped():
    assert "dropped" in backlog_undo.CLEARED


def test_followups_is_a_subcommand(capsys):
    with pytest.raises(SystemExit):
        bl.main(["followups", "--help"])
    out = capsys.readouterr().out
    assert "--file" in out and "--allow TEXT" in out
```
**Steps:** 1 write the test file, 2 run: FAIL, 3 implement, 4 run: PASS, also tests/scripts/test_backlog_owed_1389.py, test_backlog_owed_done_1377.py and the backlog test files `--affected` finds.
**Notes:** `cmd_owed` checks arguments before the main-only check: `--reason` without `--drop` refuses `--reason goes with --drop`; `--drop` with a blank or missing reason refuses `--drop needs --reason TEXT`; a reason over 300 characters after `" ".join(reason.split())` refuses `--reason takes 1 to 300 characters`; each prints `refused: <text>` and returns 2. The main-only name is `owed --filed`, else `owed --done`, else `owed --drop`. One `_main_only` call runs `_mark_filed`, `_mark_done` and the new `_mark_dropped(bs, data, ids, reason) -> str` in that order (messages joined, one per line; `dropped: <ID>: <reason>`, unknown id raises the same ValueError text as `_mark_done`), so any ValueError writes nothing. argparse: `--filed` and `--drop` are `action="extend", nargs="+"`; `--reason` has `metavar="TEXT"`; the owed help names `--drop ID --reason TEXT`. The listing: `todo` excludes dropped items; after the `done:` block a `dropped:` block lists each dropped item that is neither filed nor done as `<line> -> dropped: <reason>`. The `followups` subparser: help `draft each open follow-up of this round as an issue; --file files the clean drafts and marks each filed (main only)`, `--file` (store_true), `--allow` (`action="append"`, `metavar="TEXT"`, help `a text the privacy lint does not count (repeatable)`), `set_defaults(fn=cmd_followups)` where `cmd_followups(a)` imports backlog_followups lazily and returns its `cmd_followups(a)`; add it to the `--plan` suppress loop. Append to the module docstring: `followups drafts each open follow-up as an issue (privacy lint, --file files and marks it, #1411); owed --drop ID --reason R closes an item without an issue and --filed takes several ID=KEY pairs (#1411)`.

## Followups

### T2 followups drafts and filing · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/backlog_followups.py, tests/scripts/test_backlog_followups_1411.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 140 LOC, fast tests)
**Covers:** 1
**Consumes:** backlog.owed_items(data: dict) -> list (T1) · backlog._mark_filed(bs, data: dict, marks: list) -> str (existing) · backlog._root() -> Path (existing) · feedback_privacy.private_hits(text: str, names, hosts, allow) -> list (existing) · feedback_privacy.private_names(repo: str | None) -> tuple (existing) · feedback_privacy.allowed(given) -> list (existing) · feedback_privacy.NOT_READ (existing)
**Produces:** backlog_followups.title_of(text: str, limit: int = 80) -> str · backlog_followups.other_repository(text: str) -> str | None · backlog_followups.draft(item: dict, b: dict) -> dict · backlog_followups.create_issue(repo: str, title: str, body: str) -> str · backlog_followups.cmd_followups(a: argparse.Namespace) -> int
**Review Focus:** CLI protocol, encoding, state: `test_private_path_refused_with_lint_line` (refused in both modes, nothing created, nothing marked), `test_gh_failure_leaves_the_item_open` (exit 1, no mark), `test_unparsable_gh_output_is_not_marked`, `test_file_refusals` (fleet worker, Jira, no repo: exit 2, gh never called), `test_create_issue_runs_gh` (body on stdin, never in argv)
**Test code (verbatim):** tests/scripts/test_backlog_followups_1411.py:
```python
"""sl backlog followups drafts each open follow-up as an issue, lints it, files it with --file and marks it (#1411)."""
import os
import stat

import pytest

from backlog_fixtures import APPROVED, batch
from test_backlog_cli import bk, cli, load  # noqa: F401
import backlog_followups as bf
import backlog_state as bs
import feedback_privacy as fp

REAL_CREATE = bf.create_issue
NOTHING = "; nothing filed (sl backlog followups --file files the clean drafts and marks each filed)\n"
TWO = ["Add a --json flag to owed. Main reads it.", "other repository pix: add a flag"]
BODY = "Add a --json flag to owed. Main reads it.\n\nFollow-up from superlite batch B1 (PR #12, version 1.7.40), owed item B1.f1."
DRAFT = "--- B1.f1 draft\ntitle: Add a --json flag to owed\nbody:\n" + BODY + "\n"
LEFT = "B1.f2 left out: other repository pix; the user files it there, then sl backlog owed --drop B1.f2 --reason TEXT\n"
REFUSED = ('B1.f1 refused: home path "/Users/someone", project "zebra-app"; file it by hand without them, '
           'then sl backlog owed --filed B1.f1=KEY, or pass --allow TEXT for a false hit\n')


@pytest.fixture(autouse=True)
def created(monkeypatch, tmp_path):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(fp, "private_names", lambda repo: (["zebra-app"], ["devbox"]))
    calls = []

    def create(repo, title, body):
        calls.append((repo, title, body))
        return f"https://github.com/{repo}/issues/77"
    monkeypatch.setattr(bf, "create_issue", create)
    return calls


def seed(bk, *batches, **kw):
    d = {**bs.default(), "repo": "o/r", "batches": list(batches), "approved_ship": APPROVED,
         "round": [b["id"] for b in batches], **kw}
    bs.update(bs.path(bk.root), lambda cur: cur.update(d))


def shipped(followups, **kw):
    return batch("B1", ["B1.py"], "shipped", pr=12, version="1.7.40", followups=followups, **kw)


def test_two_followups_one_other_repository_print_one_draft(bk, capsys, created):
    seed(bk, shipped(TWO))
    assert cli(capsys, "followups") == (0, DRAFT + LEFT + "followups: 1 drafted, 0 refused, 1 left out" + NOTHING)
    assert created == [] and "filed" not in bs.batch(load(bk), "B1")


def test_file_creates_one_issue_and_marks_it(bk, capsys, created):
    seed(bk, shipped(TWO))
    assert cli(capsys, "followups", "--file") == (0, "filed: B1.f1 -> #77 (https://github.com/o/r/issues/77)\n"
                                                  + LEFT + "followups: 1 filed, 0 refused, 1 left out, 0 failed\n")
    assert created == [("o/r", "Add a --json flag to owed", BODY)]
    assert bs.batch(load(bk), "B1")["filed"] == {"f1": "#77"}
    assert cli(capsys, "followups", "--file") == (0, LEFT + "followups: 0 filed, 0 refused, 1 left out, 0 failed\n")
    assert len(created) == 1


def test_private_path_refused_with_lint_line(bk, capsys, created):
    seed(bk, shipped(["Fix the hook in /Users/someone/x for zebra-app."]))
    assert cli(capsys, "followups") == (2, REFUSED + "followups: 0 drafted, 1 refused, 0 left out" + NOTHING)
    assert cli(capsys, "followups", "--file") == (2, REFUSED + "followups: 0 filed, 1 refused, 0 left out, 0 failed\n")
    assert created == [] and "filed" not in bs.batch(load(bk), "B1")


def test_allow_drops_a_false_hit(bk, capsys):
    seed(bk, shipped(["Rename zebra-app in the docs"]))
    rc, out = cli(capsys, "followups", "--allow", "zebra-app")
    assert rc == 0 and out.startswith("--- B1.f1 draft\ntitle: Rename zebra-app in the docs\n")


def test_filed_and_dropped_items_are_not_drafted(bk, capsys):
    seed(bk, shipped(["fix a", "fix b", "fix c"], filed={"f1": "#5"}, dropped={"f2": "dup"}))
    rc, out = cli(capsys, "followups")
    assert rc == 0 and out.startswith("--- B1.f3 draft\n") and "B1.f1" not in out and "B1.f2" not in out


def test_none_open(bk, capsys):
    seed(bk, shipped([], unverified=["check b (#3)"]))
    assert cli(capsys, "followups") == (0, "followups: none open in this round\n")


def test_jira_backlog_still_prints_drafts(bk, capsys):
    seed(bk, shipped(["fix a"]), source={"tracker": "jira"})
    rc, out = cli(capsys, "followups")
    assert rc == 0 and out.startswith("--- B1.f1 draft\ntitle: fix a\n")


@pytest.mark.parametrize("env,kw,line", [
    ({"SUPERLITE_FLEET_WORKER": "1"}, {}, "sl backlog followups --file runs only in the main session"),
    ({}, {"source": {"tracker": "jira"}},
     "followups --file files GitHub issues; this backlog reads Jira: file each draft there, then sl backlog owed --filed ID=KEY"),
    ({}, {"repo": ""}, "no repository in backlog.json; run sl backlog plan first"),
])
def test_file_refusals(bk, capsys, created, monkeypatch, env, kw, line):
    seed(bk, shipped(TWO), **kw)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert cli(capsys, "followups", "--file") == (2, f"refused: {line}\n")
    assert created == []


def test_gh_failure_leaves_the_item_open(bk, capsys, monkeypatch):
    seed(bk, shipped(["fix a"]))

    def boom(repo, title, body):
        raise RuntimeError("gh issue create failed: boom")
    monkeypatch.setattr(bf, "create_issue", boom)
    assert cli(capsys, "followups", "--file") == (
        1, "B1.f1 not filed: gh issue create failed: boom\nfollowups: 0 filed, 0 refused, 0 left out, 1 failed\n")
    assert "filed" not in bs.batch(load(bk), "B1")


def test_unparsable_gh_output_is_not_marked(bk, capsys, monkeypatch):
    seed(bk, shipped(["fix a"]))
    monkeypatch.setattr(bf, "create_issue", lambda repo, title, body: "created")
    assert cli(capsys, "followups", "--file") == (
        1, "B1.f1 filed: created; not marked (no issue number in gh's output)\n"
           "followups: 0 filed, 0 refused, 0 left out, 1 failed\n")
    assert "filed" not in bs.batch(load(bk), "B1")


def test_title_of():
    assert bf.title_of("Add a --json flag to owed. Main reads it.") == "Add a --json flag to owed"
    assert bf.title_of("fix a") == "fix a"
    assert bf.title_of("see backlog.md for it") == "see backlog.md for it"
    long = bf.title_of("word " * 40)
    assert long.endswith("...") and len(long) <= 80 and " ..." not in long


def test_other_repository():
    assert bf.other_repository("other repository piX: add a flag") == "piX"
    assert bf.other_repository("Other Repository pix-app : x") == "pix-app"
    assert bf.other_repository("fix the other repository: x") is None


def test_draft_without_pr_or_version():
    item = {"id": "B3.f1", "batch": "B3", "kind": "follow-up", "text": "fix a", "filed": None, "done": False}
    assert bf.draft(item, {"id": "B3", "pr": None, "version": None}) == {
        "id": "B3.f1", "title": "fix a", "body": "fix a\n\nFollow-up from superlite batch B3, owed item B3.f1."}


@pytest.mark.skipif(os.name == "nt", reason="fake gh is an sh script")
def test_create_issue_runs_gh(tmp_path, monkeypatch):
    log = tmp_path / "gh.log"
    g = tmp_path / "bin" / "gh"
    g.parent.mkdir()
    g.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\ncat >> "{log}"\necho https://github.com/o/r/issues/9\n', encoding="utf-8")
    g.chmod(g.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(g.parent) + os.pathsep + os.environ["PATH"])
    assert REAL_CREATE("o/r", "a title", "the body") == "https://github.com/o/r/issues/9"
    assert log.read_text(encoding="utf-8") == "issue create --repo o/r --title a title --body-file -\nthe body"
    g.write_text('#!/bin/sh\necho "no auth" >&2\nexit 1\n', encoding="utf-8")
    with pytest.raises(RuntimeError, match="gh issue create failed: no auth"):
        REAL_CREATE("o/r", "t", "b")
```
**Steps:** 1 write the test file, 2 run: FAIL, 3 implement, 4 run: PASS, also test_backlog_owed_drop_1411.py and test_feedback_privacy_1388.py.
**Notes:** `cmd_followups(a)` reads backlog.json once (`bs.load(bs.path(backlog._root()))`; call `backlog._root` at run time, tests patch it). Order: with `--file`, the three refusals first (fleet worker via `SUPERLITE_FLEET_WORKER`, then `source.tracker == "jira"`, then empty `repo`), each `refused: <text>` and exit 2. Open items: `kind == "follow-up"`, not `filed`, no `dropped`; none: `followups: none open in this round`, exit 0. Then one `fp.private_names(repo)` call (repo or None), one stderr line per `fp.NOT_READ` host (`followups: warning: inbox of <host> not read, its names were not checked`), `fp.allowed(a.allow)`. Per item in order: other repository -> the left-out line; else `fp.private_hits(text, names, hosts, allow)` non-empty -> the refused line (hits as `<kind> "<text>"`, joined `, `); else print mode prints `--- <id> draft`, `title: <title>`, `body:`, the body; `--file` calls `create_issue(repo, title, body)` (a RuntimeError prints `<id> not filed: <error>`), takes `#<n>` from `/issues/<n>` in its output (none: `<id> filed: <output>; not marked (no issue number in gh's output)`, counted failed), then `bs.update(path, lambda d: backlog._mark_filed(bs, d, [f"{id}=#{n}"]))` and prints that message plus ` (<url>)`. The summary line is the last line (formats in the tests). `create_issue` runs `gh issue create --repo R --title T --body-file -` with the body on stdin (`subprocess.run`, `stdin` input, `capture_output`, `timeout=60`) and returns the last stdout line stripped; a non-zero exit, OSError or timeout raises `RuntimeError("gh issue create failed: <last stderr line or exit N>")`. `other_repository` matches `(?i)^\s*other repository\s+([^:\s][^:]*?)\s*:`. The footer parentheses hold `PR #<pr>` (a str pr loses a leading `#`) and `version <v>`, each only when set.

## Docs

### T3 docs for followups and drop · Complexity 1 (O-1) · Est. context 25k
**Owns:** docs/tools.md, skills/subagent-driven-development/backlog.md, skills/subagent-driven-development/backlog-main.md, tests/scripts/test_docs_followups_1411.py
**Components:** 1
**LOC owned:** 30
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 30 LOC, fast tests)
**Covers:** 3
**Consumes:** none
**Produces:** none (docs and their test)
**Review Focus:** none (prose; the test pins the texts)
**Test code (verbatim):** tests/scripts/test_docs_followups_1411.py:
```python
"""docs/tools.md, backlog.md and backlog-main.md name sl backlog followups and owed --drop (#1411)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDD = ROOT / "skills" / "subagent-driven-development"
ROW = "| `backlog` followups and owed --drop (#1411) |"


def test_tools_row_names_both_commands():
    rows = [ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith(ROW)]
    assert len(rows) == 1
    for s in ("sl backlog followups [--file] [--allow TEXT]", "other repository <name>", "#1388 privacy lint",
              "sl backlog owed --drop ID [ID ...] --reason TEXT", "--filed ID=KEY [ID=KEY ...]", "dropped:"):
        assert s in rows[0], s


def test_lead_rules_name_followups():
    text = (SDD / "backlog.md").read_text(encoding="utf-8")
    assert "Main drafts each follow-up line as an issue with `sl backlog followups`" in text


def test_main_rules_name_followups_and_drop():
    text = (SDD / "backlog-main.md").read_text(encoding="utf-8")
    for s in ('"$SL" backlog followups --file', '"$SL" backlog owed --drop ID --reason TEXT'):
        assert s in text, s
```
**Steps:** 1 write the test file, 2 run: FAIL, 3 add the three texts below, 4 run: PASS, also tests/scripts/test_backlog_rules_split_684.py and the docs tests `--affected` finds.
**Notes:** Add only; change no existing line's text. (a) docs/tools.md: insert this one row directly below the row that starts ``| `backlog_ship` notes --add (#1282) |``:
`` | `backlog` followups and owed --drop (#1411) | `sl backlog followups [--file] [--allow TEXT]` drafts one issue per open follow-up of the round (the `sl backlog owed` ids; filed and dropped ones skipped): the title is the follow-up's first sentence, cut at a whole word to 80 characters, the body its full text plus `Follow-up from superlite batch B (PR #N, version V), owed item B.fK.`; a follow-up written `other repository <name>: ...` is left out with one `left out:` line; each draft's text runs the #1388 privacy lint (`feedback_privacy.private_hits` with the inbox's project and host names; `--allow TEXT` and `feedback-allow` drop a false hit), and a draft with a hit is refused with its hits named, whatever the repository's visibility; without `--file` it prints the drafts and files nothing; `--file` (main only; refused for a Jira backlog and without a `repo`) runs `gh issue create` per clean draft and marks it filed right away (`filed: B1.f1 -> #N (<url>)`); exit 1 when a filing failed, else 2 when a draft was refused, else 0. `sl backlog owed --drop ID [ID ...] --reason TEXT` (main only; the reason 1 to 300 characters) closes an item that needs no issue: `owed` lists it under `dropped:` and its header adds `, N dropped`; a dropped left-undone step leaves the `undone` count and a batch reset clears the marks; `--filed ID=KEY [ID=KEY ...]` takes several pairs per flag. | ``
(b) skills/subagent-driven-development/backlog.md: append to the end of the bullet that starts `- Keep your notes in` (after its last sentence, same line, one space before): `Main drafts each follow-up line as an issue with `sl backlog followups` (its first sentence the title, the whole line the body) and files it with `--file`, so write each follow-up self-contained, its first sentence a title, with no private text (home paths, hostnames, other project names): a draft holding one is refused (#1411).`
(c) skills/subagent-driven-development/backlog-main.md: in step 8, directly after the sentence ending `the user takes each to that repository's tracker.` insert (same line, one space before): `Before that report, `"$SL" backlog owed` lists what the round still owes; `"$SL" backlog followups` prints one draft issue per open follow-up (another repository's left out, a draft holding private text refused with its hits) and `"$SL" backlog followups --file` files the clean drafts and marks each filed; `"$SL" backlog owed --drop ID --reason TEXT` closes an item that needs no issue, and `owed --filed ID=KEY ID=KEY` marks several hand-filed ones at once (#1411).`

## Review Focus

- backlog owed (CLI, state): argument refusals before any write; one locked write per call; outputs unchanged without drops. **Probe entry:** none (main-only CLI over backlog.json; its cases are named tests in T1)
- backlog followups (CLI, encoding, state; outward-facing: `gh issue create`): never filed from a fleet worker, for Jira or without a repo; a private hit never reaches gh; a filed issue is marked before the next one is created. **Probe entry:** none (`--file` runs gh; the read-only path needs a seeded backlog.json, cases are named tests in T2)

## Self-review

Every spec section has a task (1: T2, 2: T1, 3: T3); T2's only edge is T1 (its tests run `owed_items` with `dropped` and the `followups` wiring); T3 shares no file with T1 or T2.
