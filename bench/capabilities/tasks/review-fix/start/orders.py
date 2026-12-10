"""Order totals."""
from pricing import line_price


def order_total(lines: list[tuple[int, float]]) -> float:
    """Sum of the line prices."""
    return round(sum(line_price(q, p) for q, p in lines), 2)
