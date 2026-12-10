"""A cart of (price in cents, discount percent) lines."""
from shop.pricing import apply_discount


def total(lines: list[tuple[int, int]]) -> int:
    """Sum of all lines after their discounts, in cents."""
    return sum(apply_discount(cents, percent) for cents, percent in lines)
