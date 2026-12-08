#!/usr/bin/env bash
set -euo pipefail
mkdir -p src/orders tests
cat > pyproject.toml <<'TOML'
[project]
name = "orders"
version = "0.4.0"

[tool.pytest.ini_options]
pythonpath = ["src"]
TOML
touch src/orders/__init__.py
cat > src/orders/report.py <<'PY'
def invoice_total(order):
    subtotal = sum(line["price"] * line["qty"] for line in order["lines"])
    rate = 0.0
    if subtotal >= 100:
        rate = 0.05
    if order.get("member"):
        rate += 0.05
    total = subtotal * (1 - rate)
    return round(total + order.get("shipping", 0), 2)


def quote_total(order):
    subtotal = sum(line["price"] * line["qty"] for line in order["lines"])
    rate = 0.0
    if subtotal >= 100:
        rate = 0.05
    if order.get("member"):
        rate += 0.05
    total = subtotal * (1 - rate)
    return round(total, 2)
PY
cat > tests/test_report.py <<'PY'
from orders.report import invoice_total, quote_total

ORDER = {"lines": [{"price": 40.0, "qty": 2}, {"price": 25.0, "qty": 1}], "member": True, "shipping": 4.5}


def test_totals():
    assert quote_total(ORDER) == 94.5
    assert invoice_total(ORDER) == 99.0
PY
