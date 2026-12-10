from shop.cart import total


def test_total_of_two() -> None:
    assert total([1.0, 2.0]) == 3.0
