"""#1504: `node --check FILE` and `node -c FILE` read the file; a run, inline code or a preload stays judged."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import main  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", ".superlite/briefs", ".superlite/scratch"):
        (p / d).mkdir(parents=True)
    (p / ".superlite/scratch/x.mjs").write_text("import {spawn} from 'child_process'; spawn(process.argv[2], ['a']);\n")
    return str(p)


def _main(P, monkeypatch, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    return main(["--mode", "active", "--project", P, "--sd", P + "/.superlite"])


def _no_guard_error(P):  # main exits 0 after an internal error too; a pass must not come from one
    log = Path(P) / ".superlite" / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []
    assert not [r for r in rows if r.get("kind") == "guard-error"], rows


@pytest.mark.parametrize("cmd", [
    "node --check .superlite/scratch/x.mjs",  # test_node_check_passes
    "node -c .superlite/scratch/x.mjs",  # test_node_c_passes
    "node --check -- .superlite/scratch/x.mjs",  # `--` ends the options after --check
], ids=["check", "c", "check_dashdash"])
def test_node_check_passes(P, monkeypatch, cmd):
    monkeypatch.delenv("NODE_OPTIONS", raising=False)
    assert _main(P, monkeypatch, cmd) == 0
    _no_guard_error(P)


@pytest.mark.parametrize("cmd", [
    "node .superlite/scratch/x.mjs",  # test_node_run_still_judged
    "node --check -e \"require('fs').writeFileSync('src/a.js','x')\"",  # test_node_check_eval_judged
    "node -r ./.superlite/scratch/x.mjs --check .superlite/scratch/x.mjs",  # test_node_check_preload_judged
    "node --env-file=.env --check .superlite/scratch/x.mjs",
    "node --experimental-config-file=c.json --check .superlite/scratch/x.mjs",
    "NODE_OPTIONS=--require=./y.js node --check .superlite/scratch/x.mjs",
    "env NODE_OPTIONS=--require=./y.js node --check .superlite/scratch/x.mjs",
    "export NODE_OPTIONS=--require=./y.js; node --check .superlite/scratch/x.mjs",
    "export NODE_OPT''IONS=--require=./y.js; node --check .superlite/scratch/x.mjs",
], ids=["run", "eval", "preload", "env_file", "config_file", "prefix", "env", "export", "export_quoted"])
def test_node_still_judged(P, monkeypatch, cmd):
    monkeypatch.delenv("NODE_OPTIONS", raising=False)
    assert _main(P, monkeypatch, cmd) == 2


def test_node_options_in_hook_environment_judged(P, monkeypatch):
    monkeypatch.setenv("NODE_OPTIONS", "--require=./y.js")
    assert _main(P, monkeypatch, "node --check .superlite/scratch/x.mjs") == 2


@pytest.mark.parametrize("cmd", [
    "node .superlite/scratch/x.mjs -c",
    "node .superlite/scratch/x.mjs --check",
], ids=["script_arg_c", "script_arg_check"])
def test_check_flag_after_script_is_an_argument(P, monkeypatch, cmd):  # --check after the script file is the script's argument: the run is still judged
    assert _main(P, monkeypatch, cmd) == 2


def test_dash_c_after_double_dash_is_a_script(P, monkeypatch):  # `--` ends node's options: a file named -c after it is run
    (Path(P) / ".superlite/scratch/-c").write_text((Path(P) / ".superlite/scratch/x.mjs").read_text())
    assert _main(P, monkeypatch, "cd .superlite/scratch; node -- -c") == 2
