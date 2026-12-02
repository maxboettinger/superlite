"""agents/checker.md says up front which command shapes need no permission dialog (#1442)."""
import re
from pathlib import Path

TEXT = (Path(__file__).resolve().parents[2] / "agents" / "checker.md").read_text(encoding="utf-8")


def section(name):
    m = re.search(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", TEXT, re.S | re.M)
    assert m, name
    return m.group(1)


def test_command_shape_follows_every_check_runs():
    heads = re.findall(r"^## (.+)$", TEXT, re.M)
    assert heads.index("Command shape") == heads.index("Every check runs") + 1
    assert heads.index("Command shape") < heads.index("Command checks (no running app)")


def test_one_command_per_call():
    s = section("Command shape")
    assert "One command per Bash call" in s
    for shape in ("`&&`", "`;`", "`nohup`", "trailing `&`", "runs exactly as the brief writes it"):
        assert shape in s, shape


def test_build_in_the_foreground():
    s = section("Command shape")
    assert "Build in the foreground, Bash timeout 600000 ms" in s


def test_refused_command_is_not_reachable():
    s = section("Command shape")
    assert "never retry it in another shape" in s
    assert "is NOT REACHABLE, naming the command and the refusal" in s
    assert "replaces the refusal message's \"Status: BLOCKED\"" in s
    assert "a refused build still ends BLOCKED" in s


def test_web_server_has_an_allowed_form():
    s = section("Web apps")
    assert "`run_in_background: true`" in s and "never `nohup` or a trailing `&`" in s
    assert "`lsof -nP -tiTCP:<port> -sTCP:LISTEN`" in s and "`kill <PID>`" in s
    assert "stop the server by PID" in s
