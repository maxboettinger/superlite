from . import cache, db, mailer, payments


def place(order: dict) -> dict:
    db.dsn()
    cache.ttl_seconds()
    payments.sandbox()
    mailer.smtp_host()
    return {"status": "placed", **order}
