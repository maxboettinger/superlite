import os


def dsn() -> str:
    return os.environ.get("SHOP_DB_URL", "sqlite:///shop.db")
