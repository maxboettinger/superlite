"""backlog status passes the state dir; triage and proposal reads name a JSON error (#1308, #1316)."""
import json
import os
import shlex
import sys

from backlog_fixtures import batch
from helpers.backlog import bk, cli, load, bl, bs, BATCH  # noqa: F401  bk is the CLI fixture
from helpers.backlog import backlog_run_bk as run_bk, br, put, run  # noqa: F401  run_bk is the backlog_run fixture
import backlog_brief as real_bb

BROKEN = '```json\n{"batches": [{"id": "B1", "files": ["\\.github/x.yml"]}]}\n```'
PATH_FIX = "Invalid \\escape: line"


def test_cmd_status_passes_state_dir(bk, capsys, monkeypatch):
    seen = {}

    def lines(d, all_=False, sd=None):
        seen["sd"] = sd
        return ["backlog: stub"]
    monkeypatch.setattr(bs, "status_lines", lines)
    cli(capsys, "status")
    assert seen["sd"] == bk.root / ".superlite"


def test_status_shows_question_hint(bk, capsys, tmp_path):
    wt = tmp_path / "wt"
    q = wt / ".superlite" / "question.json"
    q.parent.mkdir(parents=True)
    q.write_text("{}")
    os.utime(q, (2.0, 2.0))
    cli(capsys, "plan")
    bs.update(bs.path(bk.root), lambda d: bs.batch(d, "B1").update({"state": "running", "lead": "W2", "since": 1000, "worktree": str(wt)}))
    rc, out = cli(capsys, "status")
    assert "lead W2 wrote question.json, still running: sl backlog wait" in out


def triage(bk, report):
    """_triage with the worker stubbed; the report file holds `report`."""
    rp = bk.sd / "fleet" / "reports" / "triage.md"
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(report)
    sys.modules["superlite.fleet.io"].wait = lambda sd, ids, ms: [{"id": ids[0], "status": "DONE"}]
    sys.modules["superlite.fleet.io"].send_brief = lambda *a, **k: None
    return bl._triage(bk.sd, bk.root, [{"number": 1, "title": "One", "body": "b"}], "o/r", "standard", 1), rp


def test_triage_blocked_names_error(bk):
    (prop, err), rp = triage(bk, "Status: DONE\n" + BROKEN)
    assert prop is None and len(err) == 1
    assert err[0].startswith("BLOCKED: proposal block is not valid JSON: ") and PATH_FIX in err[0]
    assert err[0].endswith(f"repair it in {rp} and run sl backlog plan --proposal {rp}")


def broken_worker(bk):
    """The triage worker writes the broken block; the report path."""
    rp = bk.sd / "fleet" / "reports" / "triage.md"

    def wait(sd, ids, ms):
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text("Status: DONE\n" + BROKEN)
        return [{"id": ids[0], "status": "DONE"}]
    sys.modules["superlite.fleet.io"].wait = wait
    return rp


def test_added_plan_repair_command_works_with_the_named_flags(bk, capsys):
    bk.batches = [{**BATCH, "issues": [1]}]
    assert cli(capsys, "plan")[0] == 0
    rp = broken_worker(bk)
    rc, out = cli(capsys, "plan", "--issues", "#2", "--add")
    lines = out.splitlines()
    assert rc == 3 and lines[-2].endswith(f"run sl backlog plan --proposal {rp}")
    assert lines[-1] == "keep this plan's flags on that command: --issues '#2' --add"
    rp.write_text("Status: DONE\n```json\n" + json.dumps({"batches": [{**BATCH, "id": "B2", "issues": [2]}]}) + "\n```")
    rc, out = cli(capsys, "plan", "--proposal", str(rp), *shlex.split(lines[-1].split(": ", 1)[1]))
    assert rc == 0 and [b["issues"] for b in load(bk)["batches"]] == [[1], [2]]


def test_reset_plan_repair_names_every_flag(bk, capsys):
    broken_worker(bk)
    rc, out = cli(capsys, "plan", "--reset", "--max-batches", "3", "--github")
    assert rc == 3 and out.splitlines()[-1] == "keep this plan's flags on that command: --max-batches 3 --reset --github"


def test_plain_plan_repair_adds_no_flag_line(bk, capsys):
    rp = broken_worker(bk)
    rc, out = cli(capsys, "plan")
    assert rc == 3 and out.splitlines()[-1].endswith(f"run sl backlog plan --proposal {rp}")


def test_triage_without_block_keeps_message(bk):
    (prop, err), _ = triage(bk, "Status: DONE\nnothing")
    assert prop is None and err == ["BLOCKED: no proposal block in the triage report"]


def test_read_proposal_names_error(tmp_path):
    f = tmp_path / "p.md"
    f.write_text(BROKEN)
    o, err = bl._read_proposal(str(f))
    assert o is None and err.startswith(f"BLOCKED: proposal {f} is not valid JSON: ") and PATH_FIX in err


def test_read_proposal_no_object_keeps_message(tmp_path):
    f = tmp_path / "p.json"
    f.write_text("[]")
    assert bl._read_proposal(str(f)) == (None, f"BLOCKED: proposal {f} holds no JSON object")


def test_briefs_of_one_start_round_list_each_other_as_started(run_bk, capsys, monkeypatch, tmp_path):
    """A start --cap 2 round and a later build handover never list a starting batch as unstarted (#1294)."""
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", real_bb)  # the fixture's stub writes no file lines
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "run-configs.json").write_text(json.dumps({"configs": {"default": {"lead": {"build_model": "sonnet", "build_effort": "high"}}}}))
    put(run_bk, batch("B1", ["a.py"]), batch("B2", ["b.py"]), batch("B3", ["c.py"]))
    # the snapshot the start route takes before cmd_start: every batch still planned
    monkeypatch.setattr(real_bb, "STANDING", {"note": "", "owned": bl.open_batches(bs.load(bs.path(run_bk.root)))})
    assert run(capsys, "start", "--cap", "2")[0] == 0

    def check(bid, other, name="lead.md"):
        wt = run_bk.root / ".claude" / "worktrees" / f"superlite-{bid.lower()}-t"
        lines = (wt / ".superlite" / "briefs" / name).read_text().splitlines()
        started = next(x for x in lines if x.startswith(real_bb.STARTED_LINE))
        later = next(x for x in lines if x.startswith(real_bb.LATER_LINE))
        assert f"{other} (running) " in started and "B3" not in started
        assert later == real_bb.LATER_LINE + "B3 (planned) c.py."

    check("B1", "B2")
    check("B2", "B1")

    wt = run_bk.root / ".claude" / "worktrees" / "superlite-b1-t"
    (wt / ".superlite" / "run-config.json").write_text(json.dumps(br.run_config.resolve(None, run_bk.root)))
    monkeypatch.setattr(br, "plan_errors", lambda w, p: [])
    run_bk.states["sl-m-W1"] = "done"
    run_bk.stops["W1"] = {"t": 6000, "last": "Status: DONE planned: docs/plans/p.md"}
    assert "B1 building lead=W3" in run(capsys, "wait", "--timeout", "0")[1]
    check("B1", "B2", "lead-build.md")
