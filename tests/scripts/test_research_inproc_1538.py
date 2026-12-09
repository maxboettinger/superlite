"""#1538: research_inproc finds an in-process researcher's Output path from its own transcript."""
import json
import sys
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))

import research_inproc as ri  # noqa: E402


def _user(text, as_blocks=False):
    content = [{"type": "text", "text": text}] if as_blocks else text
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}})


def _setup(tmp_path, text, aid="a1", as_blocks=False, name=None):
    sub = tmp_path / "s1" / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    (sub / (name or f"agent-{aid}.jsonl")).write_text(_user(text, as_blocks) + "\n", encoding="utf-8")
    return {"transcript_path": str(tmp_path / "s1.jsonl"), "session_id": "s1", "agent_id": aid}


def test_output_in_prompt(tmp_path):
    assert ri.inproc_output(_setup(tmp_path, "Task\nOutput: /tmp/out/R1.md\n")) == Path("/tmp/out/R1.md")


def test_brief_file_grants_nothing(tmp_path):
    brief = tmp_path / "R2.md"
    brief.write_text("Goal\nOutput: /x\n", encoding="utf-8")
    assert ri.inproc_output(_setup(tmp_path, f"Read {brief}")) is None


def test_two_output_lines_none(tmp_path):
    assert ri.inproc_output(_setup(tmp_path, "Output: /w/a.md\nOutput: /w/b.md")) is None


def test_two_same_output_lines(tmp_path):
    assert ri.inproc_output(_setup(tmp_path, "Output: /w/a.md\nOutput: /w/a.md")) == Path("/w/a.md")


def test_output_path_with_spaces(tmp_path):
    assert ri.inproc_output(_setup(tmp_path, "Output: /w/my dir/R1.md")) == Path("/w/my dir/R1.md")


def test_backticked_output(tmp_path):
    assert ri.inproc_output(_setup(tmp_path, "Output: `/w/R1.md`")) == Path("/w/R1.md")


def test_content_as_text_blocks(tmp_path):
    assert ri.inproc_output(_setup(tmp_path, "Output: /w/a.md", as_blocks=True)) == Path("/w/a.md")


def test_agent_transcript_path_itself(tmp_path):
    p = _setup(tmp_path, "Output: /w/a.md")
    p["transcript_path"] = str(tmp_path / "s1" / "subagents" / "agent-a1.jsonl")
    p["session_id"] = "other"
    assert ri.inproc_output(p) == Path("/w/a.md")


def test_missing_transcript_none(tmp_path):
    assert ri.inproc_output({"transcript_path": str(tmp_path / "s1.jsonl"), "session_id": "s1", "agent_id": "a3"}) is None


def test_bad_ids_none(tmp_path):
    p = _setup(tmp_path, "Output: /w/a.md")
    assert ri.inproc_output({**p, "agent_id": "../a1"}) is None
    assert ri.inproc_output({**p, "agent_id": "a/1"}) is None
    assert ri.inproc_output({**p, "session_id": "../s1"}) is None


def test_relative_or_dotdot_output_none(tmp_path):
    assert ri.inproc_output(_setup(tmp_path, "Output: out.md")) is None
    assert ri.inproc_output(_setup(tmp_path, "Output: /a/../b.md")) is None


def test_dot_git_output_none(tmp_path):
    assert ri.inproc_output(_setup(tmp_path, "Output: /w/.git/hooks/pre-commit")) is None


def test_first_user_line_only(tmp_path):
    p = _setup(tmp_path, "no output here")
    f = tmp_path / "s1" / "subagents" / "agent-a1.jsonl"
    f.write_text(f.read_text(encoding="utf-8") + _user("Output: /w/a.md") + "\n", encoding="utf-8")
    assert ri.inproc_output(p) is None


def test_dotted_component_before_space_keeps_whole_path(tmp_path):
    assert ri.inproc_output(_setup(tmp_path, "Output: /tmp/project.v2 notes/report.md")) == Path("/tmp/project.v2 notes/report.md")


def test_repeated_spaces_kept(tmp_path):
    assert ri.inproc_output(_setup(tmp_path, "Output: /w/my  dir/R1.md")) == Path("/w/my  dir/R1.md")


def test_quoted_path_drops_trailing_prose(tmp_path):
    assert ri.inproc_output(_setup(tmp_path, 'Output: "/w/R1.md" (write the report here)')) == Path("/w/R1.md")
    assert ri.inproc_output(_setup(tmp_path, "Output: `/w/my  dir/R1.md`, then summarize")) == Path("/w/my  dir/R1.md")


def test_windows_native_paths():
    win = PureWindowsPath
    assert ri._valid("C:\\w\\R1.md", win) == win("C:\\w\\R1.md")
    assert ri._valid("\\\\host\\share\\R1.md", win) == win("\\\\host\\share\\R1.md")
    assert ri._valid("C:\\w\\..\\R1.md", win) is None
    assert ri._valid("C:\\w\\.git\\config", win) is None
    assert ri._valid("C:\\w\\.GIT\\config", win) is None
    assert ri._valid("w\\R1.md", win) is None


def test_dot_git_casefolded_on_posix():
    assert ri._valid("/w/.GIT/hooks/pre-commit") is None
    assert ri._valid("/w/.Git/config") is None
