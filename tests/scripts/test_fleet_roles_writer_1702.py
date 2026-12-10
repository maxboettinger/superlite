"""A writer brief that asks its worker to run a command warns at brief check, spawn and send; the writer reads the command for its limits (#1702)."""
import sys

import pytest
from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import fleet_roles as fr  # noqa: E402
from helpers.fleet import world  # noqa: E402,F401
from helpers.fleet import fleet_io_world as io_world  # noqa: E402,F401

HEAD = "warning: the brief asks for commands a writer cannot run: "
TAIL = ("; a writer has no shell, so write the limits any check among them enforces (such as a line length or a banned word) "
        "into the brief, and run that check yourself on its Output file after it reports (#1702)")


@pytest.fixture(autouse=True)
def no_path(monkeypatch):
    monkeypatch.setattr(fr.shutil, "which", lambda n, *a, **k: None)


def warn(text, sd=None):
    return [w for w in fr.brief_warnings(text, "writer", False, sd=sd) if "(#1702)" in w]


@pytest.mark.parametrize("text,cmds", [
    ("Fix the sentence in tools/pool.md; it must pass `scripts/lint-notes tools/pool.md`.", ["scripts/lint-notes tools/pool.md"]),
    ("Run `scripts/lint-notes tools/pool.md` and `markdownlint tools/pool.md` on the result.",
     ["scripts/lint-notes tools/pool.md", "markdownlint tools/pool.md"]),
    ("Lint it with `scripts/lint-notes`.", ["scripts/lint-notes"]),
    ("Make it pass `scripts/lint-notes`, then run `git diff`.", ["scripts/lint-notes", "git diff"]),
    ("Then run tests/scripts/check.sh on the file.", ["tests/scripts/check.sh"]),
    ("Run pytest -q tests/a.py.", ["pytest -q tests/a.py"]),
    ("Run `scripts/lint-notes` twice: run `scripts/lint-notes`.", ["scripts/lint-notes"]),
    ("Write this line: `sl run_tests --full` runs the unit layer.", []),
    ("The doc quotes `python3 tools/x.py --dry-run` as an example.", []),
    ("Add the example with python3 tools/x.py to the note.", []),
    ("```bash\nscripts/lint-notes x.md\n```\nCopy the block above into the note.", []),
    ("~~~\nrun `scripts/lint-notes`\n~~~", []),
    ("Do not run `git commit`; never run scripts/x.sh.", []),
    ("Read `docs/fleet.md` and `fleet_roles.py:353`.", []),
    ("Run `--help`.", []),
    ("an `unclosed span and run", []),
    ("It must pass `lint x`.\r\nRun `git diff`.\r\n", ["lint x", "git diff"]),
])
def test_writer_commands(text, cmds):
    assert fr.writer_commands(text) == cmds


def test_warning_text():
    assert warn("It must pass `scripts/lint-notes tools/pool.md`; run `git diff` after.") == [
        HEAD + "`scripts/lint-notes tools/pool.md`, `git diff`" + TAIL]


def test_warning_caps_at_five():
    got = warn(" ".join("Run `lint-%d x`." % i for i in range(7)))
    assert len(got) == 1 and got[0].count("`lint-") == 5 and "`lint-4 x`, and 2 more;" in got[0]


def test_no_warning_without_a_command():
    assert warn("Output: /tmp/x.md\nWrite one sentence about the pool; quote `sl fleet status` in it.") == []


@pytest.mark.parametrize("role", ["implementer", "research", "checker", "fixer", "package-reviewer", "final-reviewer"])
def test_other_roles_get_no_writer_warning(role):
    assert [w for w in fr.brief_warnings("Lint it with `scripts/lint-notes`.", role, True) if "(#1702)" in w] == []


def test_copied_standing_note_and_worker_rules_are_skipped(tmp_path):
    import backlog_brief as bb
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    rule = "Simulators: run `xcrun simctl erase <udid>` first; copy this sentence into every worker brief."
    (sd / "briefs" / "lead.md").write_text(
        "\n".join(["# Lead", bb.NOTE_HEAD, "    Run `python3 scripts/test_layers.py run unit` for the unit layer.", rule, ""]))
    brief = "\n".join(["Run `python3 scripts/test_layers.py run unit` for the unit layer.", rule, "It must pass `scripts/lint-notes`."])
    assert "`python3 scripts/test_layers.py run unit`" in warn(brief)[0]
    got = warn(brief, sd=sd)
    assert len(got) == 1 and "`scripts/lint-notes`" in got[0] and "python3" not in got[0] and "xcrun" not in got[0]


@pytest.mark.parametrize("text,cmds", [
    ("Run scripts/lint-notes tools/pool.md.", ["scripts/lint-notes tools/pool.md"]),
    ("Then execute ./lint --strict on the note.", ["./lint --strict"]),
    ("Invoke tools/check-notes <file> after the edit.", ["tools/check-notes <file>"]),
    ("Then run tests/scripts/check.sh on the file.", ["tests/scripts/check.sh"]),
    ("Run docs/fleet.md through the review.", []),
    ("Do not run scripts/lint-notes on other files.", []),
    ("Do not lint it with `scripts/lint-notes`.", []),
    ("Never run the command `scripts/lint-notes x.md`.", []),
    ("Write this line in a fence:\n```\nRun `sl run_tests --full` before shipping.\n```", []),
])
def test_writer_commands_plan_pass(text, cmds):
    assert fr.writer_commands(text) == cmds


@pytest.mark.parametrize("text,cmds", [
    ("Run scripts/lint-notes `x` docs/a.md afterwards.", ["scripts/lint-notes"]),
    ("Run scripts/lint-notes tools/pool.md.\r\nRun ./lint.\r\n", ["scripts/lint-notes tools/pool.md", "./lint"]),
])
def test_writer_path_step_next_to_span_and_crlf(text, cmds):
    assert fr.writer_commands(text) == cmds


@pytest.mark.parametrize("text,cmds", [
    ("Run `markdownlint` docs/notes on the result.", ["markdownlint"]),
    ("Run `ruff check` scripts/lint-notes next.", ["ruff check"]),
])
def test_path_after_a_code_span_is_no_run_step(text, cmds):
    assert fr.writer_commands(text) == cmds


@pytest.mark.parametrize("text,cmds", [
    ("Run `scripts/lint-notes` with `tools/pool.md`.", ["scripts/lint-notes"]),
    ("Run `scripts/lint-notes` with `x.json`.", ["scripts/lint-notes"]),
    ("Run `scripts/lint-notes` with `strict`.", ["scripts/lint-notes"]),
    ("Lint `docs/a.md` with `scripts/lint-notes`.", ["scripts/lint-notes"]),
    ("Run `tools/pool.md` through `scripts/lint-notes`.", ["scripts/lint-notes"]),
    ("Run `python3.11 tools/x.py` with `tools/pool.md`.", ["python3.11 tools/x.py"]),
    ("Do not run `foo` but run `bar`.", ["bar"]),
    ("Don't run `foo`, but then run `bar` and `baz`.", ["bar", "baz"]),
    ("Do not run `foo` but `bar`.", []),
    ("Run `markdownlint` scripts/lint.py.", ["markdownlint"]),
    ("Run `markdownlint` pytest.", ["markdownlint"]),
    ("Run `markdownlint` tests.", ["markdownlint"]),
    ("Run pytest/check.sh --strict.", ["pytest/check.sh --strict"]),
    ("Run pytest -q tests/a.py; run python3 scripts/x.py.", ["pytest -q tests/a.py", "python3 scripts/x.py"]),
    ("Run python3 `scripts/x.py`.", ["python3 scripts/x.py"]),
])
def test_writer_commands_review_pass(text, cmds):
    assert fr.writer_commands(text) == cmds


def test_research_commands_unchanged_by_the_writer_fixes():
    assert fr.brief_commands("Run `markdownlint` scripts/lint.py.") == ["scripts/lint.py", "markdownlint"]
    assert fr.brief_commands("Run pytest/check.sh --strict.") == ["pytest"]


def test_rewrapped_standing_note_path_step_is_skipped(tmp_path):
    import backlog_brief as bb
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    (sd / "briefs" / "lead.md").write_text(
        "\n".join(["# Lead", bb.NOTE_HEAD, "    Before you finish,", "    run scripts/lint-notes on the note.", ""]))
    assert warn("Before you finish, run scripts/lint-notes on the note.", sd=sd) == []


def test_research_negation_unchanged():
    assert fr.brief_commands("Never run the command `pytest -q x`.") == ["pytest -q x"]


def test_writer_commands_is_linear():
    from test_research_bash_check_987 import _assert_linear
    _assert_linear(fr.writer_commands, lambda n: "It must pass `lint x`, run scripts/lint-notes a/b and read `a.py`. " * n + "\n", 10000)
    _assert_linear(fr.writer_commands, lambda n: "`" * n + " lint " + "``" * n + "\n", 5000)
    _assert_linear(fr.writer_commands, lambda n: "`" * n + "\n" + "\n" * n, 200000)  # a long unclosed fence, many short lines


def _writer_brief(sd, out):
    (sd / "briefs").mkdir(exist_ok=True)
    b = sd / "briefs" / "W1.md"
    b.write_text(f"Output: {out}\nFix one sentence; it must pass `scripts/lint-notes x.md`.\n")
    return b


def test_spawn_brief_warns_for_writer(world, capsys, monkeypatch):  # noqa: F811
    import fleet
    import fleet_io
    fleet.main(["on"])
    capsys.readouterr()
    sent = []
    monkeypatch.setattr(fleet, "_spawn", lambda *a, **k: {"id": "W1"})
    monkeypatch.setattr(fleet.ml, "gate", lambda *a, **k: None)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: sent.append(a))
    b = _writer_brief(world.sd, world.sd / "briefs" / "W1-out.md")
    assert fleet.main(["spawn", "--brief", str(b), "--role", "writer", "--plan", str(world.sd)]) == 0
    assert HEAD + "`scripts/lint-notes x.md`" + TAIL in capsys.readouterr().err
    assert len(sent) == 1


def test_send_brief_warns_for_writer(io_world, capsys):
    from helpers.fleet import io
    from test_fleet_send_brief_outside_1024 import setw
    out = io_world.proj.resolve() / ".superlite" / "briefs" / "W1-out.md"
    setw(io_world, "W1", role="writer", argv=["claude", *fr.launch("writer", None, {}, output=str(out))["argv"]])
    b = _writer_brief(io_world.sd, out)
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    assert HEAD + "`scripts/lint-notes x.md`" + TAIL in capsys.readouterr().err


def test_brief_check_cli_warns_for_writer(world, capsys):  # noqa: F811
    import fleet
    b = world.sd / "briefs" / "W1.md"
    b.parent.mkdir(exist_ok=True)
    b.write_text(f"Output: {world.sd}/briefs/W1-out.md\nFix one sentence; it must pass `scripts/lint-notes x.md`.\n")
    assert fleet.main(["brief", "check", str(b), "--role", "writer", "--plan", str(world.sd)]) == 0
    assert HEAD + "`scripts/lint-notes x.md`" + TAIL in capsys.readouterr().err


def test_writer_agent_reads_the_named_command():
    text = (fr.AGENTS / "writer.md").read_text(encoding="utf-8")
    assert "(#1702)" in text and "Read or Grep" in text


def test_docs_fleet_names_writer_commands():
    from pathlib import Path
    doc = (Path(fr.__file__).resolve().parents[3] / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "Writer commands (#1702)" in doc and "warning: the brief asks for commands a writer cannot run" in doc
