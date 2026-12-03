"""#568, #1477: worker agent files format only when the project names a format command, only their own lines, never the whole tree."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENTS = ROOT / "agents"
sys.path.insert(0, str(ROOT / "skills/subagent-driven-development/scripts"))
import findings  # noqa: E402

FORMAT = ("- Formatting: only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts), and then only the lines "
          "you changed: pass it only the paths of the files you changed, never run it over the whole tree, and leave a file unformatted "
          "when it would reformat lines you did not touch (preview with its check or diff mode); a format command that takes no paths is "
          "the coordinator's, once at the final-review gate. A project that names no format command: run no formatter at all, not even "
          "one you pick yourself (B416: a fixer ran a formatter over a whole 3,006-line file outside its fix).")
OLD = "- Format only the files you changed"
EDIT = "- Edit only the files you own."
FIX = "- Fix only the listed findings. No refactors. Touch no file outside the findings, except the test file for the regression test."
SCOPE = "- Out of scope: change only the files in scope"
ANCHORS = {
    "implementer.md": EDIT,
    "implementer-haiku.md": EDIT,
    "fixer-sonnet.md": FIX,
    "fixer-sonnet-high.md": FIX,
    "fixer-opus.md": FIX,
    "package-reviewer.md": SCOPE,
}


def test_every_worker_formats_only_its_own_files():
    for name, anchor in ANCHORS.items():
        lines = (AGENTS / name).read_text(encoding="utf-8").split("\n")
        assert lines.count(FORMAT) == 1, name
        at = lines.index(FORMAT)
        assert lines[at - 1].startswith(anchor), name


def test_no_worker_keeps_the_old_line():
    for name in ANCHORS:
        text = (AGENTS / name).read_text(encoding="utf-8")
        assert not any(ln.startswith(OLD) for ln in text.split("\n")), name
        assert "formats once at freeze" not in text, name


def test_format_rule_is_conditional():
    for s in ("only when the project names a format command", "only the lines you changed",
              "pass it only the paths of the files you changed", "never run it over the whole tree",
              "a format command that takes no paths is the coordinator's, once at the final-review gate",
              "A project that names no format command: run no formatter at all", "not even one you pick yourself", "B416"):
        assert s in FORMAT, s


def test_format_line_matches_the_fixer_brief_rule():
    for s in ("only when the project names a format command (its AGENTS.md, CLAUDE.md or scripts)",
              "never run it over the whole tree",
              "(preview with its check or diff mode); a format command that takes no paths is the coordinator's, once at the "
              "final-review gate. A project that names no format command: run no formatter at all, not even one you pick yourself "
              "(B416: a fixer ran a formatter over a whole 3,006-line file outside its fix)."):
        assert s in FORMAT, s
        assert s in findings.FORMAT_RULE, s
