import os


def api_key() -> str:
    return os.environ.get("SHOP_PAY_KEY", "")


def sandbox() -> bool:
    return os.getenv("SHOP_PAY_SANDBOX", "1") == "1"
