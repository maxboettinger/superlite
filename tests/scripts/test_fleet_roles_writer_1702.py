"""A writer brief that asks its worker to run a command warns at brief check, spawn and send; the writer reads the command for its limits (#1702)."""
import sys

import pytest
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import fleet_roles as fr  # noqa: E402
from test_fleet import world  # noqa: E402,F401

HEAD = "warning: the brief asks for commands a writer cannot run: "
TAIL = ("; a writer has no shell, so write the limits each one checks (such as a line length or a banned word) into the brief, "
        "and run them yourself on its Output file after it reports (#1702)")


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


def test_writer_commands_is_linear():
    import time
    text = "`" * 10000 + " lint " + "``" * 5000 + "\n" + "It must pass `lint x` and read `a.py`. " * 20000
    t0 = time.perf_counter()
    fr.writer_commands(text)
    assert time.perf_counter() - t0 < 2.0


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
