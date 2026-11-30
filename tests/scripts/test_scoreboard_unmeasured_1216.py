import json
import sys

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import batch_grade  # noqa: E402
import scoreboard as sb  # noqa: E402
from test_batch_cost_680 import TOK0, _root, bc  # noqa: E402,F401

LEGACY = {"n": 8, "cost_usd": 0.0}


def row(n, lead=3.0, wt=None):
    return {"row": "batch", "batch": f"B{n}", "end": "shipped", "lead": {"cost_usd": lead, "turns": 60},
            "workers_total": wt if wt is not None else {"n": 2, "cost_usd": 1.0, "unmeasured": 0},
            "grade": {"points": 1, "tasks": 4, "first_time_pass": 4, "letter": "A"}}


def transcript(p):
    e = {"type": "assistant", "isSidechain": True,
         "message": {"id": "m1", "model": "claude-sonnet-4-5",
                     "usage": {"input_tokens": 4, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200, "output_tokens": 50}}}
    p.write_text(json.dumps(e) + "\n", encoding="utf-8")


def stops(sd, items):
    lines = [{"ev": "stop", "t": i + 1, "agent_id": wid, "type": "fleet:superlite:implementer", "transcript": path}
             for i, (wid, path) in enumerate(items)]
    (sd / "metrics.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")


def fleet(sd, ws):
    sd.mkdir(exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"workers": {w: {"role": r} for w, r in ws.items()}}), encoding="utf-8")


def test_workers_unmeasured_examples():
    f = sb.workers_unmeasured
    assert f({"workers_total": {"n": 3, "cost_usd": 1.0, "unmeasured": 1}}) is True
    assert f({"workers_total": {"n": 2}}) is True
    assert f({"workers_total": {"n": 2, "cost_usd": 1.0, "unmeasured": 0}}) is False
    assert f({"lead": {"cost_usd": 1.0}}) is False
    assert f({"workers_total": {"n": 0, "cost_usd": 0.0}}) is False
    assert f({"workers_total": {"n": 2, "cost_usd": 0.0}}) is True
    assert f({"workers_total": "x"}) is False


def test_metrics_unmeasured_count_has_no_total():
    m = sb.metrics({"lead": {"cost_usd": 3.0, "turns": 60}, "workers_total": {"n": 3, "cost_usd": 1.0, "unmeasured": 1}})
    assert m == {"lead_usd": 3.0, "total_usd": None, "lead_turns": 60.0, "points": None, "first_pass": None}
    assert sb.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"n": 15, "cost_usd": 0.0}})["total_usd"] is None


def test_metrics_legacy_zero_or_missing_cost():
    assert sb.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"n": 15}})["total_usd"] is None
    assert sb.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"n": 0, "cost_usd": 0.0}})["total_usd"] == 3.0
    assert sb.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"cost_usd": 1.0}})["total_usd"] == 4.0
    assert sb.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"n": 2, "cost_usd": 1.0, "unmeasured": 0}})["total_usd"] == 4.0


def _rows46():
    return ([row(i, wt=LEGACY) for i in range(16)] + [row(i + 16) for i in range(15)]
            + [row(i + 31, wt={"n": 2, "cost_usd": 2.0, "unmeasured": 0}) for i in range(15)])


def test_board_baseline_median_skips_unmeasured():
    b = sb.board(_rows46())
    assert b["metrics"]["total_usd"] == {"base": 4.0, "now": 5.0}
    assert b["metrics"]["lead_usd"] == {"base": 3.0, "now": 3.0}
    assert b["baseline"] == 31
    assert not [f for f in b["flags"] if f.startswith("total_usd")]


def test_outlier_skips_unmeasured_row():
    rows = [row(i) for i in range(15)] + [row(i + 15) for i in range(14)]
    rows.append(row(99, lead=20.0, wt={"n": 3, "cost_usd": 1.0, "unmeasured": 1}))
    b = sb.board(rows)
    assert not [o for o in b["outliers"] if o.startswith("B99 cost")]
    assert b["metrics"]["lead_usd"]["now"] == 3.0


def test_cli_header_names_unmeasured(tmp_path, capsys):
    p = tmp_path / ".superlite" / "batch-costs.jsonl"
    p.parent.mkdir()
    p.write_text("".join(json.dumps(r) + "\n" for r in _rows46()), encoding="utf-8")
    assert sb.main(["--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "scoreboard: 15 now, 31 baseline, window 15, 16 unmeasured"
    p.write_text("".join(json.dumps(row(i)) + "\n" for i in range(46)), encoding="utf-8")
    assert sb.main(["--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "scoreboard: 15 now, 31 baseline, window 15"


def test_workers_counts_missing_and_unreadable_transcripts(tmp_path):
    sd = tmp_path / "sd"
    fleet(sd, {"W1": "implementer", "W2": "implementer", "W3": "fixer", "W4": "implementer"})
    t1 = tmp_path / "w1.jsonl"
    transcript(t1)
    stops(sd, [("W1", str(t1)), ("W2", str(tmp_path / "gone.jsonl")), ("W4", str(tmp_path))])
    w = batch_grade.workers(sd)
    assert w["implementer"]["n"] == 3 and w["implementer"]["unmeasured"] == 2
    assert w["implementer"]["tokens"]["cache_read"] == 1000 and w["implementer"]["cost_usd"] > 0
    assert w["fixer"]["n"] == 1 and w["fixer"]["unmeasured"] == 1 and w["fixer"]["cost_usd"] == 0.0


def test_workers_session_usage_error_is_unmeasured(tmp_path, monkeypatch):
    sd = tmp_path / "sd"
    fleet(sd, {"W1": "implementer"})
    t1 = tmp_path / "w1.jsonl"
    transcript(t1)
    stops(sd, [("W1", str(t1))])

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(batch_grade.metrics, "session_usage", boom)
    w = batch_grade.workers(sd)
    assert w["implementer"]["n"] == 1 and w["implementer"]["unmeasured"] == 1 and w["implementer"]["cost_usd"] == 0.0


def test_workers_empty_transcript_is_measured(tmp_path):
    sd = tmp_path / "sd"
    fleet(sd, {"W1": "implementer"})
    t1 = tmp_path / "w1.jsonl"
    t1.write_text("", encoding="utf-8")
    stops(sd, [("W1", str(t1))])
    w = batch_grade.workers(sd)
    assert w["implementer"]["unmeasured"] == 0 and w["implementer"]["cost_usd"] == 0.0
    assert batch_grade._readable(str(tmp_path / "nope")) is False
    assert batch_grade._readable(str(tmp_path)) is False


def test_build_row_sums_unmeasured(bc, tmp_path):
    root = _root(tmp_path)
    d = root / ".superlite" / "backlog"
    d.mkdir(parents=True)
    snap = {"workers": {"implementer": {"n": 2, "tokens": dict(TOK0), "cost_usd": 0.4, "unmeasured": 1},
                        "fixer": {"n": 1, "tokens": dict(TOK0), "cost_usd": 0.0, "unmeasured": 1}}, "tests": {}, "quality": {}}
    (d / "B1.snapshot.json").write_text(json.dumps(snap))
    r = bc.build_row(root, {"id": "B1", "lead": "W3", "worktree": str(tmp_path / "gone")}, "shipped")
    wt = r["workers_total"]
    assert wt["unmeasured"] == 2 and wt["n"] == 3 and wt["cost_usd"] == 0.4
    assert sb.metrics(r)["total_usd"] is None
    del snap["workers"]["implementer"]["unmeasured"], snap["workers"]["fixer"]["unmeasured"]
    (d / "B2.snapshot.json").write_text(json.dumps(snap))
    r = bc.build_row(root, {"id": "B2", "lead": "W3", "worktree": str(tmp_path / "gone")}, "shipped")
    assert r["workers_total"]["unmeasured"] == 0
