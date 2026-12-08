import json
import sys
from pathlib import Path

import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402
import opinion_results  # noqa: E402

AGENT = SCRIPTS.parents[2] / "agents" / "final-reviewer.md"


def finding(n=1, **kw):
    return {"file": "a.py", "line": n, "quote": f"x = {n}", "problem": f"p{n}", "fix": "f", **(kw or {"severity": "should"})}


def ok(*items, verdict="CHANGES"):
    return {"status": "ok", "why": "", "verdict": verdict, "findings": list(items)}


SKIPPED = {"status": "skipped", "why": "timed out after 900 s", "verdict": "", "findings": []}


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def test_schema_caps():
    plan, review = opinion_results.schema("plan"), opinion_results.schema("review")
    for s in (plan, review):
        item = s["properties"]["findings"]["items"]
        assert s["additionalProperties"] is False and item["additionalProperties"] is False
        assert sorted(s["required"]) == sorted(s["properties"]) == ["findings", "verdict"]
        assert sorted(item["required"]) == sorted(item["properties"])
        assert s["properties"]["findings"]["maxItems"] == 8
        for name in ("file", "quote", "problem", "fix"):
            assert item["properties"][name]["maxLength"] == 400
    assert plan["properties"]["verdict"]["enum"] == ["APPROVE", "CHANGES"]
    assert plan["properties"]["findings"]["items"]["properties"]["severity"]["enum"] == ["blocker", "should", "nit"]
    assert review["properties"]["verdict"]["enum"] == ["APPROVED", "CHANGES_REQUESTED"]
    tier = review["properties"]["findings"]["items"]["properties"]["tier"]
    assert (tier["type"], tier["minimum"], tier["maximum"]) == ("integer", 1, 3)


def test_write_schema(tmp_path):
    p = opinion_results.write_schema(tmp_path, "review")
    assert p.parent == tmp_path / "opinions" and load(p) == opinion_results.schema("review")


def test_check_output_accepts_example():
    obj = {"verdict": "CHANGES", "findings": [{"file": "a.py", "line": 3, "quote": "x = 1", "problem": "p", "fix": "f", "severity": "should"}]}
    assert opinion_results.check_output("plan", obj) == obj


def test_check_output_rejects():
    with pytest.raises(ValueError) as e:
        opinion_results.check_output("plan", {"verdict": "CHANGES", "findings": [finding(i) for i in range(9)]})
    assert str(e.value) == "malformed output: 9 findings, at most 8"
    with pytest.raises(ValueError) as e:
        opinion_results.check_output("plan", {"verdict": "CHANGES", "findings": [{**finding(), "problem": "x" * 401}]})
    assert str(e.value) == "malformed output: findings[0].problem over 400 characters"
    bad = [{"findings": []}, {"verdict": "CHANGES", "findings": [{**finding(), "line": "3"}]}, [1], "text",
           {"verdict": "APPROVED", "findings": []}, {"verdict": "CHANGES", "findings": ["x"]},
           {"verdict": "CHANGES", "findings": [{**finding(), "severity": ["nit"]}]}]
    for obj in bad:
        with pytest.raises(ValueError, match="^malformed output:"):
            opinion_results.check_output("plan", obj)
    with pytest.raises(ValueError, match="^malformed output:"):
        opinion_results.check_output("review", {"verdict": "APPROVED", "findings": [finding(tier=4)]})


def test_brief_plan_and_review(tmp_path):
    copy = tmp_path / ".superlite" / "opinions" / "plan-1.md"
    plan = opinion_results.brief("plan", tmp_path, [copy])
    for text in (str(copy), "Read-only", "relative to", str(tmp_path), "smaller alternative", "no test"):
        assert text in plan
    packet, diff = tmp_path / "review-packet.md", tmp_path / "review-full.diff"
    review = opinion_results.brief("review", tmp_path, [packet, diff])
    for text in (str(packet), str(diff), "FAST PATH", opinion_results.TIER_RULES, "relative to"):
        assert text in review


def test_tier_rules_match_final_reviewer():
    agent = AGENT.read_text(encoding="utf-8")
    lines = opinion_results.TIER_RULES.splitlines()
    assert len(lines) == 3
    assert all(line in agent for line in lines)


def test_rel_file():
    wt = "/h/.t3/worktrees/r/t3-1"
    assert opinion_results.rel_file(f"{wt}/src/a.py", Path("/r"), wt) == "src/a.py"
    assert opinion_results.rel_file("/r/src/a.py", Path("/r"), None) == "src/a.py"
    assert opinion_results.rel_file("src/a.py", Path("/r"), wt) == "src/a.py"
    assert opinion_results.rel_file("/r2/a.py", Path("/r"), None) == "/r2/a.py"


def test_rel_file_strips_t3_worktree_when_thread_show_failed(tmp_path, monkeypatch):
    # F-T10-1: a failed thread show leaves worktree None; the T3 worktree path must still not reach the report
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path / "t3home"))
    wt = f"{tmp_path}/t3home/worktrees/proj/t3-abc"
    assert opinion_results.rel_file(f"{wt}/src/a.py", Path("/r"), None) == "src/a.py"
    assert opinion_results.rel_file(f"{tmp_path}/t3home/worktrees/proj/a.py", Path("/r"), None) == f"{tmp_path}/t3home/worktrees/proj/a.py"


def test_next_run_counts_copies_and_results(tmp_path):
    assert opinion_results.next_run(tmp_path, "plan") == 1
    d = tmp_path / "opinions"
    d.mkdir()
    for name in ("plan-1.json", "plan-2.md", "review-7.json", "schema-plan.json"):
        (d / name).write_text("{}")
    assert opinion_results.next_run(tmp_path, "plan") == 3


def test_ids_stable_across_runs_and_rejects(tmp_path):
    one = opinion_results.write_results(tmp_path, "plan", 1, tmp_path / "plan-1.md",
                                        {"astra": ok(finding(1), finding(2), finding(3)), "sol": SKIPPED})
    two = opinion_results.write_results(tmp_path, "plan", 2, tmp_path / "plan-2.md", {"astra": ok(finding(1))})
    assert one == tmp_path / "opinions" / "plan-1.json"
    data = load(one)
    assert (data["stage"], data["input"]) == ("plan", str(tmp_path / "plan-1.md"))
    assert data["members"]["astra"]["findings"][0]["id"] == "plan-1-astra-1"
    assert data["members"]["astra"]["rejected"] == data["members"]["sol"]["rejected"] == []
    assert load(two)["members"]["astra"]["findings"][0]["id"] == "plan-2-astra-1"
    assert opinion_results.reject(tmp_path, "plan-1-astra-1", "no") == one
    opinion_results.reject(tmp_path, "plan-1-astra-2", "nein, falsch: ü")
    astra = load(one)["members"]["astra"]
    assert [(f["id"], f["why"]) for f in astra["rejected"]] == [("plan-1-astra-1", "no"), ("plan-1-astra-2", "nein, falsch: ü")]
    assert [f["id"] for f in astra["findings"]] == ["plan-1-astra-3"]


def test_reject_unknown_and_twice(tmp_path):
    opinion_results.write_results(tmp_path, "plan", 1, tmp_path / "p.md", {"astra": ok(finding(1))})
    for fid in ("plan-1-astra-9", "plan-5-astra-1", "plan-1-sol-1", "junk", "../x-1-astra-1"):
        with pytest.raises(KeyError):
            opinion_results.reject(tmp_path, fid, "why")
    opinion_results.reject(tmp_path, "plan-1-astra-1", "why")
    with pytest.raises(ValueError):
        opinion_results.reject(tmp_path, "plan-1-astra-1", "again")


def test_fr_report_shape_and_reject_rewrite(tmp_path):
    items = [finding(1, tier=1), {**finding(2, tier=2), "file": "dir/ü.py", "quote": "s = \"é\""}]
    opinion_results.write_results(tmp_path, "review", 2, tmp_path / "packet.md", {"sol": ok(*items, verdict="CHANGES_REQUESTED")})
    fr = opinion_results.write_fr(tmp_path, 2, 2)
    assert fr == tmp_path / "opinions" / "FR2-sol.json"
    assert load(fr) == {"label": "FR2-sol", "findings": items}
    opinion_results.reject(tmp_path, "review-2-sol-1", "wrong")
    assert load(fr) == {"label": "FR2-sol", "findings": items[1:]}
    got = findings.collect([str(fr)], tmp_path)
    assert [(f["file"], f["quote"], f["tier"]) for f in got] == [("dir/ü.py", "s = \"é\"", 2)]


def test_fr_round_differs_from_run_number(tmp_path):
    opinion_results.write_results(tmp_path, "review", 1, tmp_path / "p.md", {"sol": ok(finding(1, tier=1), finding(2, tier=1))})
    fr = opinion_results.write_fr(tmp_path, 3, 1)
    assert fr.name == "FR3-sol.json"
    opinion_results.reject(tmp_path, "review-1-sol-2", "wrong")
    assert load(fr) == {"label": "FR3-sol", "findings": [finding(1, tier=1)]}


def test_fr_reads_the_calling_run_not_the_latest(tmp_path):
    for n in (1, 2):
        opinion_results.write_results(tmp_path, "review", n, tmp_path / "p.md", {"sol": ok(finding(n, tier=1))})
    fr = opinion_results.write_fr(tmp_path, 1, 1)
    assert load(fr) == {"label": "FR1-sol", "findings": [finding(1, tier=1)]}
    assert load(tmp_path / "opinions" / "review-1.json")["round"] == 1
    assert "round" not in load(tmp_path / "opinions" / "review-2.json")


def test_fr_none_when_sol_skipped(tmp_path):
    assert opinion_results.write_fr(tmp_path, 1, 1) is None
    opinion_results.write_results(tmp_path, "review", 1, tmp_path / "p.md", {"sol": SKIPPED})
    assert opinion_results.write_fr(tmp_path, 1, 1) is None
    assert not (tmp_path / "opinions" / "FR1-sol.json").exists()


def test_write_results_refuses_overwrite(tmp_path):
    p = opinion_results.write_results(tmp_path, "plan", 1, tmp_path / "p.md", {"astra": ok(finding(1))})
    before = p.read_bytes()
    with pytest.raises(FileExistsError):
        opinion_results.write_results(tmp_path, "plan", 1, tmp_path / "p.md", {"astra": SKIPPED})
    assert p.read_bytes() == before


def test_brief_without_root_points_at_the_working_directory(tmp_path):
    copy = tmp_path / "state" / "plan-1.md"
    t3 = opinion_results.brief("plan", None, [copy])
    assert "Repository root: your current working directory." in t3 and "relative to the root" in t3
    assert "None" not in t3.split("\n\n")[1]
    assert str(copy) in t3
    codex = opinion_results.brief("plan", tmp_path, [copy])
    assert f"Repository root: {tmp_path}." in codex and "current working directory" not in codex
