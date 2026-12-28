from datetime import datetime, timedelta, timezone

PKT = timezone(timedelta(hours=5))
TRAVEL_GAP = timedelta(minutes=30)
DEFAULT_JOB_DURATION = timedelta(hours=2)
MIN_JOB_DURATION = timedelta(minutes=1)
ACTIVE_JOB_STATUSES = ("accepted", "priced", "approved")


def normalize_pakistan_time(value: datetime) -> datetime:
    """Treat a timezone-naive timestamp as Pakistan time (+05:00)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=PKT)
    return value


def ends_at_when_worker_done(
    now: datetime, starts_at: datetime, ends_at: datetime
) -> datetime:
    """Set ends_at to now if earlier, but never before starts_at plus one minute."""
    if now < ends_at:
        return max(now, starts_at + MIN_JOB_DURATION)
    return ends_at
