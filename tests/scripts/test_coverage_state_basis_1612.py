"""coverage.check reads `state: basis` in the State cell and names the table in its messages (#1612)."""
from __future__ import annotations

from test_coverage import NR, chk, cov, full

NAMES = [n for n, _ in cov.categories(root=NR)]
TABLE = "`| Category | State | Basis |`"


def two(cells=None):
    cells = cells or {}
    head = "## Coverage\n\n| Category | State |\n|---|---|\n"
    return head + "".join(f"| {n} | {cells.get(n, 'settled: spec 2')} |\n" for n in NAMES)


def test_two_column_state_basis_accepted():
    assert chk(two({})) == ([], [])


def test_state_basis_markup_and_case():
    assert chk(two({"Rollout": "**Settled**: spec 2", "Observability": "`ruled`: default 3"})) == ([], [])


def test_state_basis_open_asks():
    assert chk(two({"Rollout": "open: who signs in?"}))[0] == [
        "COVERAGE: 'Rollout' is open; ask it or rule it (who signs in?)"]


def test_third_cell_wins():
    assert chk(full(override={"Rollout": ("open: a", "b")}))[0] == [
        "COVERAGE: 'Rollout' is open; ask it or rule it (b)"]


def test_state_colon_without_basis():
    assert chk(two({"Rollout": "settled:"}))[0] == [
        f"COVERAGE: 'Rollout' is settled but gives no basis; write it in the Basis column of a {TABLE} table"]


def test_unknown_state_with_colon():
    assert chk(two({"Rollout": "maybe: later"}))[0] == [
        "COVERAGE: 'Rollout' has state 'maybe: later'; use settled, ruled, n/a, spike or open "
        f"in the State column of a {TABLE} table"]


def test_spike_basis_in_cell():
    text = two({"Research unknowns": "spike: S1"})
    assert chk(text, task_ids={"S1"})[0] == []
    assert chk(text, task_ids={"T1"})[0] == ["COVERAGE: 'Research unknowns' is spike but names no task of this plan"]


def test_messages_name_the_table():
    text = full(skip=("Rollout",))
    assert chk(text)[0] == [
        "COVERAGE: no row for 'Rollout'; add it as settled, ruled, n/a, spike or open "
        f"(`sl coverage` prints the {TABLE} table with every row)"]


def test_markup_only_tail_gives_no_basis():
    for cell in ("**settled:**", "`settled:`"):
        assert chk(two({"Rollout": cell}))[0] == [
            f"COVERAGE: 'Rollout' is settled but gives no basis; write it in the Basis column of a {TABLE} table"], cell
