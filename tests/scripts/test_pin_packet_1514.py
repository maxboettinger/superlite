"""#1514: the review packet's Pin section lists each pin file as unchanged, changed after the pin, ruled or missing."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import plan_tools  # noqa: E402
import pt_review  # noqa: E402

HEAD = "## 0d. Pin"
PLAN = ("# Plan: reshape\n\n**Pin:** tests/test_a.py\n\n"
        "### T1 pin the behaviour\n**Owns:** {owns}\n**Tests:** fast\n\n"
        "### T2 reshape\n**Owns:** src/a.py\n**Tests:** fast\n")


def env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", env=env())
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo: Path, msg: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", msg)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "T")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "commit.gpgsign", "false")
    (tmp_path / ".gitignore").write_text(".superlite/\nplan.md\ndesign.md\npacket*.md\ncustom/\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert 1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("X = 1\n", encoding="utf-8")
    base = commit(tmp_path, "base")
    (tmp_path / ".superlite").mkdir()
    ledger(tmp_path).write_text(f"# Ledger\n- start {base}\n", encoding="utf-8")
    (tmp_path / ".superlite" / "base.txt").write_text(base, encoding="utf-8")
    return tmp_path


def base_of(repo: Path) -> str:
    return (repo / ".superlite" / "base.txt").read_text(encoding="utf-8")


def ledger(repo: Path) -> Path:
    return repo / ".superlite" / "progress.md"


def write_plan(repo: Path, owns: str = "tests/test_a.py") -> Path:
    p = repo / "plan.md"
    p.write_text(PLAN.format(owns=owns), encoding="utf-8")
    return p


def pin_commit(repo: Path) -> str:
    """The pin task T1 edits tests/test_a.py and commits; the ledger records it as commit_task does."""
    (repo / "tests" / "test_a.py").write_text("def test_a():\n    assert 1 == 1\n", encoding="utf-8")
    sha = commit(repo, "pin")
    with ledger(repo).open("a", encoding="utf-8") as f:
        f.write(f"- commit T1 {sha[:10]} pin\n")
    return sha


def section(repo: Path, plan: Path, base: str | None = None) -> plan_tools.PinReport:
    return plan_tools.pin_section(plan, repo, base, ledger(repo))


def append_line(repo: Path, rel: str = "tests/test_a.py") -> None:
    with (repo / rel).open("a", encoding="utf-8") as f:
        f.write("    assert 2\n")


@pytest.fixture()
def pinned(repo: Path) -> tuple[Path, Path, str]:
    plan = write_plan(repo)
    sha = pin_commit(repo)
    return repo, plan, sha


def test_no_pin_header_gives_an_empty_report(repo):
    plan = repo / "plan.md"
    plan.write_text("# Plan\n\n### T1 x\n**Owns:** src/a.py\n", encoding="utf-8")
    assert section(repo, plan) == plan_tools.PinReport([], 0, 0)


def test_unchanged(pinned):
    repo, plan, sha = pinned
    r = section(repo, plan)
    assert r.lines[0].startswith(HEAD) and r.lines[-1] == ""
    assert f"Pin point: T1 {sha[:10]}" in r.lines
    assert "- tests/test_a.py: unchanged" in r.lines
    assert (r.open, r.ruled) == (0, 0)


def test_changed_after_pin(pinned):
    repo, plan, _ = pinned
    append_line(repo)
    r = section(repo, plan)
    assert "- tests/test_a.py: changed after the pin (+1 -0)" in r.lines
    assert r.open == 1


def test_changed_ruled(pinned):
    repo, plan, _ = pinned
    append_line(repo)
    with ledger(repo).open("a", encoding="utf-8") as f:
        f.write("- Ruling: pin tests/test_a.py - the reshape renames Store to Repo\n")
    r = section(repo, plan)
    assert "- tests/test_a.py: changed, ruled: the reshape renames Store to Repo" in r.lines
    assert (r.open, r.ruled) == (0, 1)


def test_missing(pinned):
    repo, plan, _ = pinned
    (repo / "tests" / "test_a.py").unlink()
    r = section(repo, plan)
    assert "- tests/test_a.py: missing" in r.lines
    assert r.open == 1


def test_shadow_checkpoint_untracked(pinned):
    repo, plan, _ = pinned
    git(repo, "rm", "-q", "--cached", "tests/test_a.py")
    assert (repo / "tests" / "test_a.py").exists()
    assert "- tests/test_a.py: unchanged" in section(repo, plan).lines
    append_line(repo)
    assert "- tests/test_a.py: changed after the pin (+1 -0)" in section(repo, plan).lines


def test_directory_owner(repo):
    plan = write_plan(repo, owns="tests/")
    sha = pin_commit(repo)
    assert f"Pin point: T1 {sha[:10]}" in section(repo, plan).lines


def test_no_pin_task_uses_base(repo):
    base = base_of(repo)
    plan = write_plan(repo, owns="tests/test_other.py")
    r = section(repo, plan, base)
    assert f"Pin point: base {base[:10]}" in r.lines
    assert "- tests/test_a.py: unchanged" in r.lines
    assert r.open == 0


def test_no_pin_task_falls_back_to_the_start_line(repo):
    base = base_of(repo)
    plan = write_plan(repo, owns="tests/test_other.py")
    assert f"Pin point: base {base[:10]}" in section(repo, plan, None).lines


def new_pin(repo: Path, *, with_source: bool) -> tuple[Path, str]:
    spec = repo / "design.md"
    spec.write_text("**Pin:** tests/test_new.py\n\n# Design\n\n## Understanding\nreshape\n", encoding="utf-8")
    (repo / "tests" / "test_new.py").write_text("def test_new():\n    assert 1\n", encoding="utf-8")
    if with_source:
        (repo / "src" / "a.py").write_text("X = 2\n", encoding="utf-8")
    return spec, commit(repo, "new pin")


def test_new_file_pinned_at_its_commit(repo):
    base = base_of(repo)
    spec, sha = new_pin(repo, with_source=False)
    r = section(repo, spec, base)
    assert f"- tests/test_new.py: unchanged (pinned at {sha[:10]}, the commit that added it)" in r.lines
    assert r.open == 0


def test_new_pin_with_source_change(repo):
    base = base_of(repo)
    spec, sha = new_pin(repo, with_source=True)
    r = section(repo, spec, base)
    assert f"- tests/test_new.py: no pin point (source changed with or before the pin in {sha[:10]})" in r.lines
    assert r.open == 1


def test_new_pin_after_docs_only_commit_ruled(repo):
    base = base_of(repo)
    (repo / "NOTES.md").write_text("notes\n", encoding="utf-8")
    commit(repo, "docs only")
    spec, sha = new_pin(repo, with_source=False)
    why = "the docs commit is no source change"
    with ledger(repo).open("a", encoding="utf-8") as f:
        f.write(f"- Ruling: pin tests/test_new.py - {why}\n")
    r = section(repo, spec, base)
    assert f"- tests/test_new.py: no pin point (source changed with or before the pin in {sha[:10]}), ruled: {why}" in r.lines
    assert (r.open, r.ruled) == (0, 1)


def test_missing_ruled(pinned):
    repo, plan, _ = pinned
    (repo / "tests" / "test_a.py").unlink()
    with ledger(repo).open("a", encoding="utf-8") as f:
        f.write("- Ruling: pin tests/test_a.py - the test moved to tests/test_b.py\n")
    r = section(repo, plan)
    assert "- tests/test_a.py: missing, ruled: the test moved to tests/test_b.py" in r.lines
    assert (r.open, r.ruled) == (0, 1)


def test_no_pin_point(repo):
    plan = write_plan(repo)
    r = section(repo, plan)
    assert "- tests/test_a.py: no pin point (T1 has no commit in the ledger)" in r.lines
    assert r.open == 1


def test_two_owners(repo):
    plan = repo / "plan.md"
    plan.write_text("# P\n\n**Pin:** tests/test_a.py, tests/test_b.py\n\n### T1 a\n**Owns:** tests/test_a.py\n\n"
                    "### T2 b\n**Owns:** tests/test_b.py\n", encoding="utf-8")
    r = section(repo, plan)
    assert "- tests/test_a.py: no pin point (owned by T1, T2)" in r.lines
    assert r.open == 2


def test_bad_pin_point_gives_one_failed_line(repo):
    plan = write_plan(repo)
    with ledger(repo).open("a", encoding="utf-8") as f:
        f.write("- commit T1 deadbeefde pin\n")
    r = section(repo, plan)
    failed = [ln for ln in r.lines if ln.startswith("- ")]
    assert len(failed) == 1 and failed[0].startswith("- pin check failed: ")
    assert r.open == 1


def fake_packet(title: str, status: str) -> str:
    return "\n".join([
        f"# Review packet: {title}",
        "plan: plan.md",
        "This packet has 9 lines and ends with `End of packet (9 lines)`; when one Read stops early, Read on.",
        status,
        "",
        "## 1. Open incidents",
        "- none",
        "",
        "End of packet (9 lines)",
    ]) + "\n"


REPORT = ["## 0d. Pin (tests)", "- tests/test_a.py: changed after the pin (+1 -0)", ""]


def test_splice_fast_path():
    text = fake_packet("FAST PATH", "Nothing is open: no open incidents. Reply with a short APPROVED.")
    out = plan_tools.splice_pin(text, plan_tools.PinReport(REPORT, 1, 0)).split("\n")
    assert out[0] == "# Review packet: REVIEW REQUIRED (pin changed)"
    assert ("Open items: 1 pin file(s) changed after the pin, missing or without a pin point; 0 ruled (section 0d)."
            in out)
    assert not any(ln.startswith("Nothing is open:") for ln in out)
    i = out.index("## 1. Open incidents")
    assert out[i - 3:i] == REPORT
    assert out[2].startswith("This packet has 12 lines and ends with `End of packet (12 lines)`")
    assert out[-2] == "End of packet (12 lines)" and len(out) - 1 == 12
    ruled = plan_tools.splice_pin(text, plan_tools.PinReport(REPORT, 0, 1)).split("\n")
    assert ruled[0] == "# Review packet: REVIEW REQUIRED (pin changed)"
    assert ("Open items: 0 pin file(s) changed after the pin, missing or without a pin point; 1 ruled (section 0d)."
            in ruled)
    calm = plan_tools.splice_pin(text, plan_tools.PinReport(REPORT, 0, 0)).split("\n")
    assert calm[0] == "# Review packet: FAST PATH"
    assert calm[3].startswith("Nothing is open:")
    assert "This packet has 12 lines" in calm[2] and calm[-2] == "End of packet (12 lines)"


def test_splice_empty_report_is_identity():
    text = fake_packet("FAST PATH", "Nothing is open: x")
    assert plan_tools.splice_pin(text, plan_tools.PinReport([], 0, 0)) == text


def test_splice_open_items_line():
    text = fake_packet("REVIEW REQUIRED", "Open items: 2 (incidents 2, probe failures 0). Excerpts are +-12 lines.")
    out = plan_tools.splice_pin(text, plan_tools.PinReport(REPORT, 1, 0)).split("\n")
    assert out[0] == "# Review packet: REVIEW REQUIRED"
    assert out[3].startswith("Open items: 2 (") and out[3].endswith(" Pin: 1 open, 0 ruled (section 0d).")


def test_splice_cut_diff_line_gains_pin_clause():
    cut = ("Nothing is open, but section 8 cut the diff of changed code files: read each file the `Read in full` "
           "line above names, then review it; the fast path does not apply.")
    text = fake_packet("REVIEW REQUIRED (code diffs cut)", cut)
    out = plan_tools.splice_pin(text, plan_tools.PinReport(REPORT, 1, 0)).split("\n")
    assert out[0] == "# Review packet: REVIEW REQUIRED (code diffs cut)"
    assert out[3] == cut + " Pin: 1 open, 0 ruled (section 0d)."
    ruled = plan_tools.splice_pin(text, plan_tools.PinReport(REPORT, 0, 1)).split("\n")
    assert ruled[3] == cut + " Pin: 0 open, 1 ruled (section 0d)."
    calm = plan_tools.splice_pin(text, plan_tools.PinReport(REPORT, 0, 0)).split("\n")
    assert calm[0] == "# Review packet: REVIEW REQUIRED (code diffs cut)" and calm[3] == cut


def test_splice_counts_only_head_and_end():
    text = fake_packet("REVIEW REQUIRED", "Open items: 1 (x).").replace("- none", "- excerpt: End of packet (5 lines)")
    out = plan_tools.splice_pin(text, plan_tools.PinReport(REPORT, 0, 0))
    assert "- excerpt: End of packet (5 lines)" in out
    assert out.endswith("End of packet (12 lines)\n")


def packet_args(repo: Path, plan: Path, out: Path, flag: str = "--out") -> list[str]:
    return ["packet", "--plan", str(plan), "--root", str(repo), "--base", base_of(repo), flag, str(out),
            "--wait-timeout", "1"]


def test_packet_command(pinned, capsys):
    repo, plan, _ = pinned
    out = repo / "packet.md"
    assert plan_tools.main(packet_args(repo, plan, out)) == 0
    text = out.read_text(encoding="utf-8")
    assert HEAD in text
    assert capsys.readouterr().out.strip().splitlines()[-1] == "pin: 1 file(s), 0 open, 0 ruled"
    n = len(text.splitlines())
    assert f"This packet has {n} lines" in text and text.endswith(f"End of packet ({n} lines)\n")

    append_line(repo)
    assert plan_tools.main(packet_args(repo, plan, out)) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last.startswith("pin: 1 file(s), 1 open, 0 ruled")
    text = out.read_text(encoding="utf-8")
    flipped = text.startswith("# Review packet: REVIEW REQUIRED (pin changed)")
    assert (flipped and last.endswith("; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)")) or (
        "Pin: 1 open" in text.split("\n## ", 1)[0])
    n = len(text.splitlines())
    assert f"This packet has {n} lines" in text and text.endswith(f"End of packet ({n} lines)\n")

    plan.write_text(plan.read_text(encoding="utf-8").replace("**Pin:** tests/test_a.py\n", ""), encoding="utf-8")
    assert plan_tools.main(packet_args(repo, plan, out)) == 0
    ours = out.read_text(encoding="utf-8")
    assert "pin:" not in capsys.readouterr().out
    plain = repo / "packet-plain.md"
    assert pt_review.main(packet_args(repo, plan, plain)) == 0
    assert ours == plain.read_text(encoding="utf-8")


def test_packet_abbreviated_out(pinned):
    repo, plan, _ = pinned
    custom = repo / "custom" / "p.md"
    assert plan_tools.main(packet_args(repo, plan, custom, flag="--ou")) == 0
    assert HEAD in custom.read_text(encoding="utf-8")
