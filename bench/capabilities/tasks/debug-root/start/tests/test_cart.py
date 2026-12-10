from shop.cart import total


def test_total_with_discount():
    assert total([(995, 13), (250, 0)]) == 1116


def test_total_without_discount():
    assert total([(100, 0), (250, 0)]) == 350
