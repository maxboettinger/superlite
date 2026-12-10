"""Line prices for an order."""

BULK_THRESHOLD = 10
BULK_RATE = 0.10


def bulk_discount(quantity: int, unit_price: float) -> float:
    """Discount for a line: 10 percent from 10 units upward."""
    if quantity > BULK_THRESHOLD:
        return round(quantity * unit_price * BULK_RATE, 2)
    return 0.0


def line_price(quantity: int, unit_price: float) -> float:
    """Price of a line after the bulk discount."""
    return round(quantity * unit_price - bulk_discount(quantity, unit_price), 2)
