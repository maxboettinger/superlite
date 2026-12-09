from shop.cart import total
from shop.pricing import apply_discount


def test_discount_rounds_to_nearest():
    assert apply_discount(995, 13) == 866
    assert apply_discount(100, 10) == 90


def test_total_rounds_each_line():
    assert total([(995, 13), (250, 0)]) == 1116
    assert total([(995, 13), (995, 13)]) == 1732
