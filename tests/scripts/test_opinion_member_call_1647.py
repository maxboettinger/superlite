"""`sl opinion` runs its T3 members through `member_call` on the opinion space (#1647)."""
import sys
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import member_call
import opinion
import opinion_git


def test_via_t3_uses_member_call(tmp_path: Path, monkeypatch: Any) -> None:
    seen: dict[str, Any] = {}
    answer = {"status": "ok", "output": {"verdict": "APPROVE"}, "nonce": "ab12", "thread": "t-1", "worktree": "/x", "lines": []}

    def fake_start(space: member_call.Space, member: str, model: str, brief: str, schema: Path, root: Path, **kw: Any) -> dict[str, Any]:
        seen.update(space=space, member=member, model=model, brief=brief, stage=kw.get("stage"), run=kw.get("run"))
        return answer

    monkeypatch.setattr(member_call, "start", fake_start)
    got = opinion._via_t3("astra", "plan", tmp_path, tmp_path, "run-1", "the brief", tmp_path / "s.json")
    assert got == answer
    assert seen["space"] == member_call.Space(tmp_path / "opinions", opinion_git.OPINION_REF, "sl opinion", exclude=tmp_path)
    assert (seen["member"], seen["model"], seen["brief"], seen["stage"]) == ("astra", opinion.MEMBERS["astra"], "the brief", "plan")
    assert seen["run"] == "run-1"


def test_cleanup_uses_member_call(tmp_path: Path, monkeypatch: Any, capsys: Any) -> None:
    seen: dict[str, Any] = {}

    def fake_close(space: member_call.Space, nonce: str | None = None, **kw: Any) -> tuple[int, list[str]]:
        seen.update(space=space, nonce=nonce, wait=kw.get("wait"))
        return 3, ["opinion: astra run r-1 is running"]

    monkeypatch.setattr(member_call, "close", fake_close)
    monkeypatch.setattr(opinion.state, "resolve", lambda plan: tmp_path)
    assert opinion.main(["cleanup", "--plan", "p.md", "--wait"]) == 3
    assert capsys.readouterr().out == "opinion: astra run r-1 is running\n"
    assert seen["space"] == member_call.Space(tmp_path / "opinions", opinion_git.OPINION_REF, "sl opinion", exclude=tmp_path)
    assert (seen["nonce"], seen["wait"]) == (None, True)
