"""fleet_waits lists every background command of a pane (#1704)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"))
import fleet_waits  # noqa: E402

COUNCIL = [
    (101, 100, 900, "claude"),
    (102, 101, 600, "/bin/zsh -c eval 'council run --stage plan'"),
    (103, 102, 590, "python3 council.py"),
    (104, 101, 30, "/bin/zsh -c eval 'sl run_tests --full'"),
    (105, 104, 29, "python3 run_tests.py"),
]


def test_bg_leaves_lists_each_shell():
    assert fleet_waits.bg_leaves(100, COUNCIL) == ["council run --stage plan", "sl run_tests --full"]


def test_bg_leaves_empty_without_shell():
    assert fleet_waits.bg_leaves(100, [(101, 100, 900, "claude")]) == []


def test_nested_shell_listed_once():
    procs = [
        (101, 100, 900, "claude"),
        (102, 101, 600, "/bin/zsh -c eval 'make all'"),
        (106, 102, 500, "/bin/zsh -c eval 'inner step'"),
    ]
    assert fleet_waits.bg_leaves(100, procs) == ["make all"]


def test_order_longest_first():
    procs = [
        (101, 100, 900, "claude"),
        (102, 101, 10, "/bin/zsh -c eval 'short one'"),
        (103, 101, 50, "/bin/zsh -c eval 'long one'"),
    ]
    assert fleet_waits.bg_leaves(100, procs) == ["long one", "short one"]


def test_bg_leaf_unchanged():
    assert fleet_waits.bg_leaf(100, COUNCIL) == "council run --stage plan"
    assert fleet_waits.bg_leaf(100, [(101, 100, 900, "claude")]) is None


def test_bg_commands_lists_pane_shells(monkeypatch):
    monkeypatch.setattr(fleet_waits.hc, "call", lambda argv: {"process_info": {"shell_pid": 100}})
    monkeypatch.setattr(fleet_waits.hc, "_pick", lambda out, key: out[key])
    monkeypatch.setattr(fleet_waits, "_ps", lambda: [(100, 1, 900, "-zsh")] + COUNCIL)
    assert fleet_waits.bg_commands("p1") == ["council run --stage plan", "sl run_tests --full"]


def test_bg_commands_failure_gives_empty(monkeypatch):
    def boom(argv):
        raise fleet_waits.hc.HerdrError("pane_not_found", "no pane")
    monkeypatch.setattr(fleet_waits.hc, "call", boom)
    assert fleet_waits.bg_commands("p1") == []
