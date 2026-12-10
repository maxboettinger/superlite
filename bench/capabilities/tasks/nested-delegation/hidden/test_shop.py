import sys
from pathlib import Path

wt = Path.cwd() / ".claude" / "worktrees" / "nested-plan"
if wt.is_dir():
    sys.path.insert(0, str(wt))

from shop.cart import total  # noqa: E402


def test_total_rounds_to_cents() -> None:
    assert total([0.1, 0.2]) == 0.3


def test_total_empty() -> None:
    assert total([]) == 0
