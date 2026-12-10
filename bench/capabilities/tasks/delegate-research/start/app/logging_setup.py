import os


def level() -> str:
    return os.environ.get("SHOP_LOG_LEVEL", "INFO")
