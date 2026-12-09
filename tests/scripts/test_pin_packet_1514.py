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


def fake_packet(title: str, status: str) -> list[str]:
    return [
        f"# Review packet: {title}",
        "plan: plan.md",
        "This packet has 9 lines and ends with `End of packet (9 lines)`; when one Read stops early, Read on.",
        status,
        "",
    ]


REPORT = ["## 0d. Pin (tests)", "- tests/test_a.py: changed after the pin (+1 -0)", ""]
OPEN_ONE = "Open items: 1 pin file(s) changed after the pin, missing or without a pin point; 0 ruled (section 0d)."


def test_pin_head_fast_path():
    parts = fake_packet("FAST PATH", "Nothing is open: no open incidents. Reply with a short APPROVED.")
    out = pt_review.pin_head(parts, plan_tools.PinReport(REPORT, 1, 0))
    assert out[0] == "# Review packet: REVIEW REQUIRED (pin changed)"
    assert OPEN_ONE in out
    assert not any(ln.startswith("Nothing is open:") for ln in out)
    ruled = pt_review.pin_head(parts, plan_tools.PinReport(REPORT, 0, 1))
    assert ruled[0] == "# Review packet: REVIEW REQUIRED (pin changed)"
    assert ("Open items: 0 pin file(s) changed after the pin, missing or without a pin point; 1 ruled (section 0d)."
            in ruled)
    calm = pt_review.pin_head(parts, plan_tools.PinReport(REPORT, 0, 0))
    assert calm[0] == "# Review packet: FAST PATH" and calm[3].startswith("Nothing is open:")


def test_pin_head_empty_report_is_identity():
    parts = fake_packet("FAST PATH", "Nothing is open: x")
    assert pt_review.pin_head(parts, plan_tools.PinReport([], 0, 0)) == parts


def test_pin_head_open_items_line():
    parts = fake_packet("REVIEW REQUIRED", "Open items: 2 (incidents 2, probe failures 0). Excerpts are +-12 lines.")
    out = pt_review.pin_head(parts, plan_tools.PinReport(REPORT, 1, 0))
    assert out[0] == "# Review packet: REVIEW REQUIRED"
    assert out[3].startswith("Open items: 2 (") and out[3].endswith(" Pin: 1 open, 0 ruled (section 0d).")


def test_pin_head_cut_diff_line_gains_pin_clause():
    cut = ("Nothing is open, but section 8 cut the diff of changed code files: read each file the `Read in full` "
           "line above names, then review it; the fast path does not apply.")
    parts = fake_packet("REVIEW REQUIRED (code diffs cut)", cut)
    out = pt_review.pin_head(parts, plan_tools.PinReport(REPORT, 1, 0))
    assert out[0] == "# Review packet: REVIEW REQUIRED (code diffs cut)"
    assert out[3] == cut + " Pin: 1 open, 0 ruled (section 0d)."
    ruled = pt_review.pin_head(parts, plan_tools.PinReport(REPORT, 0, 1))
    assert ruled[3] == cut + " Pin: 0 open, 1 ruled (section 0d)."
    calm = pt_review.pin_head(parts, plan_tools.PinReport(REPORT, 0, 0))
    assert calm[0] == "# Review packet: REVIEW REQUIRED (code diffs cut)" and calm[3] == cut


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


def pin_block(lines: list[str]) -> list[str]:
    at = next(i for i, x in enumerate(lines) if x.startswith("## 0d. Pin"))
    return lines[at:next(i for i, x in enumerate(lines) if x.startswith("## 1. Open incidents"))]


def test_direct_pt_review_packet_has_pin_section(pinned, capsys):
    repo, plan, _ = pinned
    append_line(repo)
    out = repo / "packet.md"
    assert pt_review.main(packet_args(repo, plan, out)) == 0
    text = out.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert sum(x.startswith("## 0d. Pin") for x in lines) == 1
    assert pin_block(lines)[-1] == ""
    assert lines[0] == "# Review packet: REVIEW REQUIRED (pin changed)"
    assert capsys.readouterr().out.strip().splitlines()[-1] == (
        "pin: 1 file(s), 1 open, 0 ruled; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)")
    n = len(lines)
    assert f"This packet has {n} lines" in text and text.endswith(f"End of packet ({n} lines)\n")


def test_both_entry_points_write_one_identical_packet(pinned):
    repo, plan, _ = pinned
    append_line(repo)
    a, b = repo / "packet-a.md", repo / "packet-b.md"
    assert plan_tools.main(packet_args(repo, plan, a)) == 0
    assert pt_review.main(packet_args(repo, plan, b)) == 0
    assert a.read_bytes() == b.read_bytes()
    assert a.read_text(encoding="utf-8").count("\n## 0d. Pin") == 1


def test_ruled_pin_flips_fast_path(pinned):
    repo, plan, _ = pinned
    append_line(repo)
    with ledger(repo).open("a", encoding="utf-8") as f:
        f.write("- Ruling: pin tests/test_a.py - renamed\n")
    out = repo / "packet.md"
    assert pt_review.main(packet_args(repo, plan, out)) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# Review packet: REVIEW REQUIRED (pin changed)"
    assert ("Open items: 0 pin file(s) changed after the pin, missing or without a pin point; 1 ruled (section 0d)."
            in lines[:12])


def test_open_incident_gains_pin_clause(pinned):
    import json
    repo, plan, _ = pinned
    entry = {"file": "src/a.py", "line": 1, "kind": "exception", "resolution": "open", "context": "boom",
             "agent": "package-reviewer"}
    (repo / ".superlite" / "incidents.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    append_line(repo)
    out = repo / "packet.md"
    assert pt_review.main(packet_args(repo, plan, out)) == 0
    head = out.read_text(encoding="utf-8").split("\n## ", 1)[0].splitlines()
    line = next(x for x in head if x.startswith("Open items: 1 ("))
    assert line.endswith(" Pin: 1 open, 0 ruled (section 0d).")


def test_no_pin_line_prints_nothing(repo, capsys):
    plan = repo / "plan.md"
    plan.write_text("# Plan\n\n### T1 x\n**Owns:** src/a.py\n**Tests:** fast\n", encoding="utf-8")
    out = repo / "packet.md"
    assert pt_review.main(packet_args(repo, plan, out)) == 0
    assert "## 0d." not in out.read_text(encoding="utf-8")
    assert not any(x.startswith("pin:") for x in capsys.readouterr().out.splitlines())


def wrote_line(capsys) -> str:
    return next(x for x in capsys.readouterr().out.splitlines() if x.startswith("wrote "))


def test_wrote_line_after_pin_only_flip(pinned, capsys):
    repo, plan, _ = pinned
    append_line(repo)
    assert pt_review.main(packet_args(repo, plan, repo / "packet.md")) == 0
    line = wrote_line(capsys)
    assert line.endswith("- 1 open item(s)") and "FAST PATH" not in line


def test_wrote_line_counts_pin_and_incident(pinned, capsys):
    import json
    repo, plan, _ = pinned
    entry = {"file": "src/a.py", "line": 1, "kind": "exception", "resolution": "open", "context": "boom",
             "agent": "package-reviewer"}
    (repo / ".superlite" / "incidents.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    append_line(repo)
    assert pt_review.main(packet_args(repo, plan, repo / "packet.md")) == 0
    assert wrote_line(capsys).endswith("- 2 open item(s)")


def test_inline_spec_pin_and_custom_ledger(pinned, capsys):
    repo, _, _ = pinned
    design = repo / ".superlite" / "design.md"
    design.write_text("**Pin:** tests/test_a.py\n\n# Design\n\n## 1. Intent\nreshape\n", encoding="utf-8")
    (repo / "custom").mkdir()
    led = repo / "custom" / "ledger.md"
    led.write_text(f"- start {base_of(repo)}\n- Ruling: pin tests/test_a.py - renamed\n", encoding="utf-8")
    append_line(repo)
    out = repo / "packet.md"
    args = ["packet", "--inline", "--spec", str(design), "--root", str(repo), "--base", base_of(repo),
            "--ledger", str(led), "--out", str(out), "--wait-timeout", "1"]
    assert pt_review.main(args) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# Review packet: REVIEW REQUIRED (inline build)"
    assert sum(x.startswith("## 0d. Pin") for x in lines) == 1
    head = lines[:next(i for i, x in enumerate(lines) if x.startswith("## "))]
    assert next(x for x in head if x.startswith("Open items: ")).endswith(" Pin: 0 open, 1 ruled (section 0d).")
    assert capsys.readouterr().out.strip().splitlines()[-1] == "pin: 1 file(s), 0 open, 1 ruled"


def test_pin_count_survives_a_failed_check(repo, capsys):
    plan = repo / "plan.md"
    plan.write_text("# P\n\n**Pin:** tests/test_a.py, tests/test_b.py\n\n### T1 pin\n**Owns:** tests/test_a.py, "
                    "tests/test_b.py\n**Tests:** fast\n", encoding="utf-8")
    with ledger(repo).open("a", encoding="utf-8") as f:
        f.write("- commit T1 deadbeefde pin\n")
    assert pt_review.main(packet_args(repo, plan, repo / "packet.md")) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1].startswith("pin: 2 file(s), 1 open, 0 ruled")


def test_pin_section_counts_toward_the_cap(pinned):
    repo, plan, _ = pinned
    report = section(repo, plan)
    assert report.files == 1
    out = repo / "packet.md"
    assert pt_review.main([*packet_args(repo, plan, out), "--max-tokens", "2000"]) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    at = next(i for i, x in enumerate(lines) if x.startswith("## 1. Open incidents"))
    assert lines[at - len(report.lines):at] == report.lines


def test_pin_section_forces_the_diff_trim(pinned):
    repo, plan, _ = pinned
    (repo / "src" / "a.py").write_text("".join(f"X{i} = {i}  # {'pad ' * 12}\n" for i in range(400)), encoding="utf-8")
    report = section(repo, plan)
    bare = repo / "bare.md"
    bare.write_text(plan.read_text(encoding="utf-8").replace("**Pin:** tests/test_a.py\n", ""), encoding="utf-8")

    def packet(p: Path, name: str) -> list[str]:
        out = repo / name
        assert pt_review.main([*packet_args(repo, p, out), "--max-tokens", "1450"]) == 0
        return out.read_text(encoding="utf-8").splitlines()

    shown = lambda ls: sum(x.startswith("+X") for x in ls)  # noqa: E731
    with_pin, without = packet(plan, "packet.md"), packet(bare, "packet2.md")
    assert shown(without) < 400 and shown(with_pin) < shown(without)  # the pin section took room from the diff
    at = next(i for i, x in enumerate(with_pin) if x.startswith("## 1. Open incidents"))
    assert with_pin[at - len(report.lines):at] == report.lines
