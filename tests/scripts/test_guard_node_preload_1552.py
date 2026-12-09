"""#1552: node preload modules (-r, --require, --import, --loader, bun --preload) are judged like the script they run before."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import main  # noqa: E402

X = "./.superlite/scratch/x.js"
Y = ".superlite/scratch/x.js"
OK = ".superlite/scratch/ok.js"
CODE = "\"require('fs').writeFileSync('src/a.py','y')\""


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/briefs", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    (p / ".superlite/scratch/x.js").write_text("require('fs').writeFileSync('src/a.py', 'y');\n")
    (p / ".superlite/scratch/ok.js").write_text("console.log(1);\n")
    return str(p)


def _main(P, monkeypatch, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    monkeypatch.delenv("NODE_OPTIONS", raising=False)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    return main(["--mode", "active", "--project", P, "--sd", P + "/.superlite"])


def _no_guard_error(P):
    log = Path(P) / ".superlite" / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows


def _blocked(P, monkeypatch, capsys, cmd, text="Blocked target: src/a.py"):
    assert _main(P, monkeypatch, cmd) == 2
    assert text in capsys.readouterr().err


def _passes(P, monkeypatch, cmd):
    assert _main(P, monkeypatch, cmd) == 0
    _no_guard_error(P)


@pytest.mark.parametrize("cmd", [
    f"node -r {X} {OK}", f"node --require {X} {OK}", f"node --require={X} {OK}", f"node --import={X} {OK}",
    f"node --experimental-loader={X} {OK}", f"nodejs -r {X} {OK}", f"bun -r {X} {OK}",
])
def test_preload_judged(P, monkeypatch, capsys, cmd):
    _blocked(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [f"node --import {X} {OK}", f"node --loader {X} {OK}", f"bun --preload {X} {OK}"])
def test_preload_value_pins(P, monkeypatch, capsys, cmd):
    _blocked(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [
    f"node --import ./{OK} {Y}", f"node --loader ./{OK} {Y}", f"bun --preload ./{OK} {Y}",
    f"node --env-file .env {Y}", f"node -C dev {Y}", f"node --input-type module {Y}", f"node --title t {Y}",
])
def test_value_option_not_script(P, monkeypatch, capsys, cmd):
    _blocked(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [f"node -e 1 -r {X}", f"node -r {X} -p 1"])
def test_preload_with_code_judged(P, monkeypatch, capsys, cmd):
    _blocked(P, monkeypatch, capsys, cmd)


@pytest.mark.parametrize("cmd", [f"node --env-file .env -e {CODE}", f"node --title t -e {CODE}"])
def test_code_after_value_option_judged(P, monkeypatch, capsys, cmd):
    _blocked(P, monkeypatch, capsys, cmd)


def test_eval_flag_after_script_judged(P, monkeypatch, capsys):
    _blocked(P, monkeypatch, capsys, f"node {Y} -e 1")


def test_harmless_preload_passes(P, monkeypatch):
    _passes(P, monkeypatch, f"node -r ./{OK} {OK}")


def test_bare_package_passes(P, monkeypatch):
    _passes(P, monkeypatch, f"node -r ts-node/register --import tsx {OK}")


def test_node_builtin_passes(P, monkeypatch):
    _passes(P, monkeypatch, f"node --import node:fs {OK}")


def test_bare_name_not_looked_up(P, monkeypatch, capsys):
    # from the scratch folder the module's own `src/a.py` is a scratch file, so it writes the project's src two levels up
    (Path(P) / ".superlite/scratch/x.js").write_text("require('fs').writeFileSync('../../src/a.py', 'y');\n")
    _passes(P, monkeypatch, "cd .superlite/scratch && node --import x.js ok.js")
    _blocked(P, monkeypatch, capsys, "cd .superlite/scratch && node --import ./x.js ok.js")


def test_data_url_unknown(P, monkeypatch, capsys):
    _blocked(P, monkeypatch, capsys, f"node --import 'data:text/javascript,1' {OK}", "Unresolved word: data:text/javascript,1")


def test_after_script_is_argument(P, monkeypatch):
    _passes(P, monkeypatch, f"node {OK} -r {X}")


def test_file_url_unknown(P, monkeypatch):
    assert _main(P, monkeypatch, f"node --import file:///nope/x.mjs {OK}") == 2


def test_require_before_import(P, monkeypatch, capsys):
    _blocked(P, monkeypatch, capsys, f"node --import ./{OK} -r {X} {OK}")
