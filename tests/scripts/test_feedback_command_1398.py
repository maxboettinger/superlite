"""#1398: a rule-block stop row's `command` reaches its auto feedback entry, and triage prints it without changing the grouping."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import feedback  # noqa: E402
import finish  # noqa: E402

ROW = {"kind": "rule-block", "agent": "coordinator", "tool": "Bash", "target": "src/a.py", "rule": "code", "cwd": "/p",
       "command": "printf x > src/a.py"}
BARE = {k: v for k, v in ROW.items() if k != "command"}


def write(tmp_path, *rows):
    p = tmp_path / "incidents.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return p


def inbox():
    f = Path(os.environ["SUPERLITE_HOME"]) / "feedback.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]


def cli(tmp_path, *args):
    r = subprocess.run([sys.executable, str(SCRIPTS / "feedback.py"), *args], capture_output=True, text=True,
                       cwd=tmp_path, env=dict(os.environ))
    assert r.returncode == 0, r.stderr
    return r.stdout


def triage(tmp_path, *extra):
    f = tmp_path / "issues.json"
    f.write_text("[]", encoding="utf-8")
    return cli(tmp_path, "triage", "--issues", str(f), *extra)


def log(tmp_path, *rows):
    return finish.log_auto(finish.read_stops(write(tmp_path, *rows), commands=True))


def test_read_stops_default_stays_three_items(tmp_path):
    assert finish.read_stops(write(tmp_path, ROW)) == [("rule-block", "Bash", "src/a.py (rule code, cwd /p)")]


def test_read_stops_with_commands_adds_the_command(tmp_path):
    assert finish.read_stops(write(tmp_path, ROW, BARE), commands=True) == [
        ("rule-block", "Bash", "src/a.py (rule code, cwd /p)", "printf x > src/a.py"),
        ("rule-block", "Bash", "src/a.py (rule code, cwd /p)", "")]


def test_read_stops_command_is_one_line(tmp_path):
    row = dict(ROW, command="printf x\n  > src/a.py")
    assert finish.read_stops(write(tmp_path, row), commands=True)[0][3] == "printf x > src/a.py"


def test_log_auto_entry_holds_the_command(tmp_path):
    assert log(tmp_path, ROW) == 1
    (e,) = inbox()
    assert e["command"] == "printf x > src/a.py"
    assert e["target"] == "src/a.py (rule code, cwd /p)"
    assert "printf" not in e["text"]


def test_log_auto_takes_three_item_stops(tmp_path):
    assert finish.log_auto([("rule-block", "Bash", "src/a.py")]) == 1
    assert "command" not in inbox()[0]


def test_add_auto_scrubs_the_command():
    assert feedback.add_auto("Bash", "rule-block", "src/a.py", "1.7.31", command="rm /Users/x/p/src/a.py") is True
    assert inbox()[-1]["command"] == "rm ~/p/src/a.py"


def test_add_auto_without_command_writes_no_field():
    assert feedback.add_auto("Bash", "rule-block", "src/a.py", "1.7.31") is True
    assert "command" not in inbox()[-1]


def test_finish_main_logs_the_command(tmp_path, capsys):
    from test_finish_closeout import finish_out, run_folder
    plan = run_folder(tmp_path / "r", [ROW, dict(ROW, command="rm src/a.py")])
    finish_out(capsys, "--plan", str(plan))
    assert [e.get("command") for e in inbox()] == ["printf x > src/a.py", "rm src/a.py"]


def test_same_target_different_commands_form_one_group(tmp_path):
    assert log(tmp_path, ROW, dict(ROW, command="rm src/a.py")) == 2
    out = triage(tmp_path)
    assert ", 1 groups" in out.splitlines()[0]
    assert out.count("\n## ") == 1 and "## 1. ×2 auto:" in out
    assert '- commands: "printf x > src/a.py"; "rm src/a.py"\n' in out


def test_triage_cuts_commands_after_three(tmp_path):
    assert log(tmp_path, *[dict(ROW, command=f"rm src/a{i}.py") for i in range(5)]) == 5
    out = triage(tmp_path)
    assert '- commands: "rm src/a0.py"; "rm src/a1.py"; "rm src/a2.py" (+2 more)\n' in out


def test_triage_json_group_lists_commands(tmp_path):
    assert log(tmp_path, ROW, dict(ROW, command="rm src/a.py"), dict(ROW, command="rm src/a.py")) == 3
    (g,) = json.loads(triage(tmp_path, "--json"))["groups"]
    assert g["count"] == 3 and g["commands"] == ["printf x > src/a.py", "rm src/a.py"]


def test_group_without_commands_prints_no_line(tmp_path):
    assert log(tmp_path, BARE, BARE) == 2
    out = triage(tmp_path)
    assert "## 1. ×2 auto:" in out and "- commands:" not in out
    (g,) = json.loads(triage(tmp_path, "--json"))["groups"]
    assert g["commands"] == []


def test_hand_written_group_shows_a_joined_blocks_command(tmp_path):
    cli(tmp_path, "add", "the guard refuses src/a.py although the task owns it", "--kind", "bug")
    assert log(tmp_path, ROW) == 1
    out = triage(tmp_path)
    assert out.count("\n## ") == 1 and "## 1. ×2 " in out
    assert '- commands: "printf x > src/a.py"\n' in out
    assert feedback.group_commands(inbox()) == ["printf x > src/a.py"]


def test_add_auto_hides_env_secrets_of_the_command():
    cmd = "GITHUB_TOKEN=abcdef1234567890 PGPASSWORD='two words' API_KEY=$KEY max_tokens=5 rm src/a.py"
    assert feedback.add_auto("Bash", "rule-block", "src/a.py", "1.7.31", command=cmd) is True
    assert inbox()[-1]["command"] == "GITHUB_TOKEN=<secret> PGPASSWORD=<secret> API_KEY=$KEY max_tokens=5 rm src/a.py"
