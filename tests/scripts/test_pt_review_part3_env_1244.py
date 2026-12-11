"""#1244: pt_review part 3 runs a consumer's cmd= with test-cmd.json env and after its setup."""
from __future__ import annotations

import importlib.util
import json
import os
import shlex
import shutil
import signal
import sys
import textwrap
from pathlib import Path

import pytest
from _fixtures import FIXTURES  # noqa: E402

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent / "skills" / "subagent-driven-development" / "scripts"
FIXTURE = FIXTURES / "review_basic"

_spec = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review"] = pt_review
_spec.loader.exec_module(pt_review)

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import run_tests  # noqa: E402

SUB_TEST = textwrap.dedent('''\
    import os

    import subpkg


    def test_sub_package_with_real_producer():
        assert subpkg.VALUE == 42
        assert os.environ.get("SUPERLITE_REAL") == "1"
''')

ENV_TEST = textwrap.dedent('''\
    import os


    def test_sees_config_env():
        assert os.environ.get("B379_FLAG") == "on"
        assert os.environ.get("SUPERLITE_REAL") == "1"
''')


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new), encoding="utf-8")


def sub_consumer(proj: Path, cmd: str | None, test: str = SUB_TEST) -> None:
    (proj / "sub" / "subpkg").mkdir(parents=True)
    (proj / "sub" / "subpkg" / "__init__.py").write_text("VALUE = 42\n", encoding="utf-8")
    (proj / "sub" / "tests").mkdir()
    (proj / "sub" / "tests" / "test_sub.py").write_text(test, encoding="utf-8")
    tests = f"\n**Tests:** fast cmd={cmd}" if cmd else ""
    edit(proj / "plan.md", "**Owns:** src/minisheet/static/index.html, tests/test_ui.py",
         "**Owns:** src/minisheet/static/index.html, sub/tests/test_sub.py" + tests)


def sub_cmd() -> str:
    return f"cd sub && {shlex.quote(sys.executable)} -m pytest -q -p no:cacheprovider tests"


@pytest.fixture()
def proj(tmp_path: Path) -> Path:
    dest = tmp_path / "proj"
    shutil.copytree(FIXTURE, dest)
    return dest


def contract(proj: Path, *extra: str) -> int:
    return pt_review.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj), *extra])


def config(proj: Path, **cfg) -> None:
    (proj / ".superlite").mkdir(exist_ok=True)
    (proj / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "sh", "test": "true", **cfg}), encoding="utf-8")


def test_cmd_gets_config_env(proj: Path, capsys):
    config(proj, env={"B379_FLAG": "on"})
    sub_consumer(proj, sub_cmd(), ENV_TEST)
    assert contract(proj, "--seam", "T2,T3") == 0
    assert "MISMATCH part3" not in capsys.readouterr().out


def test_superlite_real_wins_over_config_env(proj: Path, capsys):
    config(proj, env={"B379_FLAG": "on", "SUPERLITE_REAL": "0"})
    sub_consumer(proj, sub_cmd(), ENV_TEST)
    assert contract(proj, "--seam", "T2,T3") == 0
    assert "MISMATCH part3" not in capsys.readouterr().out


def test_config_env_junit_placeholder_is_a_temp_path(proj: Path, capsys):
    config(proj, env={"B379_FLAG": "on", "B379_REPORT": "{junit}"})
    test = ENV_TEST + textwrap.dedent(f'''\


        def test_report_is_temp():
            report = os.environ["B379_REPORT"]
            assert report.endswith("junit.xml")
            assert not report.startswith({str(proj)!r})
    ''')
    sub_consumer(proj, sub_cmd(), test)
    assert contract(proj, "--seam", "T2,T3") == 0
    assert "MISMATCH part3" not in capsys.readouterr().out


def test_fleet_env_is_not_passed(proj: Path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_FLEET_B379", "1")
    test = SUB_TEST + textwrap.dedent('''\


        def test_no_fleet():
            assert "SUPERLITE_FLEET_B379" not in os.environ
    ''')
    config(proj)
    sub_consumer(proj, sub_cmd(), test)
    assert contract(proj, "--seam", "T2,T3") == 0
    assert "MISMATCH part3" not in capsys.readouterr().out


def test_setup_runs_once_before_cmd(proj: Path, capsys):
    config(proj, setup="echo ran >> setup.log")
    sub_consumer(proj, "test -f setup.log && " + sub_cmd())
    assert contract(proj, "--seam", "T2,T3") == 0
    assert contract(proj, "--seam", "T2,T3") == 0
    assert "MISMATCH part3" not in capsys.readouterr().out
    assert (proj / "setup.log").read_text() == "ran\n"
    assert (proj / ".superlite-setup.done").is_file()


def test_setup_failure_is_a_skip_note(proj: Path, capsys):
    config(proj, setup="echo broke; exit 3")
    sub_consumer(proj, sub_cmd())
    log = proj / "seam.jsonl"
    assert contract(proj, "--seam", "T2,T3", "--log", str(log)) == 0
    out = capsys.readouterr().out
    assert "note: part3 skipped: T3 test-cmd.json setup failed (exit 3): broke" in out
    assert "MISMATCH part3" not in out
    assert not (proj / ".superlite-setup.done").exists()


def test_setup_hang_is_a_skip_note(proj: Path, capsys):
    config(proj, setup="sleep 30")
    sub_consumer(proj, sub_cmd())
    assert contract(proj, "--seam", "T2,T3", "--timeout", "1") == 0
    assert "note: part3 skipped: T3 test-cmd.json setup hung (> 1s)" in capsys.readouterr().out


@pytest.mark.skipif(os.name == "nt", reason="POSIX shell job control")
def test_setup_that_leaves_a_background_process_is_not_hung(proj: Path, capsys):
    config(proj, setup="sleep 60 & echo $! > bg.pid")  # the child keeps setup's stdout open, as a started server does
    sub_consumer(proj, sub_cmd())
    try:
        assert contract(proj, "--seam", "T2,T3", "--timeout", "20") == 0
        assert "part3 skipped" not in capsys.readouterr().out
        assert (proj / ".superlite-setup.done").is_file()
        os.kill(int((proj / "bg.pid").read_text()), 0)  # still running for the cmd=, as after run_tests' setup
    finally:
        try:
            os.kill(int((proj / "bg.pid").read_text()), signal.SIGTERM)
        except (OSError, ValueError):
            pass


@pytest.mark.skipif(os.name == "nt", reason="POSIX shell job control")
def test_cmd_that_leaves_a_background_process_is_not_hung(proj: Path, capsys):
    sub_consumer(proj, f"(sleep 30 & echo $! > {shlex.quote(str(proj))}/cmdbg.pid) && {sub_cmd()}")  # stdout stays open
    try:
        assert contract(proj, "--seam", "T2,T3", "--timeout", "10") == 0
        assert "tests hung" not in capsys.readouterr().out
    finally:
        try:
            os.kill(int((proj / "cmdbg.pid").read_text()), signal.SIGTERM)
        except (OSError, ValueError):
            pass


def test_marker_skips_setup(proj: Path, capsys):
    config(proj, setup="exit 9")
    (proj / ".superlite-setup.done").write_text("ok\n")
    sub_consumer(proj, sub_cmd())
    assert contract(proj, "--seam", "T2,T3") == 0
    assert "setup failed" not in capsys.readouterr().out


def test_bare_pytest_fallback_ignores_config(proj: Path, capsys):
    config(proj, env={"B379_FLAG": "on"}, setup="exit 9")
    (proj / "tests").mkdir()
    (proj / "tests" / "test_ui.py").write_text(
        ENV_TEST.replace('assert os.environ.get("B379_FLAG") == "on"', 'assert "B379_FLAG" not in os.environ'),
        encoding="utf-8")
    assert contract(proj, "--seam", "T1,T2") == 0
    assert "setup failed" not in capsys.readouterr().out


def test_project_spec_and_setup_marker(tmp_path: Path, monkeypatch):
    root = tmp_path / "p"
    (root / ".superlite").mkdir(parents=True)
    (root / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "sh", "test": "true", "env": {"B379_FLAG": "on"}, "setup": "touch ready"}),
        encoding="utf-8")
    spec = run_tests.project_spec(root)
    assert spec["env"] == {"B379_FLAG": "on"} and spec["setup"] == "touch ready"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert "B379_FLAG" not in (run_tests.project_spec(empty).get("env") or {})

    def raiser(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(run_tests.testcmd, "resolve", raiser)
    assert run_tests.project_spec(root) == {}
    assert run_tests.setup_marker("/x/tree") == Path("/x/tree/.superlite-setup.done")
    assert run_tests.setup_marker(None) == run_tests.state.default_dir() / "setup.done"
