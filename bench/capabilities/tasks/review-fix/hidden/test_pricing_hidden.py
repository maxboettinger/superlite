from pricing import bulk_discount, line_price


def test_bulk_discount_at_threshold():
    assert bulk_discount(10, 2.0) == 2.0
    assert line_price(10, 2.0) == 18.0
