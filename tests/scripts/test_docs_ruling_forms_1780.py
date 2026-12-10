"""#1780: writing-plans names the ruling forms plan lint reads (#1567, B157); lint accepts each form as documented."""
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WP = HERE.parents[1] / "skills" / "writing-plans"
sys.path.insert(0, str(HERE))
from test_lint_rulings_1567 import _chain_plan, _cid, _lint, _progress, _target_plan, _total  # noqa: E402

CHAIN = "`Ruling: sequential [chain-<id>] - <why>`"
ACCEPT = "`Ruling: accept predicted N min - <why>`"
SOURCES = ("each on its own line, from the plan outside a code fence and from `.superlite/progress.md`; "
           "a line marked `(superseded)` does not count")


def _text(name):
    return (WP / name).read_text(encoding="utf-8")


def test_split_names_the_chain_ruling_with_its_id():
    s = _text("split.md")
    assert CHAIN in s and "`CHAIN [chain-<id>]:`" in s
    assert "`Ruling: sequential - <why>`" not in s


def test_split_names_where_lint_reads_rulings():
    s = _text("split.md")
    assert ACCEPT in s and SOURCES in s


def test_skill_names_the_accept_ruling():
    s = _text("SKILL.md")
    assert ACCEPT in s and "`Ruling: <why>`" not in s
    assert "Re-split or record the accept ruling above." in s and "Re-split or write a `Ruling:`." not in s


def test_documented_chain_ruling_silences_chain(tmp_path):
    plan = _chain_plan(tmp_path)
    cid = _cid(_lint(plan).stdout)
    _progress(tmp_path, CHAIN.strip("`").replace("chain-<id>", cid).replace("<why>", "one shared parser"))
    out = _lint(plan).stdout
    assert f"NOTE: accepted Ruling: sequential [{cid}]" in out and f"CHAIN [{cid}]:" not in out


def test_documented_accept_ruling_accepts_missed_target(tmp_path):
    plan = _target_plan(tmp_path)
    n = math.ceil(_total(plan))
    _progress(tmp_path, ACCEPT.strip("`").replace("N min", f"{n} min").replace("<why>", "a forced chain"))
    out = _lint(plan).stdout
    assert f"NOTE: accepted Ruling: accept predicted {n} min" in out and "MISSED TARGET" not in out
