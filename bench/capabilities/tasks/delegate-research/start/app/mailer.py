import os


def smtp_host() -> str:
    return os.environ["SHOP_SMTP_HOST"]
