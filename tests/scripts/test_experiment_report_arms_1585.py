"""experiment report keeps every arm (#1585)."""
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import experiment as ex  # noqa: E402


@pytest.fixture
def root(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    r = tmp_path / "proj"
    (r / ".superlite").mkdir(parents=True)
    return r


def row(arm, n, arms=None, exp="x", **kw):
    r = {"row": "replay", "experiment": exp, "batch": f"c#{n}", "arm": arm, "end": "merged", "cost_usd": 1.0, "quality": 80}
    if arms is not None:
        r["arms"] = arms
    r.update(kw)
    return r


def write(tmp_path, rows):
    f = tmp_path / "rows.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return f


def cli(root, capsys, *argv):
    rc = ex.main(["report", "--root", str(root), *argv])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def test_rows_arms_union_first_seen():
    rows = [{"arms": ["s", "o", "f"], "arm": "s"}, {"arms": ["h", "s", "o"], "arm": "h"}]
    assert ex.rows_arms(rows) == ["s", "o", "f", "h"]
    assert ex.rows_arms([{"arm": "a"}, {"arm": "b"}, {"arm": "a"}]) == ["a", "b"]
    assert ex.rows_arms([]) == []
    assert ex.rows_arms([{"arms": "s", "arm": 3}, {"arms": None}]) == []


def test_report_rows_file_keeps_every_arm(root, capsys, tmp_path):
    rows = []
    for i in (1, 2):
        rows += [row("s", i, ["s", "o", "f"]), row("o", i, ["s", "o", "f"]),
                 row("h", i, ["h", "s", "o"]), row("f", i)]
    f = write(tmp_path, rows)
    rc, out, err = cli(root, capsys, "x", "--rows", str(f))
    assert rc == 0, err
    for a in "sofh":
        assert f"{a}: 2 batches" in out
    assert "(baseline s)" in out.splitlines()[0]
    assert "excluded (arm not in the experiment)" not in out
    rc, out, _ = cli(root, capsys, "x", "--rows", str(f), "--json")
    j = json.loads(out)
    assert j["excluded_arms"] == {}
    assert set(j["arms"]) == set("sofh")
    _, text, _ = cli(root, capsys, "x", "--rows", str(f))
    pos = [text.index(f"\n{a}: 2 batches") for a in "sofh"]
    assert pos == sorted(pos)


def test_report_store_arms_counts_foreign_arm(root, capsys, tmp_path):
    (root / ".superlite" / "experiments.json").write_text(json.dumps(
        {"active": None, "experiments": {"x": {"id": "x", "arms": ["s", "o"], "configs": {}, "margin": 10.0, "min_per_arm": 2}}}))
    rows = [row("s", 1), row("s", 2), row("o", 1), row("o", 2), row("h", 1), row("h", 2), row("h", 3)]
    f = write(tmp_path, rows)
    rc, out, err = cli(root, capsys, "x", "--rows", str(f))
    assert rc == 0, err
    assert out.rstrip("\n").splitlines()[-1] == "excluded (arm not in the experiment): h 3"
    rc, out, _ = cli(root, capsys, "x", "--rows", str(f), "--json")
    assert json.loads(out)["excluded_arms"] == {"h": 3}


def test_excluded_arms_skips_skipped_and_other_rows():
    rows = [{"row": "replay", "batch": "c#1", "arm": "h"}, {"row": "replay", "batch": "c#1", "arm": "h"},
            {"row": "replay", "batch": "c#2", "arm": "s"}]
    assert ex.excluded_arms(rows, ["s"]) == {"h": 1}
    rows = [{"row": "replay", "batch": "c#1", "arm": "h", "end": "skipped"},
            {"row": "main", "batch": "c#2", "arm": "k"}, {"row": "batch", "batch": "c#3", "arm": "k"},
            {"row": "batch", "batch": "c#4", "arm": 5}]
    assert ex.excluded_arms(rows, ["s"]) == {"k": 1}


def test_report_no_arms_still_unknown(root, capsys, tmp_path):
    f = write(tmp_path, [{"row": "replay", "experiment": "x", "batch": "c#1"}])
    rc, _, err = cli(root, capsys, "x", "--rows", str(f))
    assert rc == 2 and "unknown experiment x" in err


def test_rows_arms_seeds_first_declared_list():
    assert ex.rows_arms([{"arm": "h"}, {"arms": ["s", "o"], "arm": "s"}]) == ["s", "o", "h"]
    assert ex.rows_arms([{"arm": "a"}, {"arm": "b"}]) == ["a", "b"]


def test_excluded_arms_newest_row_wins():
    a = {"row": "replay", "batch": "c#1", "arm": "h"}
    b = {"row": "replay", "batch": "c#1", "arm": "h", "end": "skipped"}
    assert ex.excluded_arms([a, b], ["s"]) == {}
    assert ex.excluded_arms([b, a], ["s"]) == {"h": 1}


def test_excluded_arms_unhashable_fields_skipped():
    rows = [{"row": "batch", "batch": "c#1", "arm": ["x"]}, {"row": "batch", "batch": {"k": 1}, "arm": "h"}]
    assert ex.excluded_arms(rows, ["s"]) == {"h": 1}
