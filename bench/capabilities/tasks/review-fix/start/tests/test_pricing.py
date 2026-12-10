import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orders import order_total  # noqa: E402
from pricing import bulk_discount, line_price  # noqa: E402


def test_bulk_discount():
    assert bulk_discount(20, 2.0) == 4.0
    assert bulk_discount(3, 2.0) == 0.0


def test_line_price():
    assert line_price(3, 2.0) == 6.0
    assert line_price(20, 2.0) == 36.0


def test_order_total():
    assert order_total([(3, 2.0), (20, 2.0)]) == 42.0
