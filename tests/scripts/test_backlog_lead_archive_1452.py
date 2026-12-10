"""A backlog batch lead's run reaches the main checkout before its worktree goes (#1452)."""
import json
import sys
import types
from datetime import datetime

import pytest
from backlog_fixtures import batch
from test_backlog_ship import locked, ship, sh  # noqa: F401  (sh is a fixture)
from test_orchestrator_end_archive_843 import make_run
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402
import backlog_run  # noqa: E402
import backlog_state as bs  # noqa: E402
from superlite.backlog import shipped as _backlog_shipped  # noqa: E402
import fleet_lead as fl  # noqa: E402
import orchestrator  # noqa: E402

RUN_FILES = ("progress.md", "stable.json", "metrics.jsonl")


@pytest.fixture(autouse=True)
def private_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))


def records(sd):
    sd.mkdir(exist_ok=True)
    (sd / "orchestrator.json").write_text(json.dumps({"mode": "ai", "time": datetime.now().isoformat(timespec="seconds")}))


def lead_run(tmp_path, bid="B9"):
    (tmp_path / "r").mkdir()
    main, wt, sd, _ = make_run(tmp_path / "r", brief=f"# Lead brief: {bid} (topic)\n")
    records(sd)
    return types.SimpleNamespace(main=main, wt=wt, sd=sd, runs=main / ".superlite" / "runs")


@pytest.fixture
def run(tmp_path):
    return lead_run(tmp_path)


def archived(r, bid):
    folders = list(r.runs.iterdir())
    assert len(folders) == 1 and json.loads((folders[0] / "run.json").read_text())["batch"] == bid


def test_archive_moves_batch_lead_records_to_main_runs(run):
    line = fl.archive_batch_lead_run(run.wt, "B9", run.main)
    assert line.startswith("B9 lead run archived: orchestrator: run ended;")
    archived(run, "B9")
    assert not any((run.sd / f).exists() for f in RUN_FILES)
    assert (run.sd / "briefs" / "lead.md").is_file()


def test_archive_skips_another_batch(tmp_path):
    r = lead_run(tmp_path, "B8")
    assert fl.archive_batch_lead_run(r.wt, "B9", r.main) is None
    assert (r.sd / "progress.md").is_file()


def test_archive_skips_main_checkout(run):
    assert fl.archive_batch_lead_run(run.wt, "B9", run.wt) is None
    assert all((run.sd / f).exists() for f in RUN_FILES) and not run.runs.exists()


def test_archive_nothing_to_end_is_none(tmp_path):
    wt = tmp_path / "wt"
    (wt / ".superlite" / "briefs").mkdir(parents=True)
    (wt / ".superlite" / "briefs" / "lead.md").write_text("# Lead brief: B9 (topic)\n")
    assert fl.archive_batch_lead_run(wt, "B9") is None
    assert not (wt / ".superlite" / "runs").exists()


def test_archive_error_is_a_line(run, monkeypatch):
    def boom(*a, **k):
        raise OSError("boom")
    monkeypatch.setattr(orchestrator, "end", boom)
    assert fl.archive_batch_lead_run(run.wt, "B9", run.main) == "B9 lead run not archived: boom"


def merge_setup(sh, capsys, tmp_path, bid, rc, out):
    r = lead_run(tmp_path, bid)
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").update({"worktree": str(r.wt)}))
    locked(sh, capsys)
    body = tmp_path / "b.md"
    body.write_text("Batch B1.\n")
    r.at_ship = []

    def fake(cmd, cwd, timeout=None):
        if cmd[:2] == ["maxapp", "ship"]:
            r.at_ship.append((r.sd / "progress.md").exists())
            return rc, out
        return 0, ""
    return r, fake, ("B1", "merge", "--title", "t", "--body-file", str(body))


def test_merge_archives_before_maxapp_ship(sh, capsys, tmp_path, monkeypatch):
    r, fake, argv = merge_setup(sh, capsys, tmp_path, "B1", 0, "merged #12 as abc\n")
    monkeypatch.setattr(sys.modules["superlite.backlog.ship"], "_run", fake)
    code, text = ship(capsys, *argv)
    assert code == 0 and r.at_ship == [False]
    assert "B1 lead run archived: " in text
    archived(r, "B1")


RED = "lock held: fix with fixers (reopen the run first: sl orchestrator set ai --plan .superlite), commit, run merge again"


@pytest.mark.parametrize("bid, tail", [("B1", RED), ("B8", "lock held: fix with fixers, commit, run merge again")])
def test_merge_red_after_archive_says_reopen(sh, capsys, tmp_path, monkeypatch, bid, tail):
    _, fake, argv = merge_setup(sh, capsys, tmp_path, bid, 3, "check failed\n")
    monkeypatch.setattr(sys.modules["superlite.backlog.ship"], "_run", fake)
    code, text = ship(capsys, *argv)
    assert code == 6 and text.rstrip().endswith("; " + tail)


def removal_setup(tmp_path, monkeypatch):
    r = lead_run(tmp_path, "B1")
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: None))
    r.b = batch("B1", ["a.py"], "running", lead="W1", worktree=str(r.wt), branch="feat")
    bs.update(bs.path(r.main), lambda d: d.update({"repo": "o/r", "batches": [r.b]}))
    r.at_removal = []

    def remove(root, wt, branch, bid, head=None):
        r.at_removal.append((r.sd / "progress.md").exists())
        return [f"{bid} worktree {wt} removed"]
    monkeypatch.setattr(_backlog_shipped, "remove_worktree", remove)
    monkeypatch.setattr(_backlog_shipped, "_run", lambda cmd, cwd, timeout=None: (0, ""))
    return r


def test_shipped_done_archives_before_cleanup(tmp_path, monkeypatch):
    r = removal_setup(tmp_path, monkeypatch)
    out = backlog_run._shipped(bs.path(r.main), r.main / ".superlite", r.main, r.b, str(r.wt), push=False)
    assert r.at_removal == [False]
    assert any(x.startswith("B1 lead run archived: ") for x in out)
    archived(r, "B1")


def test_drop_worktree_archives_before_removal(tmp_path, monkeypatch):
    r = removal_setup(tmp_path, monkeypatch)
    out = backlog_run.drop_worktree(r.main, r.b)
    assert r.at_removal == [False]
    assert out[0].startswith("B1 lead run archived: ")
    archived(r, "B1")


def test_ci_rule_names_merge_archive():
    text = bb.CI_RULE.format(sl="/x/sl", bid="B9")
    for part in ("`/x/sl orchestrator end`) right before `maxapp ship`", ".superlite/runs/", "run no `orchestrator end` yourself",
                 "`/x/sl orchestrator set ai --plan .superlite` before you dispatch fixers"):
        assert part in text


@pytest.mark.parametrize("doc", [SCRIPTS.parent / "backlog.md", SCRIPTS.parents[2] / "docs" / "fleet.md"])
def test_backlog_md_and_fleet_doc_name_merge_archive(doc):
    lines = doc.read_text(encoding="utf-8").splitlines()
    assert any("#1452" in x and "orchestrator end" in x for x in lines)


@pytest.mark.parametrize("brief", [None, "brief B1\n", "# Lead brief: B8 (topic)\n"])
def test_archive_step_without_a_lead_brief_leaves_fleet_lead_alone(tmp_path, monkeypatch, brief):
    (tmp_path / "wt" / ".superlite" / "briefs").mkdir(parents=True)
    if brief:
        (tmp_path / "wt" / ".superlite" / "briefs" / "lead.md").write_text(brief)
    monkeypatch.setitem(sys.modules, "superlite.fleet.lead", types.SimpleNamespace())
    assert backlog_run._archive_lead(tmp_path, tmp_path / "wt", "B1") == []
