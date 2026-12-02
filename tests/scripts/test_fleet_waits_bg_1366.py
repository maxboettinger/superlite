"""fleet_waits names the command a pane's background shell runs (#1366)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"))
import fleet_waits  # noqa: E402

BASE = [(100, 1, 900, "-zsh"), (101, 100, 890, "claude --model opus"), (102, 101, 300, "caffeinate -i -t 300")]


def shell(cmd, pid=103, secs=600):
    return (pid, 101, secs, f"/bin/zsh -c source /x/snap.sh 2>/dev/null || true && eval '{cmd}' < /dev/null && pwd -P >| /tmp/claude-1-cwd")


def test_bg_leaf_names_eval_command():
    assert fleet_waits.bg_leaf(100, BASE + [shell("cat > notes.txt"), (104, 103, 600, "cat")]) == "cat > notes.txt"


def test_bg_leaf_none_without_shell():
    assert fleet_waits.bg_leaf(100, BASE) is None


def test_bg_leaf_unescapes_quotes():
    assert fleet_waits.bg_leaf(100, BASE + [shell("echo '\\''hi'\\''")]) == "echo 'hi'"


def test_bg_leaf_unescapes_claude_codes_quoting():
    # Claude Code writes a single quote inside eval '...' as '"'"'
    assert fleet_waits.bg_leaf(100, BASE + [shell("grep -n '\"'\"'x y'\"'\"' f.txt")]) == "grep -n 'x y' f.txt"


def test_bg_leaf_longest_running_wins():
    procs = BASE + [shell("short one", pid=103, secs=60), shell("long one", pid=105, secs=600)]
    assert fleet_waits.bg_leaf(100, procs) == "long one"


def test_bg_leaf_leaf_args_without_eval():
    sh = (103, 101, 600, "/bin/sh -c sleep 100")
    assert fleet_waits.bg_leaf(100, BASE + [sh, (104, 103, 600, "sleep 100")]) == "sleep 100"
    assert fleet_waits.bg_leaf(100, BASE + [sh]) == "/bin/sh -c sleep 100"


def test_bg_leaf_skips_shell_running_claude():
    procs = [(100, 1, 900, "-zsh"), (101, 100, 890, "zsh -c claude --model x"), (102, 101, 880, "claude --model x")]
    assert fleet_waits.bg_leaf(100, procs) is None


def test_bg_leaf_cut_at_80():
    got = fleet_waits.bg_leaf(100, BASE + [shell(" ".join(["word"] * 40))])
    assert fleet_waits.BG_MAX == 80
    assert len(got) <= 80 and got.endswith("word")


def test_bg_command(monkeypatch):
    monkeypatch.setattr(fleet_waits.hc, "call", lambda argv: {"process_info": {"shell_pid": 100}})
    monkeypatch.setattr(fleet_waits.hc, "_pick", lambda out, key: out[key])
    monkeypatch.setattr(fleet_waits, "_ps", lambda: BASE + [shell("make all")])
    assert fleet_waits.bg_command("p1") == "make all"


def test_bg_command_failure_gives_none(monkeypatch):
    def boom(argv):
        raise fleet_waits.hc.HerdrError("pane_not_found", "no pane")
    monkeypatch.setattr(fleet_waits.hc, "call", boom)
    assert fleet_waits.bg_command("p1") is None
