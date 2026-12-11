# tests/scripts/test_fleet_placement_testcmd_1265.py
import json, re, sys
from pathlib import Path
import pytest
from test_fleet_placement import env, workers  # noqa: F401 | env is a fixture
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_placement as fp  # noqa: E402
import fleet_remote  # noqa: E402
from superlite.fleet import remote_shell as _fleet_remote_shell  # noqa: E402
import herdr_client as hc  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
PLUGIN = "/h/.maxapp/trees/superlite/plugin/abc"


def _cmd(folder, data):
    (folder / "test-cmd.json").write_text(json.dumps(data))


def _fake(monkeypatch, answer=()):
    """Stub the remote probe; answer is a missing-word list or a callable(label) returning one."""
    calls = []

    def fake(label, words):
        calls.append((label, list(words)))
        return (answer(label) if callable(answer) else list(answer)), "Darwin"
    monkeypatch.setattr(fp, "_probe_remote", fake, raising=False)
    return calls


def _raise(msg):
    def answer(label):
        raise RuntimeError(msg)
    return answer


def _two_boxes(env, monkeypatch):
    rows = [{"name": "host1", "state": "ready", "room": 12}, {"name": "box", "state": "ready", "room": 12},
            {"name": "box2", "state": "ready", "room": 10}]
    monkeypatch.setenv("FAKE_ROOM_JSON", json.dumps({"machines": rows}))
    monkeypatch.setattr(hc, "machines", lambda: [{"label": "box", "enabled": True}, {"label": "box2", "enabled": True}])
    workers(env, None, None, None, None, None)  # local 7: both boxes (10 and 8) beat it


def test_probe_cached_for_ttl(env, monkeypatch):
    calls = _fake(monkeypatch)
    assert fp.probe(env.sd, "box", ["uv"], now=1.0) == ""
    assert fp.probe(env.sd, "box", ["uv"], now=100.0) == ""
    assert len(calls) == 1
    assert json.loads((env.sd / "probe.json").read_text()) == {"box": {"words": ["uv"], "missing": [], "error": "", "at": 1.0, "os": "Darwin"}}
    fp.probe(env.sd, "box", ["uv"], now=1.0 + fp.PROBE_TTL + 1)
    assert len(calls) == 2


def test_probe_cache_other_words_probed_again(env, monkeypatch):
    calls = _fake(monkeypatch)
    fp.probe(env.sd, "box", ["uv"], now=1.0)
    fp.probe(env.sd, "box", ["uv", "make"], now=100.0)
    assert calls == [("box", ["uv"]), ("box", ["uv", "make"])]


def test_probe_cache_keeps_other_machines(env, monkeypatch):
    calls = _fake(monkeypatch, lambda label: ["uv"] if label == "box" else [])
    why = "its test command cannot start there (command not found: uv)"
    assert fp.probe(env.sd, "box", ["uv"], now=1.0) == why
    assert fp.probe(env.sd, "box2", ["uv"], now=2.0) == ""
    assert fp.probe(env.sd, "box", ["uv"], now=3.0) == why
    assert len(calls) == 2


def test_probe_error_fails_closed(env, monkeypatch, capsys):
    calls = _fake(monkeypatch, _raise("herdr down"))
    _cmd(env.sd, {"test": "maxapp x"})
    workers(env, None, None, None)
    why = "the test command check failed there (herdr down)"
    assert fp.probe(env.sd, "box", ["maxapp"], now=1.0) == why
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert f"placement: implementer worker skips box: {why} (#1265)" in capsys.readouterr().err
    assert json.loads((env.sd / "probe.json").read_text())["box"]["error"] == "herdr down"
    assert len(calls) == 1
    fp.probe(env.sd, "box", ["maxapp"], now=1.0 + fp.PROBE_ERROR_TTL + 1)
    assert len(calls) == 2


def test_probe_error_tries_next_candidate(env, monkeypatch):
    def answer(label):
        if label == "box":
            raise OSError()
        return []
    calls = _fake(monkeypatch, answer)
    _cmd(env.sd, {"test": "maxapp x"})
    _two_boxes(env, monkeypatch)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) == "box2"
    assert [c[0] for c in calls] == ["box", "box2"]
    assert json.loads((env.sd / "probe.json").read_text())["box"]["error"] == "OSError"


@pytest.mark.parametrize("cfg", [None, {"language": "python", "test": None}])
def test_no_test_command_no_probe(env, monkeypatch, cfg):
    calls = _fake(monkeypatch, ["x"])
    if cfg is not None:
        _cmd(env.sd, cfg)
    workers(env, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert calls == []


@pytest.mark.parametrize("role", ["research", "final-reviewer"])
def test_lock_false_other_roles_still_placed(env, monkeypatch, role):
    calls = _fake(monkeypatch, ["maxapp"])
    _cmd(env.sd, {"test": "maxapp remote x", "lock": False})
    workers(env, None, None, None)
    assert fp.choose(env.sd, role, env.proj, now=1.0) == "box"
    assert calls == []


@pytest.mark.parametrize("role", ["implementer", "fixer", "package-reviewer"])
def test_lock_false_keeps_write_roles_local(env, monkeypatch, capsys, role):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "lock": False})
    workers(env, None, None, None)
    assert fp.choose(env.sd, role, env.proj, now=1.0) is None
    assert fp.LOCK_LINE.format(role=role) in capsys.readouterr().err
    assert calls == []


@pytest.mark.parametrize("lock", [True, None])
def test_lock_true_or_missing_probes(env, monkeypatch, lock):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp x", **({} if lock is None else {"lock": lock})})
    workers(env, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert calls == [("box", ["maxapp"])]


def test_missing_command_skips_machine(env, monkeypatch, capsys):
    _fake(monkeypatch, ["maxapp"])
    _cmd(env.sd, {"test": "maxapp remote 'pytest'"})
    workers(env, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert ("placement: implementer worker skips box: its test command cannot start there "
            "(command not found: maxapp) (#1265)") in capsys.readouterr().err


def test_next_candidate_when_first_lacks_command(env, monkeypatch):
    calls = _fake(monkeypatch, lambda label: ["maxapp"] if label == "box" else [])
    _cmd(env.sd, {"test": "maxapp x"})
    _two_boxes(env, monkeypatch)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) == "box2"
    assert [c[0] for c in calls] == ["box", "box2"]


@pytest.mark.parametrize("data, words", [
    ({"test": "maxapp remote --timeout 40 'uv run pytest'"}, ["maxapp"]),
    ({"test": "FOO=1 BAR=2 uv run pytest", "test_file": "uv run pytest {files}"}, ["uv"]),
    ({"test": "make test", "test_file": "pytest {files}", "setup": "npm ci"}, ["make", "npm", "pytest"]),
    ({"test": "./scripts/test.sh"}, []),
    ({"test": "scripts/test.sh"}, []),
    ({"test": "~/bin/runner x"}, ["~/bin/runner"]),
    ({"test": "/opt/tools/runner x"}, ["/opt/tools/runner"]),
    ({"test": "(cd sub && make)"}, []),
    ({"test": "unterminated 'quote"}, ["unterminated"]),
    ({"test": ["pytest"]}, []),
    ({"test": ""}, []),
])
def test_probe_words(env, data, words):
    _cmd(env.sd, data)
    assert fp.probe_words(env.sd, env.proj) == words


def test_probe_words_skip_mapped_paths(env):
    root = Path(fp.__file__).resolve().parents[3]
    _cmd(env.sd, {"test": f"{env.proj}/scripts/t.sh", "test_file": f"{root}/x/y.py"})
    assert fp.probe_words(env.sd, env.proj) == []


def test_test_cmd_prefers_run_folder(env, tmp_path):
    run = tmp_path / "run"; run.mkdir()
    _cmd(run, {"test": "a"})
    _cmd(env.sd, {"test": "b"})
    assert fp.test_cmd(run, env.proj)["test"] == "a"
    (run / "test-cmd.json").unlink()
    assert fp.test_cmd(run, env.proj)["test"] == "b"
    (env.sd / "test-cmd.json").unlink()
    assert fp.test_cmd(run, env.proj) == {}
    _cmd(run, [1])
    assert fp.test_cmd(run, env.proj) == {}


def _remote_fakes(monkeypatch, result):
    seen = {"run": [], "closed": []}

    def run_script(label, cwd, script, out, title):
        seen["run"].append((label, cwd, script, out, title))
        return "ws1"
    monkeypatch.setattr(fleet_remote, "plugin", lambda label, root: PLUGIN)
    monkeypatch.setattr(_fleet_remote_shell, "run_script", run_script)
    monkeypatch.setattr(_fleet_remote_shell, "script_result", lambda label, out: result)
    monkeypatch.setattr(_fleet_remote_shell, "close_script", lambda label, ws: seen["closed"].append((label, ws)))
    return seen


def test_probe_remote_script_and_parse(monkeypatch):
    seen = _remote_fakes(monkeypatch, (0, "maxapp\n"))
    seen_os = fp._probe_remote("box", ["maxapp", "~/bin/runner"])
    assert seen_os == (["maxapp"], "")
    (label, cwd, script, out, title), = seen["run"]
    assert script == ('echo "os $(uname -s)"; command -v maxapp >/dev/null 2>&1 || echo maxapp; '
                      'command -v "$HOME"/bin/runner >/dev/null 2>&1 || echo \'~/bin/runner\'')
    assert (label, cwd, title) == ("box", PLUGIN, "sl:probe")
    assert re.fullmatch(re.escape(PLUGIN) + r"/\.superlite/probe/[0-9a-f]{12}\.out", out)
    assert seen["closed"] == [("box", "ws1")]


def test_probe_remote_parses_os_row(monkeypatch):
    _remote_fakes(monkeypatch, (0, "os Darwin\nmaxapp\n"))
    assert fp._probe_remote("box", ["maxapp", "uv"]) == (["maxapp"], "Darwin")


def test_probe_remote_timeout_and_exit(monkeypatch):
    seen = _remote_fakes(monkeypatch, None)
    monkeypatch.setattr(fp, "PROBE_S", 0)
    with pytest.raises(TimeoutError):
        fp._probe_remote("box", ["maxapp"])
    assert seen["closed"] == [("box", "ws1")]
    seen = _remote_fakes(monkeypatch, (3, ""))
    with pytest.raises(RuntimeError, match="exit 3"):
        fp._probe_remote("box", ["maxapp"])
    assert seen["closed"] == [("box", "ws1")]


def test_fleet_md_bullet():
    lines = (REPO / "docs" / "fleet.md").read_text(encoding="utf-8").splitlines()
    assert len([x for x in lines if all(s in x for s in ("(#1265)", '"lock": false', "probe.json", "(#1362)"))]) == 1


@pytest.mark.parametrize("role", ["implementer", "fixer", "package-reviewer"])
def test_lock_false_probes_test_file_only(env, monkeypatch, capsys, role):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "test_file": "uv run pytest {files}", "lock": False})
    workers(env, None, None, None, None, None)
    assert fp.choose(env.sd, role, env.proj, now=1.0) == "box"
    assert calls == [("box", ["uv"])]
    assert fp.LOCK_LINE.format(role=role) not in capsys.readouterr().err


def test_lock_false_setup_probed(env, monkeypatch):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "test_file": "uv run pytest {files}", "setup": "npm ci", "lock": False})
    workers(env, None, None, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert calls == [("box", ["npm", "uv"])]


def test_lock_false_wrapper_test_file_stays_local(env, monkeypatch, capsys):
    _fake(monkeypatch, ["maxapp"])
    _cmd(env.sd, {"test": "maxapp remote x", "test_file": "maxapp remote y {files}", "lock": False})
    workers(env, None, None, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) is None
    err = capsys.readouterr().err
    skip = "placement: implementer worker skips box: its test command cannot start there (command not found: maxapp) (#1265)"
    assert skip in err
    assert fp.LOCK_LINE.format(role="implementer") in err[err.index(skip):]


@pytest.mark.parametrize("tf", [None, "", "  ", ["uv"]], ids=["missing", "empty", "blank", "list"])
def test_lock_false_blank_test_file_stays_local(env, monkeypatch, capsys, tf):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "lock": False, **({} if tf is None else {"test_file": tf})})
    workers(env, None, None, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert fp.LOCK_LINE.format(role="implementer") in capsys.readouterr().err
    assert calls == []


def test_lock_false_no_candidate_no_line(env, monkeypatch, capsys):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "test_file": "uv run pytest {files}", "lock": False})
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) is None
    assert calls == []
    assert fp.LOCK_LINE.format(role="implementer") not in capsys.readouterr().err


def test_lock_false_relative_test_file_no_probe(env, monkeypatch):
    calls = _fake(monkeypatch)
    _cmd(env.sd, {"test": "maxapp remote x", "test_file": "./scripts/t.sh {files}", "lock": False})
    workers(env, None, None, None, None, None)
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0) == "box"
    assert calls == []


def test_probe_words_keys(env):
    _cmd(env.sd, {"test": "maxapp x", "test_file": "uv run {files}"})
    assert fp.probe_words(env.sd, env.proj, keys=fp.LOCK_KEYS) == ["uv"]
    assert fp.probe_words(env.sd, env.proj) == ["maxapp", "uv"]
