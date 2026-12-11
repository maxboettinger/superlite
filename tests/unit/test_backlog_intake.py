"""Backlog intake and the tracker sources."""
import copy
import json
import os
import pytest
import shlex
import subprocess
import sys
import types

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from backlog_fixtures import batch
from helpers import SCRIPTS
from helpers.backlog import BATCH, bk, bl, bs, cli, ISSUES, load

from unit.backlog_support import ACLI, B, briefed, CTX, JB, jk, note, rest, run, w

from superlite.backlog import (
    cli as backlog, base as backlog_base, brief as backlog_brief, checks as backlog_checks, intake as backlog_intake,
    state as backlog_state,
)
from superlite.fleet import cli as fleet, roles as fleet_roles
from superlite.workflow import findings


# --- backlog_intake -------------------------------------------------------------------------------------------------

def test_merged_refs_examples():
    assert backlog_intake.merged_refs(["48888dd\tFinal reviewer; 1.5.125 (#564) (#608)", "a1b2c3d\tFix (#564) (#600)"], False) == {564: "PR #608"}
    assert backlog_intake.merged_refs(["b2c3d4e\tMerge pull request #12 from x/y"], False) == {}
    assert backlog_intake.merged_refs(["a1b2c3d\tPIX-3: Fix y (#9)", "b2c3d4e\tPIX-4 and PIX-5 cleanup"], True) == {
        "PIX-3": "PR #9", "PIX-4": "commit b2c3d4e", "PIX-5": "commit b2c3d4e"}


def test_trailing_pr_is_not_an_issue():
    got = backlog_intake.merged_refs(["a1b2c3d\tFix #3 (#9)"], False)
    assert got == {3: "PR #9"} and 9 not in got


def test_first_subject_wins():
    assert backlog_intake.merged_refs(["aaaaaaa\tFix #3 (#9)", "bbbbbbb\tAgain #3 (#8)"], False) == {3: "PR #9"}


def test_no_tab_line_skipped():
    assert backlog_intake.merged_refs(["no tab #3"], False) == {}


def test_jira_keys_match_whole_keys():
    got = backlog_intake.merged_refs(["aaaaaaa\tPIX-120 done"], True)
    assert got == {"PIX-120": "commit aaaaaaa"}


def test_shipped_batch_beats_merged_subject():
    t = [{"number": 5, "title": "A", "body": ""}]
    kept, dropped, lines = backlog_intake.split_shipped(t, [{"id": "B7", "state": "shipped", "issues": [5], "pr": 608}], {5: "PR #1"}, [])
    assert kept == [] and dropped == []
    assert lines == ["already shipped: #5 in B7 (PR #608): not planned again"]


def test_split_shipped_examples():
    t = [{"number": 5, "title": "A", "body": ""}, {"number": 6, "title": "B", "body": ""}]
    b = [{"id": "B7", "state": "shipped", "issues": [5], "pr": 608}]
    assert backlog_intake.split_shipped(t, b, {6: "PR #20"}, []) == ([], [{"number": 6, "title": "B", "reason": "not planned (shipped: PR #20)"}], [
        "already shipped: #5 in B7 (PR #608): not planned again",
        "already shipped: #6 named by merged PR #20: not planned; close it, or sl backlog skip 6 keeps it out"])
    t6 = [t[1]]
    assert backlog_intake.split_shipped(t6, [], {6: "PR #20"}, [6]) == (t6, [], [
        "already shipped?: #6 named by merged PR #20: planned anyway (pinned); sl backlog skip 6 drops it"])


def test_shipped_batch_without_pr():
    _, _, lines = backlog_intake.split_shipped([{"number": 5, "title": "A", "body": ""}], [{"id": "B7", "state": "shipped", "issues": [5]}], {}, [])
    assert lines == ["already shipped: #5 in B7: not planned again"]


def test_lines_drop_control_characters():
    t = [{"number": 6, "title": "B\x1b[31m", "body": ""}]
    _, dropped, lines = backlog_intake.split_shipped(t, [], {6: "PR #20"}, [])
    assert "\x1b" not in dropped[0]["title"] and not any("\x1b" in x for x in lines)
    got = backlog_intake.blocked_lines({"left_out": [{"issues": [1], "reason": "needs\x1b x first"}]}, [1], None)
    assert got and "\x1b" not in got[0]


def test_jira_key_plain_ref():
    t = [{"number": "PIX-6", "title": "B", "body": ""}]
    kept, dropped, lines = backlog_intake.split_shipped(t, [], {"PIX-6": "PR #3"}, [])
    assert lines == ["already shipped: PIX-6 named by merged PR #3: not planned; close it, or sl backlog skip PIX-6 keeps it out"]


TR = ["s/scripts/backlog.py", "s/scripts/backlog_checks.py", "s/backlog.md", "commands/backlog.md"]


def test_named_files_example():
    assert backlog_intake.named_files("Where: backlog_checks.py, backlog.py plan, backlog.md, 1.5.123.", TR) == ["s/scripts/backlog.py", "s/scripts/backlog_checks.py"]


def test_ambiguous_basename_is_skipped():
    assert backlog_intake.named_files("see backlog.md", TR) == []


def test_dot_slash_and_trailing_punctuation():
    assert backlog_intake.named_files("edit `./s/scripts/backlog.py`, now", TR) == ["s/scripts/backlog.py"]
    assert backlog_intake.named_files("edit s/scripts/backlog.py.", TR) == ["s/scripts/backlog.py"]


def bl_intake(reason, version="1.5.125", pin=(12,)):
    return backlog_intake.blocked_lines({"left_out": [{"issues": [12], "reason": reason}]}, list(pin), version)


def test_blocked_lines_example():
    prop = {"left_out": [{"issues": [12], "reason": "needs the fleet rework first"}, {"issues": [13], "reason": "needs 1.5.100 first"},
                         {"issues": [14], "reason": "umbrella issue"}]}
    assert backlog_intake.blocked_lines(prop, [12, 13, 14], "1.5.125") == [
        'check: #12 left out as "needs the fleet rework first" without naming the missing commit or version; sl backlog plan --issues 12 --add plans it again',
        'check: #13 left out as "needs 1.5.100 first" but the repository is at 1.5.125; sl backlog plan --issues 13 --add plans it again']


def test_reason_naming_commit_issue_or_batch_gives_no_line():
    for r in ("needs a1b2c3d first", "after #12", "waits for B7", "needs PIX-9"):
        assert bl_intake(r) == [], r


def test_unpinned_left_out_gives_no_line():
    assert bl_intake("needs the fleet rework first", pin=(99,)) == []


def test_version_compare_pads():
    assert bl_intake("needs 1.6 first") == []
    assert len(bl_intake("needs 1.5 first")) == 1


def test_no_version_known():
    assert bl_intake("needs 1.6.0 first", None) == []


def test_version_with_suffix_or_control_chars():
    prop = {"left_out": [{"issues": [1], "reason": "needs 1.5.1 first"}]}
    assert len(backlog_intake.blocked_lines(prop, [1], "1.5.125-rc1")) == 1
    assert len(backlog_intake.blocked_lines(prop, [1], "v1.5.125")) == 1
    assert backlog_intake.blocked_lines(prop, [1], "dev") == []
    got = backlog_intake.blocked_lines(prop, [1], "1.5.125\x1b[31m")
    assert got and "\x1b" not in got[0]


def test_signatures_match_plan_produces():
    import inspect
    want = {
        "merged_refs": "(lines: list[str], jira: bool) -> dict[Any, str]",
        "split_shipped": "(trusted: list[dict[str, Any]], batches: list[dict[str, Any]], merged: dict[Any, str], pin: list[Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]",
        "named_files": "(body: str, tracked: list[str]) -> list[str]",
        "blocked_lines": "(prop: dict[str, Any], pin: list[Any], version: str | None) -> list[str]",
    }
    for name, sig in want.items():
        assert str(inspect.signature(getattr(backlog_intake, name))).replace("'", "") == sig, name


# --- backlog_intake_comments_563 ------------------------------------------------------------------------------------

def node(assoc, body, login="max", state=None):
    return {"authorAssociation": assoc, "author": {"login": login} if login else None, "body": body}


def gql(per_issue):
    """per_issue: {n: (stateReason, [nodes])} -> graphql response."""
    repo = {f"i{n}": {"stateReason": s, "comments": {"nodes": ns}} for n, (s, ns) in per_issue.items()}
    return {"data": {"repository": repo}}


def fake_gh(monkeypatch, fn):
    calls = []

    def _gh(args):
        calls.append(args)
        return fn(args)
    monkeypatch.setattr(backlog_base, "_gh", _gh)
    return calls


def test_with_comments_examples(monkeypatch):
    fake_gh(monkeypatch, lambda a: gql({5: ("REOPENED", [node("OWNER", "Regressed in 1.5.104"), node("NONE", "me too", "x")])}))
    got = backlog_intake.with_comments([{"number": 5, "title": "A", "body": "b"}], "o/r", True)
    assert got == ([{"number": 5, "title": "A", "body": "b", "comments": [{"author": "max", "body": "Regressed in 1.5.104"}], "reopened": True}], [])

    def boom(a):
        raise RuntimeError("gh api failed: boom")
    fake_gh(monkeypatch, boom)
    got = backlog_intake.with_comments([{"number": 6, "title": "B", "body": ""}], "o/r", True)
    assert got == ([{"number": 6, "title": "B", "body": "", "comments": []}],
                   ["comments: not read (gh api failed: boom); triage sees the issue bodies only"])

    monkeypatch.setattr(backlog_base, "_acli", lambda a: {"comments": [{"author": "Ann", "body": "newest"}, {"author": "Bo", "body": "older"}]})
    got = backlog_intake.with_comments([{"number": "PIX-1", "title": "C", "body": ""}], "", False, True)
    assert got == ([{"number": "PIX-1", "title": "C", "body": "",
                     "comments": [{"author": "Bo", "body": "older"}, {"author": "Ann", "body": "newest"}]}], [])


def test_public_repo_drops_outside_comments(monkeypatch):
    resp = gql({5: (None, [node("OWNER", "a"), node("NONE", "b", "x")])})
    fake_gh(monkeypatch, lambda a: resp)
    pub, _ = backlog_intake.with_comments([{"number": 5}], "o/r", True)
    priv, _ = backlog_intake.with_comments([{"number": 5}], "o/r", False)
    assert [c["body"] for c in pub[0]["comments"]] == ["a"]
    assert [c["body"] for c in priv[0]["comments"]] == ["a", "b"]
    assert "reopened" not in pub[0]


def test_repo_name_with_quote_is_not_queried(monkeypatch):
    calls = fake_gh(monkeypatch, lambda a: gql({}))
    items, lines = backlog_intake.with_comments([{"number": 1}], 'o/r" x', True)
    assert calls == []
    assert lines == ['comments: not read (bad repo name o/r" x); triage sees the issue bodies only']
    assert items == [{"number": 1, "comments": []}]


def test_chunks_of_50(monkeypatch):
    calls = fake_gh(monkeypatch, lambda a: gql({}))
    items, lines = backlog_intake.with_comments([{"number": n} for n in range(1, 121)], "o/r", True)
    assert len(calls) == 3 and lines == [] and len(items) == 120
    assert all(i["comments"] == [] for i in items)


def test_keeps_latest_three_oldest_first(monkeypatch):
    fake_gh(monkeypatch, lambda a: gql({5: (None, [node("OWNER", f"c{i}") for i in range(1, 6)])}))
    got, _ = backlog_intake.with_comments([{"number": 5}], "o/r", True)
    assert [c["body"] for c in got[0]["comments"]] == ["c3", "c4", "c5"]


def test_null_author_is_ghost(monkeypatch):
    fake_gh(monkeypatch, lambda a: gql({5: (None, [node("OWNER", "x", None)])}))
    got, _ = backlog_intake.with_comments([{"number": 5}], "o/r", True)
    assert got[0]["comments"] == [{"author": "ghost", "body": "x"}]


def test_long_comment_is_cut(monkeypatch):
    fake_gh(monkeypatch, lambda a: gql({5: (None, [node("OWNER", "x" * 2500)])}))
    got, _ = backlog_intake.with_comments([{"number": 5}], "o/r", True)
    assert got[0]["comments"][0]["body"] == "x" * 2000 + "\n[truncated]"


def test_input_not_mutated(monkeypatch):
    fake_gh(monkeypatch, lambda a: gql({5: ("REOPENED", [node("OWNER", "x")])}))
    src = [{"number": 5, "title": "A"}]
    before = copy.deepcopy(src)
    backlog_intake.with_comments(src, "o/r", True)
    assert src == before


def test_empty_list_makes_no_call(monkeypatch):
    calls = fake_gh(monkeypatch, lambda a: gql({}))
    assert backlog_intake.with_comments([], "o/r", True) == ([], [])
    assert calls == []


def test_jira_failure_line(monkeypatch):
    def boom(a):
        raise RuntimeError("acli failed")
    monkeypatch.setattr(backlog_base, "_acli", boom)
    got, lines = backlog_intake.with_comments([{"number": "PIX-1"}], "", False, True)
    assert got[0]["comments"] == []
    assert lines == ["comments: not read for PIX-1 (acli failed)"]


def test_reopened_merged_issue_is_planned_again():
    kept, dropped, lines = backlog_intake.split_shipped([{"number": 6, "reopened": True}], [], {6: "PR #20"}, [])
    assert [i["number"] for i in kept] == [6] and dropped == []
    assert lines == ["reopened: #6 named by merged PR #20: planned again"]


def test_reopened_shipped_issue_is_planned_again():
    b = [{"id": "B7", "state": "shipped", "issues": [5], "pr": 608}]
    kept, dropped, lines = backlog_intake.split_shipped([{"number": 5, "reopened": True}], b, {}, [])
    assert [i["number"] for i in kept] == [5] and dropped == []
    assert lines == ["reopened: #5 was shipped in B7 (PR #608): planned again"]
    b = [{"id": "B7", "state": "shipped", "issues": [5]}]
    _, _, lines = backlog_intake.split_shipped([{"number": 5, "reopened": True}], b, {}, [])
    assert lines == ["reopened: #5 was shipped in B7: planned again"]


def test_reopened_unnamed_issue_is_kept_silently():
    kept, _, lines = backlog_intake.split_shipped([{"number": 9, "reopened": True}], [], {}, [])
    assert len(kept) == 1 and lines == []


# --- backlog_intake_pinned_1298 -------------------------------------------------------------------------------------
# A pinned issue of a shipped batch is planned again (#1298).

SHIPPED = "already shipped?: #5 in B7 (PR #608): planned anyway (pinned); sl backlog skip 5 drops it"
B7 = {"id": "B7", "state": "shipped", "issues": [5], "pr": 608}


def item(**kw):
    return {"number": 5, "title": "A", "body": "", **kw}


def test_pinned_shipped_issue_kept():
    assert backlog_intake.split_shipped([item()], [B7], {}, [5]) == ([item()], [], [SHIPPED])


def test_pinned_shipped_without_pr():
    batches = [{"id": "B7", "state": "shipped", "issues": [5]}]
    assert backlog_intake.split_shipped([item()], batches, {}, [5]) == (
        [item()], [], ["already shipped?: #5 in B7: planned anyway (pinned); sl backlog skip 5 drops it"])


def test_pinned_shipped_and_merged_names_the_batch_once():
    assert backlog_intake.split_shipped([item()], [B7], {5: "PR #1"}, [5]) == ([item()], [], [SHIPPED])


def test_pinned_shipped_jira_key():
    it = {"number": "PIX-5", "title": "A", "body": ""}
    batches = [{"id": "B7", "state": "shipped", "issues": ["PIX-5"]}]
    assert backlog_intake.split_shipped([it], batches, {}, ["PIX-5"]) == (
        [it], [], ["already shipped?: PIX-5 in B7: planned anyway (pinned); sl backlog skip PIX-5 drops it"])


def test_unpinned_shipped_still_dropped():
    assert backlog_intake.split_shipped([item()], [B7], {}, []) == ([], [], ["already shipped: #5 in B7 (PR #608): not planned again"])
    assert backlog_intake.split_shipped([item()], [B7], {}, [6]) == ([], [], ["already shipped: #5 in B7 (PR #608): not planned again"])


def test_pinned_reopened_shipped_keeps_reopened_line():
    assert backlog_intake.split_shipped([item(reopened=True)], [B7], {}, [5]) == (
        [item(reopened=True)], [], ["reopened: #5 was shipped in B7 (PR #608): planned again"])


def test_pinned_shipped_and_busy():
    assert backlog_intake.split_shipped([item(busy=[{"kind": "branch", "name": "5-x"}])], [B7], {}, [5]) == (
        [item()], [], ["in progress?: #5 (branch 5-x): planned anyway (pinned); sl backlog skip 5 drops it", SHIPPED])


ISSUES_INTAKE_PINNED = [{"number": 5, "title": "Five", "author": {"login": "max"}, "authorAssociation": "OWNER", "body": "body 5"}]
NEW = {"id": "B1", "topic": "again", "issues": [5], "files": ["a.py"], "depends": [], "decisions": []}


@pytest.fixture
def bk_intake_pinned(tmp_path, monkeypatch):
    """`sl backlog` on a temporary root with a fake gh and a fake triage worker that proposes NEW."""
    for var in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(var, raising=False)
    root = tmp_path / "main"
    (root / ".superlite").mkdir(parents=True)
    ns = types.SimpleNamespace(root=root, sd=root / ".superlite")
    monkeypatch.setattr(backlog_base, "_root", lambda: root)
    monkeypatch.setattr(backlog_base, "_gh", lambda a: {"nameWithOwner": "o/r", "visibility": "PUBLIC"} if a[:2] == ["repo", "view"] else ISSUES_INTAKE_PINNED)

    def wait(sd, ids, timeout_ms):
        (sd / "fleet" / "reports").mkdir(parents=True, exist_ok=True)
        block = {"status": "DONE", "files": [], "tests": "", "findings": [], "summary": "x", "batches": [NEW]}
        (sd / "fleet" / "reports" / "triage.md").write_text("Status: DONE\n```json\n" + json.dumps(block) + "\n```")
        return [{"id": ids[0], "status": "DONE"}]
    fakes = {"superlite.fleet.cli": types.SimpleNamespace(main=lambda argv: 0,
                                            spawn=lambda sd, plan, tier, project, role="implementer": {"id": "W1"}),
             "superlite.fleet.state": types.SimpleNamespace(is_on=lambda sd: False),
             "superlite.fleet.io": types.SimpleNamespace(send_brief=lambda sd, wid, brief, label="": label, wait=wait)}
    for k, v in fakes.items():
        monkeypatch.setitem(sys.modules, k, v)
    return ns


@pytest.mark.parametrize("open_batch", [False, True])
def test_plan_add_pins_shipped_issue(bk_intake_pinned, capsys, open_batch):
    old = [batch("B7", ["old.py"], "shipped", issues=[5], pr=608)]
    old += [batch("B8", ["other.py"], issues=[9])] if open_batch else []
    backlog_state.update(backlog_state.path(bk_intake_pinned.root), lambda d: d.update({"batches": old, "repo": "o/r"}))
    rc = backlog.main(["plan", "--issues", "5", "--add"])
    out = capsys.readouterr().out
    new = "B9" if open_batch else "B8"
    assert rc == 0, out
    assert SHIPPED in out.splitlines()
    assert f"{new} | #5 | planned | - | - | start" in out.splitlines()
    got = [(b["id"], b["state"], b["issues"]) for b in backlog_state.load(backlog_state.path(bk_intake_pinned.root))["batches"]]
    assert got == [(b["id"], b["state"], b["issues"]) for b in old] + [(new, "planned", [5])]


# --- backlog_jira_208 -----------------------------------------------------------------------------------------------

def write(bk, obj):
    f = bk.root / "p.json"
    f.write_text(json.dumps(obj))
    return str(f)


def no_api(bk):
    return not any(g[:1] == ["api"] for g in bk.gh)


def test_jql_plans_batches_with_keys(jk, capsys):
    rc, out = cli(capsys, "plan", "--jql", "project = PIX")
    d = load(jk)
    assert rc == 0 and "B1 | PIX-1 PIX-2 | planned" in out
    assert d["batches"][0]["issues"] == ["PIX-1", "PIX-2"] and d["titles"] == {"PIX-1": "One", "PIX-2": "Two"} and d["outside"] == []
    assert jk.acli[0] == ["jira", "workitem", "search", "--jql", "project = PIX", "--fields", "key,summary,description", "--paginate", "--json"]
    assert [c[:4] + c[5:6] for c in jk.acli[1:]] == [["jira", "workitem", "comment", "list", "PIX-1"], ["jira", "workitem", "comment", "list", "PIX-2"]]  # comments are read per key (#602)
    assert briefed(jk) == [{"number": "PIX-1", "title": "One", "body": "body one"}, {"number": "PIX-2", "title": "Two", "body": ""}]
    assert no_api(jk)


def test_issues_flag_builds_key_jql(jk, capsys):
    assert cli(capsys, "plan", "--issues", "pix-2,PIX-1")[0] == 0
    assert jk.acli[0][4] == "key in (PIX-2, PIX-1)"
    jk.ret = [ACLI[0]]
    jk.ret = []
    assert cli(capsys, "plan", "--reset", "--issues", "pix-2") == (3, "BLOCKED: Jira issue PIX-2 not found\n")


def test_bad_flags_refused_before_any_call(jk, capsys):
    assert cli(capsys, "plan", "--issues", "PIX-1,12") == (2, "BLOCKED: --issues: not a Jira key: 12\n")
    assert cli(capsys, "plan", "--jql", "  ") == (2, "BLOCKED: --jql is empty\n")
    with pytest.raises(SystemExit) as e:
        cli(capsys, "plan", "--jql", "a", "--issues", "PIX-1")
    assert e.value.code == 2
    assert jk.acli == [] and jk.gh == []


def test_unknown_key_rejected_and_named(jk, capsys):
    jk.batches = [{**JB, "issues": ["PIX-1", "PIX-9"]}]
    rc, out = cli(capsys, "plan", "--jql", "x")
    assert rc == 3 and "B1: unknown issue PIX-9" in out and "#PIX-9" not in out
    kept = jk.sd / "backlog-proposal.json"
    assert json.loads(kept.read_text())["batches"][0]["issues"] == ["PIX-1", "PIX-9"]
    jk.batches = [{**JB, "issues": [1]}]
    assert "B1: unknown issue 1" in cli(capsys, "plan", "--jql", "x")[1]
    jk.batches = [{**JB, "issues": "PIX-1"}]
    assert "list of Jira keys" in cli(capsys, "plan", "--jql", "x")[1]


def test_key_in_two_batches_named(jk, capsys):
    jk.batches = [{**JB, "issues": ["PIX-1"]}, {**JB, "id": "B2", "topic": "second", "issues": ["PIX-1"], "files": ["b.py"]}]
    rc, out = cli(capsys, "plan", "--jql", "x")
    assert rc == 3 and "PIX-1 is in B1 and B2" in out


def test_lowercase_key_in_proposal_matches(jk, capsys):
    jk.batches = [{**JB, "issues": ["pix-2"]}]
    assert cli(capsys, "plan", "--jql", "x")[0] == 0
    d = load(jk)
    assert d["batches"][0]["issues"] == ["PIX-2"]
    assert d["outside"] == [{"number": "PIX-1", "title": "One", "reason": "not planned (triage)"}]


def test_proposal_file_with_jql(jk, capsys):
    f = write(jk, {"batches": [JB]})
    rc, _ = cli(capsys, "plan", "--proposal", f, "--jql", "x")
    assert rc == 0 and jk.calls == [] and load(jk)["batches"][0]["issues"] == ["PIX-1", "PIX-2"]


def test_skip_takes_a_key(jk, capsys, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    assert cli(capsys, "plan", "--jql", "x")[0] == 0
    assert cli(capsys, "skip", "pix-2") == (0, "skipped PIX-2 (B1 keeps PIX-1)\n")
    assert "PIX-2" in load(jk)["skipped"]
    jk.batches = [{**JB, "issues": ["PIX-1"]}]
    assert cli(capsys, "plan", "--reset", "--jql", "x")[0] == 0
    assert [i["number"] for i in briefed(jk)] == ["PIX-1"]
    with pytest.raises(SystemExit) as e:
        cli(capsys, "skip", "PIX")
    assert e.value.code == 2
    assert cli(capsys, "skip", "3")[0] == 0 and 3 in load(jk)["skipped"]


def test_adf_text_shapes():
    doc = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Hi"}, {"type": "hardBreak"}, {"type": "text", "text": "there"}]},
                                      {"type": "bulletList", "content": [{"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "a"}]}]}]}]}
    assert bl.adf_text(doc) == "Hi\nthere\n- a"
    assert bl.adf_text(None) == "" and bl.adf_text("plain") == "plain"
    assert bl.adf_text({"type": "mention", "attrs": {"text": "@max"}}) == "@max"
    assert bl.adf_text({"type": "inlineCard", "attrs": {"url": "http://x"}}) == "http://x"
    p = lambda t=None: {"type": "paragraph", "content": [{"type": "text", "text": t}] if t else []}
    assert bl.adf_text({"type": "doc", "content": [{"type": "heading", "content": [{"type": "text", "text": "H"}]}, p(), p(), p(), p("x")]}) == "H\n\nx"
    assert bl.adf_text({"type": "text"}) == "" and bl.adf_text([1, 2]) == ""
    assert bl.jira_keys("pix-1272, PIX-725 pix-1272") == ["PIX-1272", "PIX-725"]


def test_adf_text_deep_tree():
    node = {"type": "text", "text": "x"}
    for _ in range(5000):
        node = {"type": "blockquote", "content": [node]}
    assert isinstance(bl.adf_text(node), str)


def test_acli_errors_become_blocked(bk, capsys, monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError("acli")
    monkeypatch.setattr(bl.subprocess, "run", boom)
    rc, out = cli(capsys, "plan", "--jql", "x")
    assert rc == 3 and out.startswith("BLOCKED: acli not found: install the Atlassian CLI")

    def run(rc, so="", se=""):
        monkeypatch.setattr(bl.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=rc, stdout=so, stderr=se))
        return cli(capsys, "plan", "--jql", "x")
    msg = "failed to parse JQL query: the value 'nope' does not exist for the field 'project'."
    assert run(1, se="✗ Error: " + msg + "\n") == (3, "BLOCKED: acli jira workitem search failed: Error: " + msg + "\n")
    assert run(0, so="not json") == (3, "BLOCKED: acli jira workitem search gave no JSON\n")
    assert run(0, so="{}") == (3, "BLOCKED: acli search gave no issue list\n")


def test_cap_lists_rest_as_not_triaged(jk, capsys, monkeypatch):
    monkeypatch.setattr(bl, "ISSUE_LIMIT", 1)
    jk.batches = [{**JB, "issues": ["PIX-1"]}]
    assert cli(capsys, "plan", "--jql", "x")[0] == 0
    assert {"number": "PIX-2", "title": "Two", "reason": "not triaged (1 cap)"} in load(jk)["outside"]


def test_github_path_unchanged(bk, capsys, monkeypatch):
    monkeypatch.setattr(backlog_base, "_acli", lambda a: pytest.fail("acli called"))
    bk.batches = [BATCH]
    rc, out = cli(capsys, "plan")
    assert rc == 0 and "B1 | #1 #2 | planned" in out
    assert load(bk)["outside"] == [{"number": 3, "title": "Three", "author": "eve"}]


def test_hash_digits_in_other_errors_not_rewritten(jk, capsys):
    jk.batches = [{**JB, "files": ["/#1"]}]
    rc, out = cli(capsys, "plan", "--jql", "x")
    assert rc == 3 and "file '/#1' is not a plain" in out and "PIX-1" not in out.split("proposal kept")[0]


def test_acli_undecodable_output_becomes_blocked(bk, capsys, monkeypatch):
    def run(*a, **k):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
    monkeypatch.setattr(bl.subprocess, "run", run)
    rc, out = cli(capsys, "plan", "--jql", "x")
    assert rc == 3 and out.startswith("BLOCKED: acli jira workitem search failed:")


def test_key_with_trailing_newline_refused(jk, capsys):
    with pytest.raises(SystemExit) as e:
        bl.main(["skip", "PIX-1\n"])
    assert e.value.code == 2
    assert bl.jira_issues(None, ["PIX-1"]) and bl.jira_keys("pix-1\n pix-2") == ["PIX-1", "PIX-2"]


def test_non_string_summary_becomes_text(jk):
    jk.ret = [{"key": "PIX-3", "fields": {"summary": 5, "description": None}}]
    assert bl.jira_issues("x", None)[0]["title"] == "5"


# --- backlog_note_1113 ----------------------------------------------------------------------------------------------

def test_note_stores_and_starts_nothing(run, capsys, tmp_path):
    f = note(tmp_path, "Use uv.\nNo emojis.")
    rc, out = cli(capsys, "note", str(f))
    assert rc == 0 and run.routed == []
    assert out.splitlines() == [f"note: stored from {f.resolve()} (2 lines, 18 of 2000 characters); every lead brief from now on carries it"]
    assert load(run.bk)["note"]["text"] == "Use uv.\nNo emojis."
    assert [x["state"] for x in load(run.bk)["batches"]] == ["planned"]


def test_note_dev_null_clears(run, capsys, tmp_path):
    cli(capsys, "note", str(note(tmp_path, "Use uv.")))
    rc, out = cli(capsys, "note", "/dev/null")
    assert (rc, out) == (0, "note: cleared; lead briefs carry no note\n")
    assert "note" not in load(run.bk) and run.routed == []


def test_note_names_running_leads(run, capsys, tmp_path):
    bs.update(bs.path(run.bk.root), lambda d: d["batches"].append({"id": "B2", "state": "running", "lead": "W4", "issues": [2], "files": ["b.py"], "depends": [], "decisions": []}))
    f = note(tmp_path, "Use uv.")
    rc, out = cli(capsys, "note", str(f))
    src = shlex.quote(str(f.resolve()))
    assert rc == 0 and out.splitlines()[1] == f'note: B2 lead W4 started before this note; sl backlog tell B2 --text "$(cat {src})" tells it'


def test_note_refused_in_fleet_worker(run, capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    rc, out = cli(capsys, "note", str(note(tmp_path, "x")))
    assert (rc, out) == (2, "BLOCKED: sl backlog note runs only in the main session\n") and "note" not in load(run.bk)


def test_bad_note_file_refused(run, capsys, tmp_path):
    p = str(tmp_path / "missing.md")
    rc, out = cli(capsys, "note", p)
    assert rc == 2 and out.startswith(f"BLOCKED: --note {p} unreadable:") and run.routed == []


def test_status_note_line_names_note_command():
    line = bs.note_line({"note": {"text": "a", "file": "/f", "time": "t"}})
    assert line.endswith("(sl backlog note FILE replaces it, an empty file clears it)")


# --- backlog_note_refs_1067 -----------------------------------------------------------------------------------------
# A standing note's outside paths are copied into the lead worktree's .superlite/briefs/ref/ and the note names the copies (#1067).

GENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def test_file_is_copied_and_the_note_names_the_copy(w):
    note, lines = backlog_brief.note_refs(f"Read {w.other}/docs/spec.md first.", w.wt)
    copy = w.ref / "github" / "other" / "docs" / "spec.md"
    assert copy.read_text() == "spec\n" and note == f"Read {copy} first."
    assert lines == [backlog_brief.REF_COPIED.format(n=1, ref=w.ref), backlog_brief.REF_READ.format(items=f"{w.other}/docs/spec.md")]


def test_tilde_folder_is_copied_with_its_files(w):
    note, lines = backlog_brief.note_refs("Reference repo: ~/github/other (read-only).", w.wt)
    dest = w.ref / "github" / "other"
    assert (dest / "docs" / "spec.md").read_text() == "spec\n" and (dest / "README.md").read_text() == "readme\n"
    assert note == f"Reference repo: {dest} (read-only)." and lines == [backlog_brief.REF_COPIED.format(n=1, ref=w.ref), backlog_brief.REF_READ.format(items="~/github/other")]


def test_git_folder_copies_listed_files_only(w):
    def git(*a): subprocess.run(["git", "-C", str(w.other), *a], check=True, capture_output=True, env=GENV)
    git("init", "-q"); (w.other / ".gitignore").write_text("build/\n")
    (w.other / "build").mkdir(); (w.other / "build" / "big.bin").write_text("x")
    git("add", ".gitignore", "README.md"); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "b")
    backlog_brief.note_refs(f"See {w.other}.", w.wt)
    dest = w.ref / "github" / "other"
    assert (dest / "README.md").is_file() and (dest / "docs" / "spec.md").is_file() and (dest / ".gitignore").is_file()
    assert not (dest / "build").exists() and not (dest / ".git").exists()


def test_walk_skips_generated_folders_and_symlinks(w):
    (w.other / "node_modules").mkdir(); (w.other / "node_modules" / "m.js").write_text("m")
    os.symlink(w.home, w.other / "link")
    backlog_brief.note_refs(f"See {w.other}.", w.wt)
    dest = w.ref / "github" / "other"
    assert (dest / "README.md").is_file() and not (dest / "node_modules").exists() and not (dest / "link").exists()


def test_path_outside_home_mirrors_its_absolute_path(w):
    f = w.tmp / "elsewhere" / "x.md"; f.parent.mkdir(); f.write_text("x")
    note, _ = backlog_brief.note_refs(f"Read [x](file://{f}).", w.wt)
    copy = w.ref / str(f).lstrip("/")
    assert copy.read_text() == "x" and note == f"Read [x](file://{copy})."


def test_missing_capped_and_enclosing_paths_are_named_not_copied(w, monkeypatch):
    monkeypatch.setattr(backlog_brief, "REF_CAP", (10, 5000))
    text = f"Write {w.other}/new.md; read {w.other}/docs/spec.md and {w.other}/README.md; all of {w.tmp}."
    note, lines = backlog_brief.note_refs(text, w.wt)
    assert note == f"Write {w.other}/new.md; read {w.ref}/github/other/docs/spec.md and {w.other}/README.md; all of {w.tmp}."
    items = f"{w.other}/README.md (over the copy cap); {w.tmp} (holds the worktree)"
    assert lines == [backlog_brief.REF_COPIED.format(n=1, ref=w.ref), backlog_brief.REF_SKIPPED.format(items=items),
                     backlog_brief.REF_READ.format(items=f"{w.other}/docs/spec.md; {w.other}/README.md")]
    assert not (w.ref / "github" / "other" / "README.md").exists()


def test_rewritten_note_passes_the_spawn_scan(w):
    text = f"Read ~/github/other/docs/spec.md, {w.other}/README.md and {w.other}/gone.md; code in {w.wt}/src."
    note, _ = backlog_brief.note_refs(text, w.wt)
    assert fleet.outside_paths(note, w.wt, w.wt / ".superlite") == [f"{w.other}/gone.md"]


def test_inside_paths_and_a_missing_worktree_leave_the_note_alone(w):
    text = f"Code in {w.wt}/src and docs/x.md."
    assert backlog_brief.note_refs(text, w.wt) == (text, [])
    out = f"Read {w.other}/README.md"
    assert backlog_brief.note_refs(out, w.tmp / "nowhere") == (out, []) and not (w.tmp / "nowhere").exists()


def test_rerun_overwrites_the_copy(w):
    backlog_brief.note_refs(f"Read {w.other}/docs/spec.md", w.wt)
    (w.other / "docs" / "spec.md").write_text("v2\n")
    backlog_brief.note_refs(f"Read {w.other}/docs/spec.md", w.wt)
    assert (w.ref / "github" / "other" / "docs" / "spec.md").read_text() == "v2\n"


def test_lead_brief_copies_and_standing_note_reads_the_copies(w):
    t = backlog_brief.lead_brief(B, {**CTX, "note": f"Reference: {w.other}/docs/spec.md", "worktree": str(w.wt)})
    rows = t.splitlines(); i = rows.index(backlog_brief.NOTE_HEAD)
    assert rows[i + 1] == f"    Reference: {w.ref}/github/other/docs/spec.md"
    assert rows[i + 2] == backlog_brief.REF_COPIED.format(n=1, ref=w.ref)
    (w.wt / ".superlite" / "briefs" / "lead.md").write_text(t)
    lines = findings.standing_note(w.wt / ".superlite")
    assert lines == [backlog_brief.NOTE_HEAD, f"    Reference: {w.ref}/github/other/docs/spec.md"]
    assert fleet.outside_paths("\n".join(lines), w.wt, w.wt / ".superlite") == []


def test_lead_brief_without_worktree_keeps_the_note(w):
    t = backlog_brief.lead_brief(B, {**CTX, "note": f"Reference: {w.other}/docs/spec.md"})
    assert f"    Reference: {w.other}/docs/spec.md" in t.splitlines() and not w.ref.exists()


def test_backlog_md_names_the_copy_rule():
    text = (SCRIPTS.parent / "backlog.md").read_text(encoding="utf-8")
    assert "copied into `.superlite/briefs/ref/`" in text and "`Standing note: not copied`" in text and "(#1067)" in text


def test_symlinked_file_and_empty_folder_tokens_have_a_real_copy(w):
    link = w.home / "spec-link.md"; os.symlink(w.other / "docs" / "spec.md", link)
    empty = w.home / "empty"; empty.mkdir()
    note, _ = backlog_brief.note_refs(f"Read {link} and {empty}.", w.wt)
    assert note == f"Read {w.ref}/spec-link.md and {w.ref}/empty."
    assert (w.ref / "spec-link.md").read_text() == "spec\n" and (w.ref / "empty").is_dir()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a chmod 000 folder")
def test_unreadable_subfolder_is_named_not_copied_partially(w):
    locked = w.other / "locked"; locked.mkdir(); (locked / "s.md").write_text("s")
    locked.chmod(0)
    try:
        note, lines = backlog_brief.note_refs(f"See {w.other}.", w.wt)
    finally:
        locked.chmod(0o755)
    assert note == f"See {w.other}." and not (w.ref / "github" / "other").exists()
    assert len(lines) == 1 and lines[0].startswith("Standing note: not copied") and f"{w.other} (unreadable:" in lines[0]


def test_walk_stops_once_the_file_cap_is_passed(w, monkeypatch):
    monkeypatch.setattr(backlog_brief, "REF_CAP", (10 ** 9, 3))
    for i in range(20):
        (w.other / f"d{i}").mkdir(); (w.other / f"d{i}" / "f.md").write_text("f")
    walked, real = [], os.walk
    def spy(*a, **k):
        for t in real(*a, **k):
            walked.append(t[0]); yield t
    monkeypatch.setattr(os, "walk", spy)
    note, lines = backlog_brief.note_refs(f"See {w.other}.", w.wt)
    assert len(walked) <= 6 and note == f"See {w.other}."
    assert lines == [backlog_brief.REF_SKIPPED.format(items=f"{w.other} (over the copy cap)"), backlog_brief.REF_READ.format(items=str(w.other))]


def _git_repo(d, *paths):
    def git(*a): subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, env=GENV)
    git("init", "-q"); git("add", *paths); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "b")


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a chmod 000 folder")
def test_git_listed_files_in_an_unreadable_subfolder_are_named_not_copied_partially(w):
    locked = w.other / "locked"; locked.mkdir(); (locked / "s.md").write_text("s")
    _git_repo(w.other, "README.md", "locked/s.md")
    locked.chmod(0)
    try:
        note, lines = backlog_brief.note_refs(f"See {w.other}.", w.wt)
    finally:
        locked.chmod(0o755)
    assert note == f"See {w.other}." and not (w.ref / "github" / "other").exists()
    assert len(lines) == 1 and lines[0].startswith("Standing note: not copied") and f"{w.other} (unreadable:" in lines[0]


def test_git_listing_over_the_cap_stops_checking_files_early(w, monkeypatch):
    monkeypatch.setattr(backlog_brief, "REF_CAP", (10 ** 9, 3))
    names = [f"f{i}.md" for i in range(20)]
    for n in names: (w.other / n).write_text("f")
    _git_repo(w.other, *names)
    seen = []
    for fn in ("stat", "lstat"):
        def spy(p, *a, _real=getattr(os, fn), **k):
            if str(p).startswith(f"{w.other}/f"): seen.append(str(p))
            return _real(p, *a, **k)
        monkeypatch.setattr(os, fn, spy)
    note, lines = backlog_brief.note_refs(f"See {w.other}.", w.wt)
    assert len(seen) <= 5 and note == f"See {w.other}."
    assert lines == [backlog_brief.REF_SKIPPED.format(items=f"{w.other} (over the copy cap)"), backlog_brief.REF_READ.format(items=str(w.other))]


# --- backlog_origin_1306 --------------------------------------------------------------------------------------------
# backlog reads issues from origin's repository, not gh's default (#1306).

def git(root, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=env)


def repo_with(tmp_path, origin=None, upstream=None):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    if origin:
        git(root, "remote", "add", "origin", origin)
    if upstream:
        git(root, "remote", "add", "upstream", upstream)
    return root


@pytest.mark.parametrize("url,slug", [
    ("git@github.com:me/fork.git", "me/fork"),
    ("https://github.com/me/fork", "me/fork"),
    ("ssh://git@github.com/me/fork.git", "me/fork"),
    ("https://tok@github.com/me/fork.git/", "me/fork"),
    ("/srv/git/fork.git", None),
    ("file:///srv/fork.git", None),
    ("https://gitlab.com/me/fork.git", None),
])
def test_origin_slug_forms(tmp_path, url, slug):
    assert bl.origin_slug(repo_with(tmp_path, url)) == slug


def test_origin_slug_no_origin(tmp_path):
    assert bl.origin_slug(repo_with(tmp_path)) is None


@pytest.mark.parametrize("url", ["https://github.com/me/../x", "git@github.com:me/fo;rk.git", "git@github.com:./x.git"])
def test_origin_slug_rejects_odd_names(tmp_path, url):
    assert bl.origin_slug(repo_with(tmp_path, url)) is None


@pytest.mark.parametrize("url", ["ssh://git@github.com:22/me/fork.git", "https://github.com:443/me/fork"])
def test_origin_slug_drops_a_url_port(tmp_path, url):
    assert bl.origin_slug(repo_with(tmp_path, url)) == "me/fork"


def test_origin_slug_relative_path_is_no_remote_host(tmp_path):
    assert bl.origin_slug(repo_with(tmp_path, "github.com/me/fork")) is None


def test_origin_slug_undecodable_url_is_none(tmp_path):
    root = repo_with(tmp_path)
    cfg = root / ".git" / "config"
    cfg.write_bytes(cfg.read_bytes() + b'[remote "origin"]\n\turl = git@github.com:me/f\xff.git\n')
    assert bl.origin_slug(root) is None


def fork_gh(bk, monkeypatch, read=None):
    def gh(args):
        bk.gh.append(args)
        if args[:2] == ["repo", "view"]:
            return {"nameWithOwner": "me/fork", "visibility": bk.vis}
        if args[0] == "api" and args[1].startswith("repos/me/fork/issues/"):
            n = int(args[1].rsplit("/", 1)[1])
            if n in (read or {}):
                return read[n]
            raise RuntimeError(f"gh api {args[1]} failed: gh: Not Found (HTTP 404)")
        return ISSUES
    monkeypatch.setattr(backlog_base, "_gh", gh)


def test_plan_views_origin_repo(bk, capsys, monkeypatch, tmp_path):
    root = repo_with(tmp_path, "git@github.com:me/fork.git", "git@github.com:up/base.git")
    monkeypatch.setattr(backlog_base, "_root", lambda: root)
    (root / ".superlite").mkdir()
    bk.sd = root / ".superlite"
    bk.root = root
    fork_gh(bk, monkeypatch)
    cli(capsys, "plan")
    assert bk.gh[0][:3] == ["repo", "view", "me/fork"] and bk.gh[0][3] == "--json"
    assert ["api", "--paginate", "repos/me/fork/issues?state=open&per_page=100"] == bk.gh[1][:3]
    assert ["api", "repos/me/fork/issues/4", "--jq", bl.ISSUE_JQ] in bk.gh  # the plain plan's probe reads origin too


def test_plan_pin_reads_by_number_on_origin(bk, capsys, monkeypatch, tmp_path):
    root = repo_with(tmp_path, "git@github.com:me/fork.git", "git@github.com:up/base.git")
    monkeypatch.setattr(backlog_base, "_root", lambda: root)
    (root / ".superlite").mkdir()
    bk.sd = root / ".superlite"
    bk.root = root
    fork_gh(bk, monkeypatch, {9: rest(9, "Nine")})
    cli(capsys, "plan", "--issues", "9")
    assert ["api", "repos/me/fork/issues/9", "--jq", bl.ISSUE_JQ] in bk.gh


def test_plan_without_origin_keeps_default(bk, capsys):
    cli(capsys, "plan")
    assert bk.gh[0][:4] == ["repo", "view", "--json", "nameWithOwner,visibility,defaultBranchRef"]
    assert bk.gh[1][2] == "repos/o/r/issues?state=open&per_page=100"


def test_probe_uses_repo(monkeypatch):
    seen = []

    def gh(args):
        seen.append(args[1])
        raise RuntimeError("gh api failed: HTTP 404")
    monkeypatch.setattr(backlog_base, "_gh", gh)
    bl.probe_new(3, 2, "me/fork")
    assert seen == ["repos/me/fork/issues/4"]
    seen.clear()
    monkeypatch.setattr(backlog_base, "_gh", lambda args: seen.append(args[1]) or {"number": int(args[1].rsplit("/", 1)[1]), "title": "t", "state": "closed"})
    bl.probe_new(3, 2, "me/fork")
    assert seen == ["repos/me/fork/issues/4", "repos/me/fork/issues/5"]


# --- backlog_proposal_error_1316 ------------------------------------------------------------------------------------

BAD = '```json\n{"batches": [{"files": ["\\.github"]}]}\n```'


def _msg(t):
    try:
        json.loads(t)
    except ValueError as e:
        return str(e)


GOOD = '```json\n{"batches": []}\n```'


def test_error_names_escape_and_position():
    e = backlog_checks.proposal_error(BAD)
    assert e.startswith("Invalid \\escape: line 1 column")


def test_valid_block_wins():
    for t in (BAD + "\n" + GOOD, GOOD + "\n" + BAD):
        assert backlog_checks.proposal_from(t) == {"batches": []} and backlog_checks.proposal_error(t) is None


def test_last_broken_block_named():
    a = '```json\n{"batches": [\n```'
    b = '```json\n{"batches": 1,}\n```'
    ea, eb = _msg('{"batches": [\n'), _msg('{"batches": 1,}\n')
    assert ea != eb
    assert backlog_checks.proposal_error(a + "\n" + b) == eb
    assert backlog_checks.proposal_error(b + "\n" + a) == ea


def test_block_without_batches_ignored():
    assert backlog_checks.proposal_error('```json\n{"x": [\n```') is None


def test_bare_json_text():
    assert backlog_checks.proposal_error('{"batches": [') == "Expecting value: line 1 column 14 (char 13)"


def test_no_json():
    assert backlog_checks.proposal_error("no json here") is None
    assert backlog_checks.proposal_error("") is None


def test_unfenced_text_counts_only_from_a_brace():
    assert backlog_checks.proposal_error('BLOCKED: I found no issues to put in "batches".') is None
    assert backlog_checks.proposal_error('\n  {"batches": [').startswith("Expecting value: line 2")


def test_recursion_gives_none():
    assert backlog_checks.proposal_error("```json\n" + "[" * 100000 + ' "batches": None\n```') is None
