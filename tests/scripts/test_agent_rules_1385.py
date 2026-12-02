"""Agent rules from issue #1385: refused commands, side effects, absence claims."""
from pathlib import Path

AGENTS = Path(__file__).resolve().parents[2] / "agents"


def _read(name):
    return (AGENTS / name).read_text(encoding="utf-8")


def test_reviewers_refused_command():
    for name in ("package-reviewer.md", "final-reviewer.md"):
        text = _read(name)
        assert text.count("is an answer: never retry it another way") == 1, name
        assert text.count("Not run: <command> - refused: <the reason given>") == 1, name


def test_checker_resolution_off():
    text = _read("checker.md")
    assert text.count("-onlyUsePackageVersionsFromResolvedFile") == 1
    assert text.count("--only-use-versions-from-resolved-file") == 1
    assert text.count("Build changed: <path>") >= 2
    assert "or a build changed a tracked path" in text


def test_checker_own_paths():
    text = _read("checker.md")
    assert text.count("lsregister -u") == 1
    assert text.count("never a path of another worktree, project or run") == 1


def test_remote_rule():
    for name in ("checker.md", "researcher.md"):
        assert _read(name).count("You cannot read a remote system: you have no ssh") == 1, name


def test_researcher_absence():
    text = _read("researcher.md")
    assert text.count("names the command or search that showed it") == 1
    assert text.count("git ls-files <path>") == 1


def test_researcher_concerns():
    assert _read("researcher.md").count("`concerns` list") == 1
