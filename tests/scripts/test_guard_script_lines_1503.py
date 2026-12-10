"""#1503, #1423 end to end: a scratch or session-written script's unresolved path names its line and the script hint;
an imported module's extract() and a later `$?` no longer refuse the call."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_judge  # noqa: E402
from guard_judge import main  # noqa: E402

PROBE = ('import os\nimport sys\nimport helper\nout = sys.argv[1]\ncdir = os.path.join(helper.out_dir(out), "home")\n'
         'with open(os.path.join(cdir, "d.png"), "wb") as g:\n    g.write(b"x")\n')
WRITER = ('import os\nimport sys\nout = sys.argv[1]\nos.makedirs(os.path.join(out, "run"), exist_ok=True)\n'
          'with open(os.path.join(out, "run", "a.json"), "w") as f:\n    f.write("{}")\n')
TOOL = "from pkg import decode\nentries = decode.extract(decode.read_events(paths), a, b)\nprint(entries)\n"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "bench", "docs/plans", ".superlite/briefs", ".superlite/scratch", ".superlite/fleet/reports"):
        (p / d).mkdir(parents=True)
    (p / ".superlite/scratch/probe.py").write_text(PROBE)
    (p / ".superlite/scratch/w.py").write_text(WRITER)
    (p / "bench/tool.py").write_text(TOOL)
    return str(p)


def _main(P, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = main(["--mode", "active", "--project", P, "--sd", P + "/.superlite"])
    return code, capsys.readouterr().err.splitlines()


def test_scratch_script_function_path_names_line_and_hint(P, monkeypatch, capsys):
    cmd = "python3 -I -B .superlite/scratch/probe.py .superlite/scratch/out > .superlite/scratch/o.txt 2> .superlite/scratch/e.txt"
    code, lines = _main(P, monkeypatch, capsys, cmd)
    assert code == 2
    assert lines[-2] == 'Unresolved word: ? (from python3: script line 6: with open(os.path.join(cdir, "d.png"), "wb") as g:)'
    assert lines[-3] == guard_judge.SCRIPT_HINT
    assert lines[-1].startswith("Blocked command: python3 -I -B .superlite/scratch/probe.py")


def test_scratch_script_writing_its_argv_folder_passes(P, monkeypatch, capsys):
    assert _main(P, monkeypatch, capsys, "python3 .superlite/scratch/w.py .superlite/scratch/out")[0] == 0


def test_same_script_writing_code_blocks(P, monkeypatch, capsys):
    code, lines = _main(P, monkeypatch, capsys, "python3 .superlite/scratch/w.py src")
    assert code == 2 and not any(x.startswith("Unresolved word:") for x in lines)


def test_session_written_tool_with_module_extract_passes(P, monkeypatch, capsys):
    cmd = ('python3 bench/tool.py --dry-run > .superlite/scratch/o.txt 2> .superlite/scratch/e.txt; '
           'echo "exit $?" > .superlite/scratch/rc.txt')
    assert _main(P, monkeypatch, capsys, cmd)[0] == 0


def test_heredoc_reports_split_names_its_line(P, monkeypatch, capsys):
    cmd = ("python3 - <<'EOF'\nimport json\nd = json.load(open('.superlite/fleet/reports/FR1.json'))\n"
           "for n, f in enumerate(d['findings'], 1):\n    json.dump(f, open(f'.superlite/fleet/reports/FR1-f{n}.json', 'w'))\nEOF")
    code, lines = _main(P, monkeypatch, capsys, cmd)
    assert code == 2
    assert lines[-2] == "Unresolved word: ? (from python3: script line 4: json.dump(f, open(f'.superlite/fleet/reports/FR1-f{n}.json', 'w')))"
    assert lines[-3] == guard_judge.SCRIPT_HINT
