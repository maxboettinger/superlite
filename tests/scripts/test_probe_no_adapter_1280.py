"""#1280: probe_run with no adapter and no --adapter prints a no-adapter line and exits 0; a missing --adapter stays exit 2."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE_RUN = ROOT / "skills" / "subagent-driven-development" / "probes" / "probe_run.py"
_spec = importlib.util.spec_from_file_location("probe_run_no_adapter_1280", PROBE_RUN)
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)

LINE = "probe_run: no adapter, nothing probed"


def run_folder(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    return sd


def test_no_adapter_with_plan_exits_0(tmp_path, capsys):
    sd = run_folder(tmp_path)
    assert pr.main(["--plan", str(sd)]) == 0
    out, err = capsys.readouterr()
    assert LINE in out
    assert "adapter not found" not in err
    assert not (sd / "probes" / "probe-results.json").exists()


def test_no_adapter_without_plan_exits_0(tmp_path, capsys):
    assert pr.main(["--root", str(tmp_path)]) == 0
    out, err = capsys.readouterr()
    assert LINE in out
    assert "adapter not found" not in err


def test_no_adapter_with_commit_exits_0_without_checkout(tmp_path, capsys):
    sd = run_folder(tmp_path)  # not a git repo: a checkout would fail with exit 2
    assert pr.main(["--plan", str(sd), "--commit", "HEAD"]) == 0
    assert LINE in capsys.readouterr().out


def test_missing_explicit_adapter_exits_2(tmp_path, capsys):
    sd = run_folder(tmp_path)
    missing = tmp_path / "nope.py"
    assert pr.main(["--plan", str(sd), "--adapter", str(missing)]) == 2
    out, err = capsys.readouterr()
    assert f"probe_run: adapter not found: {missing}" in err
    assert LINE not in out


def test_no_adapter_constant():
    assert pr.NO_ADAPTER == LINE


def test_reviewer_skips_probes_on_none():
    text = (ROOT / "agents" / "package-reviewer.md").read_text(encoding="utf-8")
    probes = next(ln for ln in text.splitlines() if ln.startswith("- Probes:"))
    assert "`Probe adapter: none`" in probes
    assert "skip probes" in probes


def test_tools_doc_names_both():
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    assert "probe_run: no adapter, nothing probed" in text
    assert 'A `maxapp test` command, whatever options follow, gets no such WARNING (#1281).' in text
