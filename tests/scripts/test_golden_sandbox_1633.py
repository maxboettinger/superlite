# tests/scripts/test_golden_sandbox_1633.py: the eval sandbox probe on a golden machine (#1633)
import os, re, shlex, stat, subprocess, sys
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
from tools.golden import golden  # noqa: E402
from tools.golden import golden_remote as gr  # noqa: E402
from test_release import fx, go, repo, _no_publish  # noqa: E402,F401  (fixtures)

TREE = "/h/.maxapp/trees/p"
WHY_SOCAT = "eval sandbox: socat not installed (claude plugin eval on Linux needs bwrap and socat)"


def test_sandbox_why_forms():
    assert gr.sandbox_why("os Linux\nmissing socat") == WHY_SOCAT
    assert gr.sandbox_why("os Linux\nmissing bwrap\nmissing socat\n").startswith("eval sandbox: bwrap, socat not installed")
    assert gr.sandbox_why("os Darwin\nmissing socat") == ""
    assert gr.sandbox_why("missing socat") == "eval sandbox check failed: the probe printed no OS name"
    assert gr.sandbox_why("os \nmissing socat") == "eval sandbox check failed: the probe printed no OS name"
    assert gr.sandbox_why("os Linux") == ""


def _fake(bin_dir, name, body):
    p = bin_dir / name
    p.write_text(f"#!/bin/sh\n{body}\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


def _wrapper(cwd):  # the wrapper fleet_remote_worker.run_script builds around the script
    return f"( cd {shlex.quote(str(cwd))} && {gr.SANDBOX_PROBE} )"


def _probe(tmp_path, uname_body, cwd=None):
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    _fake(b, "uname", uname_body)
    _fake(b, "bwrap", "exit 0")
    env = {k: v for k, v in os.environ.items() if k != "PATH"}
    env["PATH"] = str(b)
    return subprocess.run(["/bin/sh", "-c", _wrapper(cwd or tmp_path)], capture_output=True, text=True, env=env)


def test_probe_shell_cases(tmp_path):
    assert _probe(tmp_path, "echo Linux").stdout == "os Linux\nmissing socat\n"
    assert _probe(tmp_path, "echo Darwin").stdout == "os Darwin\nmissing socat\n"
    assert "os " not in _probe(tmp_path, "echo Linux", cwd=tmp_path / "nope").stdout
    assert "os " not in _probe(tmp_path, "exit 1").stdout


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
    f = Fakes(monkeypatch, [(0, "os Linux\nmissing socat")])
    assert gr.sandbox("mxn") == WHY_SOCAT
    label, cwd, script, out, title = f.run_args
    assert (label, cwd, script, title) == ("mxn", TREE, gr.SANDBOX_PROBE, "sl:golden probe")
    assert f.closed == [("mxn", "ws1")]


def test_probe_name_is_long_random(monkeypatch):
    f = Fakes(monkeypatch, [(0, "os Linux")])
    gr.sandbox("mxn")
    assert re.fullmatch(re.escape(f"{TREE}/.superlite/golden/") + r"probe-[0-9a-f]{32}\.out", f.run_args[3])


def test_sandbox_ok_and_other_os(monkeypatch):
    Fakes(monkeypatch, [(0, "os Linux")])
    assert gr.sandbox("mxn") == ""
    Fakes(monkeypatch, [(0, "os Darwin\nmissing socat")])
    assert gr.sandbox("mxn") == ""


def test_sandbox_polls_until_result(monkeypatch):
    f = Fakes(monkeypatch, [None, None, (0, "os Linux")])
    assert gr.sandbox("mxn") == ""
    assert f.reads == 3


def test_sandbox_reuses_poll(monkeypatch):
    f = Fakes(monkeypatch, [(0, "os Linux")])
    seen = []

    def poll(label, out, timeout_s, abort, poll_s=None, slack_s=None):
        seen.append((timeout_s, poll_s, slack_s))
        raise gr._NotRun("no result within 120 s")
    monkeypatch.setattr(gr, "_poll", poll)
    assert gr.sandbox("mxn") == "eval sandbox check failed: no result within 120 s"
    assert seen == [(gr.PROBE_S, gr.PROBE_POLL_S, 0)]
    assert f.closed == [("mxn", "ws1")]


def test_sandbox_timeout_closes(monkeypatch):
    f = Fakes(monkeypatch, [None])
    monkeypatch.setattr(gr, "PROBE_S", 0)
    assert gr.sandbox("mxn") == "eval sandbox check failed: no result within 0 s"
    assert f.closed == [("mxn", "ws1")]


def test_sandbox_nonzero_exit(monkeypatch):
    f = Fakes(monkeypatch, [(2, "sh: boom")])
    r = gr.sandbox("mxn")
    assert r.startswith("eval sandbox check failed: ") and "exit 2" in r
    assert f.closed == [("mxn", "ws1")]


def test_sandbox_remote_errors(monkeypatch):
    f = Fakes(monkeypatch, [(0, "os Linux")])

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


@pytest.fixture
def remote(monkeypatch):
    monkeypatch.setattr(gr.fr, "tree_argv", lambda: ["x"])
    monkeypatch.setattr(gr.fr, "target", lambda m: m)
    monkeypatch.setattr(gr.fr, "check", lambda m: "")
    f = Fakes(monkeypatch, [(0, "os Linux\nmissing socat")])
    return f


def test_golden_cli_refuses_missing_socat(remote, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(golden.golden_case, "cases", lambda root: [{"id": "small"}])
    ran = []
    monkeypatch.setattr(golden, "run", lambda *a, **k: ran.append(1) or [])
    assert golden.main(["run", "--ids", "small", "--machine", "mxn", "--root", str(tmp_path)]) == 2
    assert capsys.readouterr().err.strip() == f"golden: machine mxn: {WHY_SOCAT}"
    assert ran == []


def test_release_cli_refuses_missing_socat(remote, fx, capsys):
    assert go(fx, "minor", "--machine", "mxn") == 2
    assert f"refused: machine mxn: {WHY_SOCAT.split(' not')[0]} not installed" in capsys.readouterr().err
    assert fx["golden"] == [] and _no_publish(fx)
