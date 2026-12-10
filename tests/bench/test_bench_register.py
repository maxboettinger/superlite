"""Metric register and weights: shape, coverage of record fields, G4 values."""

import dataclasses
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))

import bench_record  # noqa: E402

CAP = ROOT / "bench" / "capabilities"
METRICS = json.loads((CAP / "metrics.json").read_text(encoding="utf-8"))
WEIGHTS = json.loads((CAP / "weights.json").read_text(encoding="utf-8"))

ROLES = {
    "score": "guard",
    "success_rate": "alarm A1, guard",
    "invalid_trials": "diagnostic",
    "fresh_input": "diagnostic",
    "cache_write_5m": "diagnostic",
    "cache_write_1h": "diagnostic",
    "cache_read": "diagnostic",
    "output": "diagnostic",
    "reasoning": "diagnostic",
    "sent_once": "diagnostic",
    "reprocessed": "diagnostic",
    "cache_misses": "diagnostic",
    "weighted_tokens": "alarm A2",
    "handoff_in_chars": "diagnostic",
    "intake_tokens": "diagnostic",
    "reply_chars": "diagnostic",
    "api_calls": "diagnostic",
    "turns": "diagnostic",
    "tool_calls": "diagnostic",
    "tool_errors": "diagnostic",
    "redundant_calls": "diagnostic",
    "stalls": "diagnostic",
    "crashes": "diagnostic",
    "agents": "diagnostic",
    "depth": "diagnostic",
    "retries": "diagnostic",
    "handoffs": "diagnostic",
    "work_s": "alarm A2",
    "collect_wait_s": "diagnostic",
    "cpu_s": "diagnostic",
    "peak_mem_bytes": "diagnostic",
    "cost_per_success": "diagnostic",
    "accounting_gap": "diagnostic, invalidates tokens",
    "unknown_nodes": "diagnostic, makes comparisons inconclusive",
    "context_bytes": "alarm A3",
    "collect_s": "diagnostic",
}

PRODUCERS = {
    "T1": ["score"],
    "T2": ["fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output", "reasoning"],
    "T6": ["cpu_s", "peak_mem_bytes"],
    "T8": ["context_bytes"],
    "T25": ["success_rate", "invalid_trials"],
    "T3": [
        "sent_once", "reprocessed", "weighted_tokens", "agents", "depth", "retries",
        "handoffs", "work_s", "collect_wait_s", "crashes", "cost_per_success",
        "accounting_gap", "unknown_nodes",
    ],
    "T4": ["turns", "tool_calls", "tool_errors", "redundant_calls", "stalls"],
    "T5": ["handoff_in_chars", "reply_chars"],
    "T32": ["api_calls", "cache_misses", "intake_tokens", "collect_s"],
}  # fmt: skip

# NodeRecord fields whose metric carries another name
ALIAS = {"sent": "work_s", "stopped": "work_s", "collected": "collect_wait_s"}


def _numeric_fields(cls) -> list[str]:
    out = []
    for f in dataclasses.fields(cls):
        t = str(f.type)
        if "int" in t or "float" in t:
            out.append(f.name)
        elif f.name in ("redundant_calls", "stalls"):
            out.append(f.name)
    return out


def test_every_numeric_field_registered():
    names = _numeric_fields(bench_record.NodeRecord) + _numeric_fields(bench_record.Usage)
    assert "api_calls" in names and "fresh_input" in names
    for name in names:
        entry = METRICS[ALIAS.get(name, name)]
        assert entry["detects"].strip(), name


def test_register_rows():
    assert len(METRICS) == 36
    assert set(METRICS) == set(ROLES)
    for name, role in ROLES.items():
        assert METRICS[name]["role"] == role, name


def test_producer_named():
    expected = {m: t for t, ms in PRODUCERS.items() for m in ms}
    assert set(expected) == set(METRICS)
    for name, entry in METRICS.items():
        assert entry["producer"] == expected[name], name
        assert entry["unit"] and entry["source"] and entry["origin"] in ("issue", "suggested")


def test_weights_shape():
    assert WEIGHTS == {"models": {}} or set(WEIGHTS) == {"models"}
    for model, buckets in WEIGHTS["models"].items():
        assert set(buckets) == {"fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output"}
        assert all(isinstance(v, (int, float)) for v in buckets.values()), model


def test_g4_values():
    def strings(o):
        if isinstance(o, str):
            yield o
        elif isinstance(o, dict):
            for v in o.values():
                yield from strings(v)
        elif isinstance(o, list):
            for v in o:
                yield from strings(v)

    for s in list(strings(METRICS)) + list(strings(WEIGHTS)):
        assert "/" not in s and "@" not in s, s


FULL_IDS = {
    "haiku": "claude-haiku-5-5",
    "sonnet": "claude-sonnet-5-5",
    "opus": "claude-opus-5-5",
    "fable": "claude-fable-5-2",
    "mythos": "claude-mythos-5-2",
}
BUCKETS = {
    "fresh_input": "input",
    "cache_write_5m": "cache_write_5m",
    "cache_write_1h": "cache_write_1h",
    "cache_read": "cache_read",
    "output": "output",
}


def test_weights_match_model_table():  # O(models)
    table = json.loads((ROOT / "skills" / "subagent-driven-development" / "config" / "models.json").read_text(encoding="utf-8"))["models"]
    ref = table["sonnet"]["input"]
    assert set(WEIGHTS["models"]) == set(table) | {FULL_IDS[a] for a in table}
    for alias, prices in table.items():
        for bucket, price_key in BUCKETS.items():
            want = prices[price_key] / ref
            assert abs(WEIGHTS["models"][alias][bucket] - want) < 1e-9, (alias, bucket)
        assert WEIGHTS["models"][FULL_IDS[alias]] == WEIGHTS["models"][alias], alias


def test_weights_reference_is_one():  # O(1)
    assert WEIGHTS["models"]["sonnet"]["fresh_input"] == 1.0
