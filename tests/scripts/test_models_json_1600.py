"""config/models.json: the measured output speeds (#1600)."""
from __future__ import annotations

import sys

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import predict  # noqa: E402


def test_output_tps_measured():
    models = predict.load_models()
    assert {k: m["output_tps"] for k, m in models["models"].items()} == {
        "opus": 117, "sonnet": 148, "fable": 117, "mythos": 117, "haiku": 194}
    assert models["output_tps_measured"] == "2026-12-08"

