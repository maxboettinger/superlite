import os


def ttl_seconds() -> int:
    return int(os.environ.get("SHOP_CACHE_TTL", "60"))
