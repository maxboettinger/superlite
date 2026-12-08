from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PIN_BULLET = (
    "- Pin: in a packet with section 0d (a refactor), each `changed after the pin`, `missing`, "
    "`no pin point` or `pin check failed` line is a finding (tier 2: put the pin file back and adapt "
    "the code, or the coordinator records `Ruling: pin <file> - <why>`); cite the pin file's line, or "
    "for `missing` and `pin check failed` the `**Pin:**` line of the plan or design. Judge each "
    "`changed, ruled:` line from its reason; the fast path does not apply while section 0d lists "
    "anything but `unchanged`."
)
GATES_ROW = (
    "| **A refactor keeps its pin** | A plan with `**Pin:**`: every task that changes source depends on "
    "the pin task, and the review packet lists each pin file as unchanged, changed after the pin, ruled "
    "or missing; a change without a `Ruling: pin <file> - <why>` line is a final-review finding | "
    "lint `PIN:`, packet section 0d |"
)


def _lines(rel):
    return (ROOT / rel).read_text(encoding="utf-8").splitlines()


def _row(rel, prefix):
    rows = [line for line in _lines(rel) if line.startswith(prefix)]
    assert len(rows) == 1, (rel, prefix, len(rows))
    return rows[0]


def test_final_reviewer_pin_rule():
    lines = _lines("agents/final-reviewer.md")
    i = next(n for n, line in enumerate(lines) if line.startswith("- Fast path:"))
    for word in ("`FAST PATH`", "inline", "`Full review`", "`Checked:`"):
        assert word in lines[i], word
    assert lines[i + 1] == PIN_BULLET
    for status in ("`changed after the pin`", "`missing`", "`no pin point`", "`pin check failed`"):
        assert status in lines[i + 1]


def test_gates_row():
    row = _row("docs/gates.md", "| **A refactor keeps its pin** |")
    assert row == GATES_ROW
    assert "`PIN:`" in row and "section 0d" in row


def test_refactor_inline_pin_commit():
    text = (ROOT / "commands/refactor.md").read_text(encoding="utf-8")
    assert "An inline build commits the pin before the first source edit." in text


def test_tools_rows():
    lint = _row("docs/tools.md", "| plan_tools lint PIN (#1514) |")
    assert "`PIN:`" in lint and "`**Pin:**`" in lint
    assert "edges dispatch may skip" in lint
    packet = _row("docs/tools.md", "| plan_tools packet Pin section (#1514) |")
    for phrase in ("`sl pt_review packet`", "## 0d. Pin", "`pin: F file(s), K open, R ruled`",
                   "REVIEW REQUIRED (pin changed)", "`changed after the pin (+A -D)`",
                   "`## 1. Open incidents`", "ruled", "FAST PATH withdrawn"):
        assert phrase in packet, phrase
