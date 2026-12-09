# tests/scripts/test_golden_sandbox_1633.py: the eval sandbox probe on a golden machine (#1633)
import os, stat, subprocess, sys
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import golden_remote as gr  # noqa: E402

TREE = "/h/.maxapp/trees/p"
WHY_SOCAT = "eval sandbox: socat not installed (claude plugin eval on Linux needs bwrap and socat)"


def test_sandbox_why_forms():
    assert gr.sandbox_why("missing socat") == WHY_SOCAT
    assert gr.sandbox_why("missing bwrap\nmissing socat\n").startswith("eval sandbox: bwrap, socat not installed")
    assert gr.sandbox_why("") == ""
    assert gr.sandbox_why("noise\nother line") == ""


def _fake(bin_dir, name, body):
    p = bin_dir / name
    p.write_text(f"#!/bin/sh\n{body}\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


def _probe(tmp_path, uname):
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    _fake(b, "uname", f"echo {uname}")
    _fake(b, "bwrap", "exit 0")
    env = {k: v for k, v in os.environ.items() if k != "PATH"}
    env["PATH"] = str(b)
    return subprocess.run(["/bin/sh", "-c", gr.SANDBOX_PROBE], capture_output=True, text=True, env=env)


def test_sandbox_probe_runs_in_sh(tmp_path):
    r = _probe(tmp_path, "Linux")
    assert r.returncode == 0 and r.stdout == "missing socat\n"
    assert _probe(tmp_path, "Darwin").stdout == ""


class Fakes:
    def __init__(self, mp, results):
        self.results = list(results)
        self.reads = 0
        self.run_args: tuple = ()
        self.closed = []
        mp.setattr(gr, "_plugin_tree", lambda label: TREE)
        mp.setattr(gr.rw, "run_script", self.run_script)
        mp.setattr(gr.rw, "script_result", self.script_result)
        mp.setattr(gr.rw, "close_script", lambda label, ws: self.closed.append((label, ws)))
        mp.setattr(gr, "PROBE_POLL_S", 0)

    def run_script(self, *a):
        self.run_args = a
        return "ws1"

    def script_result(self, label, out):
        self.reads += 1
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


def test_sandbox_missing_socat(monkeypatch):
    f = Fakes(monkeypatch, [(0, "missing socat")])
    assert gr.sandbox("mxn") == WHY_SOCAT
    label, cwd, script, out, title = f.run_args
    assert (label, cwd, script, title) == ("mxn", TREE, gr.SANDBOX_PROBE, "sl:golden probe")
    assert out.startswith(f"{TREE}/.superlite/golden/") and out.endswith(".out")
    assert f.closed == [("mxn", "ws1")]


def test_sandbox_ok(monkeypatch):
    Fakes(monkeypatch, [(0, "")])
    assert gr.sandbox("mxn") == ""


def test_sandbox_polls_until_result(monkeypatch):
    f = Fakes(monkeypatch, [None, None, (0, "")])
    assert gr.sandbox("mxn") == ""
    assert f.reads == 3


def test_sandbox_timeout_closes(monkeypatch):
    f = Fakes(monkeypatch, [None])
    monkeypatch.setattr(gr, "PROBE_S", 0)
    assert gr.sandbox("mxn").startswith("eval sandbox check failed: ")
    assert f.closed == [("mxn", "ws1")]


def test_sandbox_nonzero_exit(monkeypatch):
    f = Fakes(monkeypatch, [(2, "sh: boom")])
    r = gr.sandbox("mxn")
    assert r.startswith("eval sandbox check failed: ") and "exit 2" in r
    assert f.closed == [("mxn", "ws1")]


def test_sandbox_remote_errors(monkeypatch):
    f = Fakes(monkeypatch, [(0, "")])

    def boom(label):
        raise gr.fr.RemoteError("push failed")
    monkeypatch.setattr(gr, "_plugin_tree", boom)
    assert gr.sandbox("mxn") == "eval sandbox check failed: push failed"

    def herdr(*a):
        raise gr.hc.HerdrError("x", "down")
    monkeypatch.setattr(gr, "_plugin_tree", lambda label: TREE)
    monkeypatch.setattr(gr.rw, "run_script", herdr)
    assert gr.sandbox("mxn").startswith("eval sandbox check failed: ")
    assert f.closed == []


def test_ready_runs_sandbox_last(monkeypatch):
    monkeypatch.setattr(gr.fr, "tree_argv", lambda: ["x"])
    monkeypatch.setattr(gr.fr, "target", lambda m: m)
    monkeypatch.setattr(gr.fr, "check", lambda m: "")
    monkeypatch.setattr(gr, "sandbox", lambda m: WHY_SOCAT)
    assert gr.ready("mxn") == WHY_SOCAT
    called = []
    monkeypatch.setattr(gr.fr, "check", lambda m: "unreachable")
    monkeypatch.setattr(gr, "sandbox", lambda m: called.append(m) or "")
    assert gr.ready("mxn") == "unreachable" and called == []
