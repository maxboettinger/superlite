"""Runtime bugs ty exposed in the probe runner (#1356)."""
import importlib.util
from pathlib import Path

PROBE_RUN = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "probes" / "probe_run.py"


def load():
    spec = importlib.util.spec_from_file_location("probe_run_ty_t4", PROBE_RUN)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_unnumbered_regression_file_does_not_break_numbering(tmp_path):
    pr = load()
    outdir = tmp_path / "tests" / "regression"
    outdir.mkdir(parents=True)
    (outdir / "test_probe_deep_by_hand.py").write_text("ROOT = 1\ndef test_x():\n    pass\n", encoding="utf-8")
    adapter = tmp_path / "adapter.py"
    adapter.write_text("ROOT = 1\n", encoding="utf-8")
    cfg = pr.Cfg(tmp_path, adapter, None, 5.0)
    group = {"category": "deep", "kind": "crash", "key": "k", "probe": "p1", "size": 1}
    rep = {"status": "crash", "input": "'x'",
           "probe_meta": {"entry": "call", "module": str(tmp_path / "missing.py"), "name": "p1"}}
    assert pr.write_regression(cfg, group, rep, 1) == "tests/regression/test_probe_deep_1.py"
