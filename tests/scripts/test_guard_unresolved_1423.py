"""#1423: `$$` is digits, so a `$$` target is judged by its literal folder; a protected block from an unresolved word names the word and the way out."""
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

import guard_judge  # noqa: E402
from guard_judge import judge, main  # noqa: E402


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src", "docs/plans", ".superlite/briefs"):
        (p / d).mkdir(parents=True)
    return str(p)


def run(cmd, P):
    return judge(cmd, P, P, "active")


def _main(P, tmp_path, monkeypatch, capsys, cmd):
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    monkeypatch.delenv("SUPERLITE_GUARD_NONCE", raising=False)
    sd = tmp_path / "sd"
    sd.mkdir(exist_ok=True)
    hook = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": P}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
    code = main(["--mode", "active", "--project", P, "--sd", str(sd)])
    err = capsys.readouterr().err
    inc = sd / "incidents.jsonl"
    rows = [json.loads(x) for x in inc.read_text().splitlines()] if inc.exists() else []
    return code, err, rows


@pytest.mark.parametrize("cmd", [
    "cat > /tmp/r.$$ <<'E'\nx\nE",
    "echo x > /tmp/r.$$",
    'echo x > "/tmp/r.$$"',
    'R=/tmp/r.$$; echo x > "$R"',
    "mkdir -p /tmp/d.$$ && echo x > /tmp/d.$$/f",
    "n=src; echo x > /tmp/x$$n",
    "echo x > .superlite/briefs/b.$$.md",
])
def test_dollar_dollar_outside_or_allowed_passes(P, cmd):
    assert run(cmd, P) is None


@pytest.mark.parametrize("cmd", [
    "cat > src/x.$$",
    "echo x > src/x.$$.py",
    'echo x > "src/$$"',
    "n=x; echo y > src/a$$n",
])
def test_dollar_dollar_in_project_code_blocks(P, cmd):
    v = run(cmd, P)
    assert v is not None and v.kind == "code" and v.rel.startswith("src/")


def test_placeholder_names_the_target(P):
    assert guard_judge.PID_PLACEHOLDER == "00"
    assert run("cat > src/x.$$", P).rel == "src/x.00"
    assert run("n=x; echo y > src/a$$n", P).rel == "src/a00n"  # `$$n` is the PID then a literal n


def test_script_written_to_dollar_dollar_is_judged_by_its_text(P):
    bad = "cat > /tmp/r.$$ <<'E'\nopen('src/x.py', 'w').write('x')\nE\npython3 /tmp/r.$$"
    v = run(bad, P)
    assert v is not None and v.kind == "code" and v.rel == "src/x.py"
    assert run("cat > /tmp/r.$$ <<'E'\nprint(1)\nE\npython3 /tmp/r.$$", P) is None


def test_protected_unresolved_names_word_and_way_out(P, tmp_path, monkeypatch, capsys):
    cmd = "echo x > .superlite/briefs/$name.md; cat .superlite/orchestrator.json"
    code, err, rows = _main(P, tmp_path, monkeypatch, capsys, cmd)
    lines = err.splitlines()
    assert code == 2 and "never written directly" in err
    why = ("Why protected: the command names a protected file (orchestrator.json); "
           "the target the guard cannot resolve may be one of them.")
    assert why in lines and guard_judge.UNRESOLVED_HINT in lines
    assert lines.index(why) < lines.index(guard_judge.UNRESOLVED_HINT)
    assert lines[-2:] == ["Unresolved word: .superlite/briefs/$name.md", "Blocked command: " + cmd]
    assert rows[-1]["rule"] == "protected"
    assert rows[-1]["target"].startswith("unresolved .superlite/briefs/$name.md in: ")


def test_protected_names_each_mentioned_file(P, tmp_path, monkeypatch, capsys):
    cmd = 'rm "$X"; cat .superlite/BACKLOG.json .superlite/orchestrator.json'
    code, err, _ = _main(P, tmp_path, monkeypatch, capsys, cmd)
    assert code == 2
    assert ("Why protected: the command names a protected file (orchestrator.json, backlog.json); "
            "the target the guard cannot resolve may be one of them.") in err.splitlines()


def test_code_unresolved_tail_unchanged(P, tmp_path, monkeypatch, capsys):
    cmd = "echo x > .superlite/briefs/$name.md"
    code, err, _ = _main(P, tmp_path, monkeypatch, capsys, cmd)
    lines = err.splitlines()
    assert code == 2 and "Why protected" not in err and "never written directly" not in err
    assert lines[-2:] == ["Unresolved word: .superlite/briefs/$name.md", "Blocked command: " + cmd]


def test_named_protected_block_unchanged(P, tmp_path, monkeypatch, capsys):
    code, err, _ = _main(P, tmp_path, monkeypatch, capsys, "echo x > .superlite/orchestrator.json")
    assert code == 2 and "never written directly" in err
    assert "Why protected" not in err and "Unresolved word" not in err and "Blocked command" not in err


def test_protected_without_name_in_command_lists_every_name(P, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(guard_judge, "judge", lambda *a, **k: guard_judge.Verdict("?", "?", "protected", "$X"))
    code, err, _ = _main(P, tmp_path, monkeypatch, capsys, 'rm "$X"')
    assert code == 2
    assert ("Why protected: the command names a protected file (orchestrator.json, human-replies.jsonl, backlog.json, render-edits.json); "
            "the target the guard cannot resolve may be one of them.") in err.splitlines()


def test_protected_captured_word_gets_the_capture_hint(P, tmp_path, monkeypatch, capsys):
    cmd = 'B=$(sl findings route --plan P r.json | tail -1); echo x > "$B"; cat .superlite/orchestrator.json'
    code, err, _ = _main(P, tmp_path, monkeypatch, capsys, cmd)
    lines = err.splitlines()
    assert code == 2 and any(x.startswith("Why protected:") for x in lines)
    assert lines[lines.index("Unresolved word: $B") - 1] == guard_judge.guard_tools.ROUTE_CAPTURE_HINT
