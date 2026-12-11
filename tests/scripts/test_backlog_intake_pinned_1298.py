"""A pinned issue of a shipped batch is planned again (#1298)."""
import json
import sys
import types

import pytest
from backlog_fixtures import batch
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import backlog as bl  # noqa: E402
import backlog_intake as bi  # noqa: E402
import backlog_state as bs  # noqa: E402
from superlite.backlog import base as _backlog_base  # noqa: E402

SHIPPED = "already shipped?: #5 in B7 (PR #608): planned anyway (pinned); sl backlog skip 5 drops it"
B7 = {"id": "B7", "state": "shipped", "issues": [5], "pr": 608}


def item(**kw):
    return {"number": 5, "title": "A", "body": "", **kw}


def test_pinned_shipped_issue_kept():
    assert bi.split_shipped([item()], [B7], {}, [5]) == ([item()], [], [SHIPPED])


def test_pinned_shipped_without_pr():
    batches = [{"id": "B7", "state": "shipped", "issues": [5]}]
    assert bi.split_shipped([item()], batches, {}, [5]) == (
        [item()], [], ["already shipped?: #5 in B7: planned anyway (pinned); sl backlog skip 5 drops it"])


def test_pinned_shipped_and_merged_names_the_batch_once():
    assert bi.split_shipped([item()], [B7], {5: "PR #1"}, [5]) == ([item()], [], [SHIPPED])


def test_pinned_shipped_jira_key():
    it = {"number": "PIX-5", "title": "A", "body": ""}
    batches = [{"id": "B7", "state": "shipped", "issues": ["PIX-5"]}]
    assert bi.split_shipped([it], batches, {}, ["PIX-5"]) == (
        [it], [], ["already shipped?: PIX-5 in B7: planned anyway (pinned); sl backlog skip PIX-5 drops it"])


def test_unpinned_shipped_still_dropped():
    assert bi.split_shipped([item()], [B7], {}, []) == ([], [], ["already shipped: #5 in B7 (PR #608): not planned again"])
    assert bi.split_shipped([item()], [B7], {}, [6]) == ([], [], ["already shipped: #5 in B7 (PR #608): not planned again"])


def test_pinned_reopened_shipped_keeps_reopened_line():
    assert bi.split_shipped([item(reopened=True)], [B7], {}, [5]) == (
        [item(reopened=True)], [], ["reopened: #5 was shipped in B7 (PR #608): planned again"])


def test_pinned_shipped_and_busy():
    assert bi.split_shipped([item(busy=[{"kind": "branch", "name": "5-x"}])], [B7], {}, [5]) == (
        [item()], [], ["in progress?: #5 (branch 5-x): planned anyway (pinned); sl backlog skip 5 drops it", SHIPPED])


ISSUES = [{"number": 5, "title": "Five", "author": {"login": "max"}, "authorAssociation": "OWNER", "body": "body 5"}]
NEW = {"id": "B1", "topic": "again", "issues": [5], "files": ["a.py"], "depends": [], "decisions": []}


@pytest.fixture
def bk(tmp_path, monkeypatch):
    """`sl backlog` on a temporary root with a fake gh and a fake triage worker that proposes NEW."""
    for var in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(var, raising=False)
    root = tmp_path / "main"
    (root / ".superlite").mkdir(parents=True)
    ns = types.SimpleNamespace(root=root, sd=root / ".superlite")
    monkeypatch.setattr(_backlog_base, "_root", lambda: root)
    monkeypatch.setattr(_backlog_base, "_gh", lambda a: {"nameWithOwner": "o/r", "visibility": "PUBLIC"} if a[:2] == ["repo", "view"] else ISSUES)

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
def test_plan_add_pins_shipped_issue(bk, capsys, open_batch):
    old = [batch("B7", ["old.py"], "shipped", issues=[5], pr=608)]
    old += [batch("B8", ["other.py"], issues=[9])] if open_batch else []
    bs.update(bs.path(bk.root), lambda d: d.update({"batches": old, "repo": "o/r"}))
    rc = bl.main(["plan", "--issues", "5", "--add"])
    out = capsys.readouterr().out
    new = "B9" if open_batch else "B8"
    assert rc == 0, out
    assert SHIPPED in out.splitlines()
    assert f"{new} | #5 | planned | - | - | start" in out.splitlines()
    got = [(b["id"], b["state"], b["issues"]) for b in bs.load(bs.path(bk.root))["batches"]]
    assert got == [(b["id"], b["state"], b["issues"]) for b in old] + [(new, "planned", [5])]
