"""bench_rollup: pure roll-up of a trial's node list into totals, the accounting check and cost per success."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_rollup as rb  # noqa: E402
from tools.bench.bench_record import NodeRecord, Usage  # noqa: E402

NONE5 = dict(fresh_input=None, cache_write_5m=None, cache_write_1h=None, cache_read=None, output=None)
W = {"models": {"opus": {"fresh_input": 1.0, "cache_write_5m": 1.25, "cache_write_1h": 2.0, "cache_read": 0.1,
                         "output": 5.0}}}


def _u(**kw) -> Usage:
    base = dict(fresh_input=0, cache_write_5m=0, cache_write_1h=0, cache_read=0, output=0)
    base.update(kw)
    return Usage(**base)


def _node(id_: str = "root", parent: str | None = None, depth: int = 0, launch: str = "headless", **kw) -> NodeRecord:
    base = dict(id=id_, parent=parent, depth=depth, role="root" if depth == 0 else "worker", launch=launch,
                model="opus")
    base.update(kw)
    return NodeRecord(**base)


def test_contract_example():
    t = rb.rollup([_node(usage=_u(fresh_input=100)), _node("c", "root", 1, "agent", usage=_u(fresh_input=50))], {})
    assert t.usage.fresh_input == 150
    assert (t.agents, t.depth, t.accounting_gap, t.unknown_nodes) == (1, 1, None, 0)


def test_parent_holds_own_usage_only():
    nodes = [_node(usage=_u(output=100)), _node("a", "root", 1, "agent", usage=_u(output=20)),
             _node("b", "a", 2, "agent", usage=_u(output=3))]
    t = rb.rollup(nodes, W)
    assert t.usage.output == 123
    assert (t.agents, t.depth) == (2, 2)


def test_unknown_stays_unknown():
    nodes = [_node(usage=_u(fresh_input=10, output=7)), _node("a", "root", 1, "fleet", usage=Usage(**NONE5)),
             _node("b", "root", 1, "agent", usage=_u(fresh_input=5, output=1))]
    t = rb.rollup(nodes, W)
    assert t.unknown_nodes == 1
    assert (t.usage.fresh_input, t.usage.output) == (15, 8)
    assert t.weighted_tokens is None


def test_partial_unknown_node():
    nodes = [_node(usage=_u(fresh_input=100, cache_read=50, output=10)),
             _node("a", "root", 1, "agent", usage=_u(fresh_input=20, cache_read=5, output=None))]
    session = _u(fresh_input=120, cache_read=55, output=999)
    t = rb.rollup(nodes, W, session)
    assert t.unknown_nodes == 1
    assert (t.usage.fresh_input, t.usage.cache_read) == (120, 55)
    assert t.usage.output == 10
    assert t.weighted_tokens is None
    assert t.accounting_gap == 0.0


def test_gap_largest_bucket():
    tree = _u(fresh_input=1000, cache_read=100000, output=90)
    session = _u(fresh_input=1000, cache_read=100000, output=100)
    assert abs(rb.accounting_gap(tree, session) - 0.1) < 1e-9


def test_gap_over_tolerance_nulls_tokens():
    nodes = [_node(usage=_u(fresh_input=97, output=10)), _node("a", "root", 1, "agent", usage=_u(output=0)),
             _node("b", "root", 1, "fleet", usage=_u(output=4))]
    t = rb.rollup(nodes, W, _u(fresh_input=100, output=10))
    assert abs(t.accounting_gap - 0.03) < 1e-9
    assert t.usage == Usage(None, None, None, None, None, None)
    assert (t.sent_once, t.reprocessed, t.weighted_tokens) == (None, None, None)
    assert t.unknown_nodes == 3


def test_gap_within_tolerance_keeps_tokens():
    t = rb.rollup([_node(usage=_u(fresh_input=98))], W, _u(fresh_input=100))
    assert abs(t.accounting_gap - 0.02) < 1e-9
    assert t.usage.fresh_input == 98
    assert t.unknown_nodes == 0


def test_gap_in_process_only():
    nodes = [_node(usage=_u(output=60)), _node("a", "root", 1, "agent", usage=_u(output=40)),
             _node("w", "root", 1, "fleet", usage=_u(output=500)),
             _node("wa", "w", 2, "agent", usage=_u(output=70))]
    t = rb.rollup(nodes, W, _u(output=100))
    assert t.accounting_gap == 0.0
    assert t.usage.output == 670


def test_gap_zero_denominator():
    assert rb.accounting_gap(_u(output=5), _u()) is None
    assert rb.accounting_gap(_u(output=5), None) is None


def test_gap_skips_unknown_bucket():
    tree = _u(fresh_input=100, output=None)
    session = _u(fresh_input=100, output=50)
    assert rb.accounting_gap(tree, session) == 0.0
    assert rb.accounting_gap(Usage(**NONE5), session) is None


def test_weighted_tokens():
    nodes = [_node(usage=_u(fresh_input=10, cache_write_5m=4, cache_write_1h=1, cache_read=100, output=2))]
    assert rb.rollup(nodes, W).weighted_tokens == 10 + 5 + 2 + 10 + 10


def test_weighted_missing_model():
    nodes = [_node(usage=_u(fresh_input=10)), _node("a", "root", 1, "agent", model="haiku", usage=_u(fresh_input=1))]
    assert rb.rollup(nodes, W).weighted_tokens is None
    assert rb.rollup([_node(model=None, usage=_u(fresh_input=1))], W).weighted_tokens is None


def test_null_output_work_time_kept():
    t = rb.rollup([_node(usage=_u(output=None), sent=1000, stopped=31000)], W)
    assert t.usage.output is None
    assert t.work_s == 30.0


def test_sent_once_reprocessed():
    t = rb.rollup([_node(usage=_u(fresh_input=10, cache_write_5m=5, cache_write_1h=3, cache_read=40))], W)
    assert (t.sent_once, t.reprocessed) == (18, 40)


def test_times_derived():
    t = rb.rollup([_node(sent=0, stopped=60000, collected=72000)], W)
    assert (t.work_s, t.collect_wait_s) == (60.0, 12.0)
    t = rb.rollup([_node()], W)
    assert (t.work_s, t.collect_wait_s) == (None, None)


def test_peak_mem_is_largest():
    nodes = [_node(peak_mem_bytes=7), _node("a", "root", 1, "agent", peak_mem_bytes=3),
             _node("b", "root", 1, "agent")]
    assert rb.rollup(nodes, W).peak_mem_bytes == 7


def test_cpu_from_process_nodes():
    nodes = [_node(cpu_s=1.0), _node("a", "root", 1, "fleet", cpu_s=0.5), _node("b", "root", 1, "agent")]
    assert rb.rollup(nodes, W).cpu_s == 1.5
    assert rb.rollup([_node()], W).cpu_s is None


def test_retries_per_kind():
    nodes = [_node(), _node("a", "root", 1, "fleet"), _node("b", "root", 1, "fleet", retry_of="a", retry_kind="rework"),
             _node("c", "root", 1, "fleet", retry_of="b", retry_kind="rework"),
             _node("d", "root", 1, "fleet", retry_of="c", retry_kind="escalate"),
             _node("e", "root", 1, "fleet", retry_kind="rework")]
    assert rb.rollup(nodes, W).retries == {"rework": 2, "escalate": 1}


def test_handoffs_count():
    nodes = [_node(), _node("a", "root", 1, "fleet", handoff_in_chars=1200),
             _node("b", "a", 2, "agent", handoff_in_chars=300), _node("c", "root", 1, "agent")]
    assert rb.rollup(nodes, W).handoffs == 2


def test_crashes_count():
    nodes = [_node(status="done"), _node("a", "root", 1, "fleet", status="crashed"),
             _node("b", "root", 1, "fleet", status="stalled")]
    assert rb.rollup(nodes, W).crashes == 1


def test_cost_per_success_example():
    assert rb.cost_per_success([10, 20], ["failure", "success"]) == 30.0


def test_cost_per_success_skips_invalid():
    assert rb.cost_per_success([10, None, 20], ["success", "invalid", "success"]) == 15.0


def test_no_success():
    assert rb.cost_per_success([10, 20], ["failure", "partial"]) is None
    assert rb.cost_per_success([], []) is None


def test_format_total():
    assert rb.format_total(150, 2) == ">= 150 (unknown_nodes 2)"
    assert rb.format_total(150, 0) == "150"


def test_empty_nodes():
    t = rb.rollup([], W)
    assert (t.agents, t.depth, t.unknown_nodes, t.accounting_gap) == (0, 0, 0, None)
