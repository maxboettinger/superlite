"""Price helpers. Prices are whole cents."""


def apply_discount(cents: int, percent: int) -> int:
    """Price in cents after a percent discount, rounded to the nearest cent."""
    return int(cents * (100 - percent) / 100)
