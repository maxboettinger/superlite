"""#1503: a Python brief generator whose only unknown part is the file name under .superlite/briefs or .superlite/scratch passes."""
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
    return str(p)


def _run(P, tmp_path, monkeypatch, capsys, body):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    cmd = f"cat > .superlite/scratch/mk.py <<'PYEOF'\nimport sys\nfrom pathlib import Path\n{body}\nPYEOF\npython3 .superlite/scratch/mk.py a b"
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = main(["--mode", "active", "--project", P, "--sd", str(sd)])
    capsys.readouterr()
    log = sd / "incidents.jsonl"
    rows = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    assert not [r for r in rows if r["kind"] == "guard-error"]  # an internal error also exits 0
    return code


@pytest.mark.parametrize("body", [
    "for t in sys.argv[1:]: open(f'.superlite/briefs/{t}.md', 'w').write('x')",
    "for t in sys.argv[1:]: open('.superlite/briefs/' + t + '.md', 'w').write('x')",
    "for t in sys.argv[1:]: (Path('.superlite/scratch') / f'{t}.txt').write_text('x')",
    "for t in sys.argv[1:]: open(f'.superlite/briefs/ref/{t}.md', 'w').write('x')",
], ids=["fstring", "concat", "path_join", "nested"])
def test_brief_name_passes(P, tmp_path, monkeypatch, capsys, body):
    assert _run(P, tmp_path, monkeypatch, capsys, body) == 0


@pytest.mark.parametrize("body", [
    "for t in sys.argv[1:]: open('.superlite/briefs/' + t + '/../../src/a.py', 'w')",
    "for d in sys.argv[1:]: open(f'.superlite/{d}/x.md', 'w')",
    "for t in sys.argv[1:]: open(f'.superlite/other/{t}.md', 'w')",
    "for t in sys.argv[1:]: open(f'src/{t}.py', 'w')",
    "for t in sys.argv[1:]: open(f'.superlite/briefs/../../src/{t}.py', 'w')",
    "for t in sys.argv[1:]: open('.superlite/briefs/' + t + '\\\\..\\\\..\\\\src\\\\a.py', 'w')",
    "for t in sys.argv[1:]:\n    p = '.superlite/briefs/' + t\n    open(p + '\\\\..\\\\..\\\\src\\\\a.py', 'w')",
], ids=["traversal_suffix", "unknown_folder", "other_state_folder", "src_name", "dotdot_folder", "backslash_suffix", "backslash_suffix_name"])
def test_other_targets_block(P, tmp_path, monkeypatch, capsys, body):
    assert _run(P, tmp_path, monkeypatch, capsys, body) == 2


@pytest.mark.parametrize("call", [
    "shutil.rmtree(f'.superlite/briefs/{t}')",
    "os.remove(f'.superlite/briefs/{t}')",
    "os.rename('x', f'.superlite/briefs/{t}')",
    "os.symlink('x', f'.superlite/briefs/{t}')",
    "os.rename('.superlite/scratch/x', f'.superlite/briefs/{t}')",  # only the destination can block
], ids=["rmtree", "remove", "rename", "symlink", "rename_destination"])
def test_removal_move_and_link_targets_block(P, tmp_path, monkeypatch, capsys, call):
    assert _run(P, tmp_path, monkeypatch, capsys, f"import os, shutil\nfor t in sys.argv[1:]: {call}") == 2


@pytest.mark.parametrize("body", [
    "for t in sys.argv[1:]: (Path('.superlite/scratch') / t / 'fixed.py').write_text('x')",
    "for t in sys.argv[1:]: open(f'.superlite/scratch/{t}/fixed.py', 'w')",
], ids=["path_join", "fstring"])
def test_unknown_directory_part_blocks(P, tmp_path, monkeypatch, capsys, body):
    assert _run(P, tmp_path, monkeypatch, capsys, body) == 2


def test_guard_error_fails_a_pass_assertion(P, tmp_path, monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr("guard_judge.judge", boom)
    with pytest.raises(AssertionError):
        _run(P, tmp_path, monkeypatch, capsys, "pass")


@pytest.mark.parametrize("body", [
    "for t in sys.argv[1:]:\n    p = f'.superlite/briefs/{t}.md'\n    open(p, 'w').write('x')",
    "for t in sys.argv[1:]:\n    p = Path('.superlite/briefs') / f'{t}.md'\n    p.write_text('x')",
    "import os\nfor t in sys.argv[1:]: os.open(f'.superlite/briefs/{t}.md', os.O_WRONLY | os.O_CREAT)",
], ids=["assigned_fstring", "assigned_path", "os_open"])
def test_assigned_and_os_open_brief_names_pass(P, tmp_path, monkeypatch, capsys, body):
    assert _run(P, tmp_path, monkeypatch, capsys, body) == 0


@pytest.mark.parametrize("body", [
    "import os\nfor t in sys.argv[1:]:\n    p = f'.superlite/briefs/{t}.md'\n    os.remove(p)",
    "for d in sys.argv[1:]:\n    p = f'.superlite/{d}/x.md'\n    open(p, 'w')",
    "import os\nfor d in sys.argv[1:]: os.open(f'.superlite/{d}/x.md', os.O_WRONLY | os.O_CREAT)",
], ids=["assigned_removal", "assigned_unknown_folder", "os_open_unknown_folder"])
def test_assigned_and_os_open_other_targets_block(P, tmp_path, monkeypatch, capsys, body):
    assert _run(P, tmp_path, monkeypatch, capsys, body) == 2


@pytest.mark.parametrize("body", [
    "for t in sys.argv[1:]:\n    p = 'src/a.py'\n    if t: p = f'.superlite/briefs/{t}.md'\n    open(p, 'w')",
    "for t in sys.argv[1:]:\n    p = f'.superlite/briefs/{t}.md'\n    if t: p = 'src/a.py'\n    open(p, 'w')",
    "for t in sys.argv[1:]:\n    p = f'.superlite/briefs/{t}.md'\n    for p in ['src/a.py']: open(p, 'w')",
    "for t in sys.argv[1:]:\n    p = 'src/a.py'\n    if t: p = Path('.superlite/briefs') / f'{t}.md'\n    p.write_text('x')",
], ids=["literal_then_partial", "partial_then_literal", "partial_then_for", "literal_then_partial_receiver"])
def test_every_value_of_a_partial_name_is_judged(P, tmp_path, monkeypatch, capsys, body):
    assert _run(P, tmp_path, monkeypatch, capsys, body) == 2


def test_two_partial_brief_values_pass(P, tmp_path, monkeypatch, capsys):
    body = "for t in sys.argv[1:]:\n    p = f'.superlite/briefs/{t}.md'\n    if t: p = f'.superlite/scratch/{t}.md'\n    open(p, 'w')"
    assert _run(P, tmp_path, monkeypatch, capsys, body) == 0
