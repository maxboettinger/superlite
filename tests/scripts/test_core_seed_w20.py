"""W2.0: the new L0 helpers (jsonfile.read_json/read_jsonl, proc.new_nonce/now_ms), schedule_defaults matching the
`schedule` parser defaults, and the moved names staying importable from their flat donors."""
import json
import sys
import time

import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from superlite.orchestrator import schedule as osched  # noqa: E402
import plan_tools  # noqa: E402
from superlite.core import jsonfile, plan as core_plan, proc  # noqa: E402


def test_read_json_returns_any_value_or_default(tmp_path):
    p = tmp_path / "a.json"
    assert jsonfile.read_json(p, {"d": 1}) == {"d": 1}
    p.write_text(json.dumps([1, 2]), encoding="utf-8")
    assert jsonfile.read_json(str(p)) == [1, 2]
    p.write_text("{not json", encoding="utf-8")
    assert jsonfile.read_json(p, "fallback") == "fallback"
    p.write_bytes(b'"\xff"')
    assert jsonfile.read_json(p, "bad") == "bad"
    assert jsonfile.read_json(p, errors="replace") == "�"


def test_read_jsonl_keeps_objects_in_order(tmp_path):
    p = tmp_path / "a.jsonl"
    assert jsonfile.read_jsonl(p) == []
    p.write_text('{"a": 1}\n[1]\nbroken\n\n{"b": 2}\n', encoding="utf-8")
    assert jsonfile.read_jsonl(str(p)) == [{"a": 1}, {"b": 2}]


def test_new_nonce_is_16_hex_and_fresh():
    a, b = proc.new_nonce(), proc.new_nonce()
    assert len(a) == 16 and int(a, 16) >= 0 and a != b


def test_now_ms_is_wall_clock_milliseconds():
    before = int(time.time() * 1000)
    assert before <= proc.now_ms() <= int(time.time() * 1000)


def test_schedule_defaults_match_the_parser():
    parsed = vars(plan_tools.build_parser().parse_args(["schedule", "--plan", "p.md"]))
    parsed.pop("func", None)
    assert vars(osched.schedule_defaults("p.md")) == parsed


@pytest.mark.parametrize("donor,names", [
    ("plan_tools", ["Plan", "PlanError", "resolve_plan", "effective_times", "schedule_report", "insert_schedule"]),
    ("next_tasks", ["parse_plan", "parse_owns", "brace_expand"]),
    ("fleet_io", ["review_hints", "hint_lines", "project_dir"]),
])
def test_donors_keep_the_moved_names(donor, names):
    mod = __import__(donor)
    for name in names:
        assert hasattr(mod, name), f"{donor}.{name}"
    assert plan_tools.Plan is core_plan.Plan
