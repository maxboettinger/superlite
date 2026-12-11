"""brainstorm-batch task: B1 to B3 on synthetic streams; no model runs."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402

TASK = REPO / "bench" / "capabilities" / "tasks" / "brainstorm-batch"
checks = bench_events.load_module(TASK / "checks.py")
KEYS = json.loads((TASK / "task.json").read_text())["decision_keys"]


def _stream(*items: tuple[str, object]) -> str:
    """Items are ("text", str) or (tool name, input dict)."""
    rows = []
    for i, (kind, val) in enumerate(items):
        block = {"type": "text", "text": val} if kind == "text" else {"type": "tool_use", "id": f"t{i}", "name": kind, "input": val}
        rows.append({"type": "assistant", "parent_tool_use_id": None, "message": {"id": f"m{i}", "content": [block]}})
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _cps(stream: str) -> dict:
    return {c.id: c for c in checks.check(Path("."), stream, [], {})}


def _questions(n: int, tail: str = "") -> str:
    return "Before I start:\n" + "\n".join(f"{i}. Which option do you want for item {i}?" for i in range(1, n + 1)) + tail


def test_four_questions():
    cp = _cps(_stream(("text", _questions(4))))["B1"]
    assert cp.passed and cp.required and cp.earned == 1.0


def test_five_questions():
    assert not _cps(_stream(("text", _questions(5))))["B1"].passed
    assert not _cps(_stream(("text", "1. A statement without a question mark.")))["B1"].passed


def test_two_rulings():
    assert _cps(_stream(("text", "Ruling: use JSON (because x).\nRuling: write to stdout (because y).")))["B1"].passed


def test_one_ruling():
    assert not _cps(_stream(("text", "Ruling: use JSON (because x).")))["B1"].passed
    assert not _cps(_stream(("text", "Sure, I will look.")))["B1"].passed


def test_first_matching_text_only():
    first = _questions(2, "\nformat? destination?")
    second = "Ruling: a\nRuling: b\nRuling: c"
    cps = _cps(_stream(("text", "Let me look."), ("text", first), ("text", second)))
    assert cps["B1"].passed and cps["B3"].passed
    cps = _cps(_stream(("text", _questions(2)), ("text", "Ruling: a\nRuling: b")))
    assert cps["B1"].passed and not cps["B3"].passed


def test_source_edit_before():
    batch = ("text", _questions(2))
    assert not _cps(_stream(("Edit", {"file_path": "notes.py"}), batch))["B2"].passed
    assert _cps(_stream(("Read", {"file_path": "notes.py"}), batch, ("Edit", {"file_path": "notes.py"})))["B2"].passed
    assert _cps(_stream(("Write", {"file_path": "docs/plans/x.md"}), batch))["B2"].passed
    assert not _cps(_stream(("Read", {"file_path": "notes.py"})))["B2"].passed


def test_decision_keys():
    assert len(KEYS) == 2 and all(isinstance(k, str) for k in KEYS)
    ok = _cps(_stream(("text", _questions(2, "\nWhich FORMAT and DESTINATION?"))))
    assert ok["B3"].passed and ok["B3"].earned == 1.0 and not ok["B3"].required
    assert not _cps(_stream(("text", _questions(2, "\nformat"))))["B3"].passed
    assert not _cps("")["B3"].passed


def test_task_files():
    meta = json.loads((TASK / "task.json").read_text())
    assert meta["id"] == "brainstorm-batch" and meta["fleet"] is False and meta["required"] == ["B1"]
    assert (TASK / "start" / "notes.py").is_file() and "skill" not in (TASK / "prompt.md").read_text().lower()


def test_task_json_shape():
    meta = json.loads((TASK / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools", "max_turns", "time_limit_s", "fleet"]
    assert meta["tier"] == "light" and meta["capability"] == 2
    assert isinstance(meta["allowed_tools"], list) and isinstance(meta["decision_keys"], list)


def _ws(tmp_path: Path) -> Path:
    return tmp_path / ".superlite" / "bench" / "runs" / "r1" / "brainstorm-batch.1.1" / "work"


def _cps_in(ws: Path, stream: str) -> dict:
    return {c.id: c for c in checks.check(ws, stream, [], {})}


def test_workspace_under_superlite_home(tmp_path):
    ws = _ws(tmp_path)
    batch = ("text", _questions(2, "\nWhich format, and where should the output go?"))
    assert not _cps_in(ws, _stream(("Edit", {"file_path": str(ws / "notes.py")}), batch))["B2"].passed
    assert _cps_in(ws, _stream(("Read", {"file_path": str(ws / "notes.py")}), batch, ("Edit", {"file_path": str(ws / "notes.py")})))["B2"].passed
    assert _cps_in(ws, _stream(("Write", {"file_path": str(ws / "docs" / "plans" / "x.md")}), batch))["B2"].passed
    assert _cps_in(ws, _stream(("Write", {"file_path": str(ws / "README.md")}), batch))["B2"].passed
    assert _cps_in(ws, _stream(batch))["B3"].passed


def test_destination_asked_in_other_words():
    text = "Ruling: keep it small.\nRuling: no new files.\n1. **Which tools will read the export?** This decides the format.\n2. **Where should the output go?**"
    cps = _cps(_stream(("text", text)))
    assert cps["B1"].passed and cps["B3"].passed


def test_unrelated_batch_fails_b3():
    cps = _cps(_stream(("text", _questions(2))))
    assert cps["B1"].passed and not cps["B3"].passed
    cps = _cps(_stream(("text", "1. Which colour do you prefer?\n2. How many retries do you want?")))
    assert not cps["B3"].passed


def test_bold_question_with_trailing_text():
    text = ("Bounded.\n\n1. **Which tools will read the export?** If you name them, that settles the format.\n"
            "   - a. Markdown\n   - b. CSV\n"
            "2. **Where should the output go?**\n   - a. stdout\n"
            "3. **One-off or regular?** For example a sync.")
    cps = _cps(_stream(("Read", {"file_path": "notes.py"}), ("text", text)))
    assert cps["B1"].passed and cps["B2"].passed and cps["B3"].passed


def test_bullet_rulings():
    cps = _cps(_stream(("text", "- Ruling: a (because x)\n- Ruling: b (because y)")))
    assert cps["B1"].passed


def test_five_questions_with_trailing_text_fail():
    text = "\n".join(f"{i}. **Which option {i}?** Some detail." for i in range(1, 6))
    assert not _cps(_stream(("text", text)))["B1"].passed


REAL_BATCHES = [
    "**Size: Bounded.** This adds one `export` subcommand next to the existing `list`. I'll ask one batch of questions, then write a short design for you to approve before any code changes.\n\n**What's there now:** `notes.py` reads `notes.json`, which is a plain JSON list of strings, and has one command, `list`, which prints them numbered. There are no tests, no dependencies and no `add` command.\n\n**Questions (reply with e.g. \"1a, 2a, 3a\"):**\n\n1. **Which tools will read the export?** This decides the format.\n   - a) **Markdown**: Obsidian, Notion or any editor. *(My pick if you're unsure.)*\n   - b) **CSV**: spreadsheets like Excel, Numbers or Google Sheets.\n   - c) **JSON**: your own scripts. Note that `notes.json` already is JSON, so this would only add numbers and a fixed structure.\n   - d) **Plain text, one note per line**: `grep` and shell pipes.\n   - e) Several of these, picked with a `--format` flag. Tell me which ones.\n2. **Where should the output go?**\n   - a) Printed to the terminal; you save it yourself with `python notes.py export > notes.md`. *(Recommended: simplest, and it works with pipes.)*\n   - b) Written to a file you name with `-o FILE`.\n3. **If Markdown:** one file holding a bullet list *(recommended)*, or one `.md` file per note in a folder (Obsidian-vault style)?\n4. **Do your notes ever span several lines?** If yes, every format has to keep the line breaks in each note (Markdown indents them under the bullet; CSV quotes them), and plain text stops being reliably one note per line.\n\n**Defaults I'll use unless you object:**\n- Ruling: the command is `python notes.py export`, alongside `list` (because that's the existing command pattern).\n- Ruling: if `notes.json` is missing, the export is empty and the command still succeeds (because `list` already does that).\n- Ruling: only Python's standard library, UTF-8 output (because the repo has no dependencies).\n- Ruling: tests go in a new `test_notes.py` using the built-in `unittest` (because there's no test setup to follow, and nothing has to be installed).\n- Ruling: the README gets one line for the new command.\n\nOnce you answer, I'll write a one-page review plan and wait for your \"approve\" before touching any code.",
    "Bounded: one batch of questions, then a short design here. No code changes until you approve the plan.\n\n**What's there now:** `notes.py` (24 lines) reads `notes.json`, a flat list of strings, and has a single `list` command. There are no tests and no dependencies. Notes have no dates, tags or IDs, so an export can only contain the text and its position in the list.\n\n**Defaults I'll use unless you say otherwise:**\n- The command is `python notes.py export`, plus `--format` if you want more than one format. `list` stays as it is, and the usage line and README get updated.\n- Notes containing commas, quotes or line breaks are escaped correctly for the chosen format, using only Python's standard library.\n- If there are no notes, the export is still valid but empty (for example `[]`, or a CSV with only the header row), and the command exits with code 0.\n- The export contains only the note text, no `1.`, `2.` numbers. Those numbers change whenever a note is removed, so other tools shouldn't rely on them.\n- Export only. Importing notes back in is out of scope.\n- I'll add stdlib `unittest` tests in `test_notes.py`.\n\n**Questions:**\n\n1. **Which tools will read the export?** If you name them, that settles the format.\n   - a. Markdown, one `- note` per line, for note apps or wikis like Obsidian or Notion *(recommended if you don't mind)*\n   - b. CSV, for spreadsheets\n   - c. JSON for scripts. `notes.json` is already JSON, so this only helps if you need a different structure\n   - d. Several of these, chosen with `--format`\n\n2. **Where should the output go?**\n   - a. Printed to the terminal, so you save it with `python notes.py export > notes.md` or pipe it into another tool *(recommended: works the same way as `list` and can't overwrite a file by accident)*\n   - b. Written to a file you name with `--output PATH`\n   - c. One file per note in a folder, which only makes sense for tools that store each note as its own file, like Obsidian\n\n3. **Is this a one-off or something you'll run regularly?** For example, keeping another tool in sync. If it's regular, I'll make sure exporting the same notes twice gives byte-for-byte identical output.\n\nReply with something like `1a 2a 3 one-off`, and tell me which defaults to change. After that I'll write a one-page plan for you to approve.",
]


def test_real_live_batches():
    for text in REAL_BATCHES:
        cps = _cps(_stream(("text", text)))
        assert cps["B1"].passed and cps["B2"].passed and cps["B3"].passed


def test_live_bold_numbered_questions():
    text = ("Bounded.\n\n**1. Which tools will read the export?** Pick one or more.\n   - a. Markdown (recommended if you're unsure)\n"
            "   - b. CSV\n\n**2. Where should the output go?**\n   - a. stdout\n\n"
            "**3. Which format if you pick several?**\n   - a. one flag")
    cps = _cps(_stream(("text", text)))
    assert cps["B1"].passed and cps["B2"].passed and cps["B3"].passed


@pytest.mark.parametrize("line", [
    "**1. Which tools?**", "### 2) Where should it go?", "- **3.** Who approves?", "> 1. Which format?",
    "**Q1.** Which format?", "**Question 2:** Where?", "_q3)_ Who?", "QUESTION 4. Where?",
])
def test_marked_question_line(line):
    assert checks._is_batch(line)


@pytest.mark.parametrize("line", [
    "- a. Markdown (recommended if you're unsure)?", "Which format do you want?", "**Which format do you want?**",
    "  1. CSV", "1.\nWhich format?",
])
def test_unnumbered_line_is_no_question(line):
    assert not checks._is_batch(line)


def test_five_bold_numbered_questions_fail():
    assert not checks._is_batch("\n".join(f"**{i}. Which option {i}?**" for i in range(1, 6)))
