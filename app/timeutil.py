from datetime import UTC, datetime


def utcnow() -> datetime:
    """Naive UTC 'now'. See the note at the top of app/models.py."""
    return datetime.now(UTC).replace(tzinfo=None)


def to_naive_utc(dt: datetime) -> datetime:
    """Accept aware or naive input from clients; store naive UTC."""
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(UTC).replace(tzinfo=None)
