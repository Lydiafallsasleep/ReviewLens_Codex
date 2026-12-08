from calendar import monthrange
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from .contracts import Frequency


def next_date(current: date, frequency: Frequency, anchor_day: int) -> date | None:
    if frequency == "weekly":
        return current + timedelta(days=7)
    if frequency == "monthly":
        year = current.year + (current.month == 12)
        month = current.month % 12 + 1
        return date(year, month, min(anchor_day, monthrange(year, month)[1]))
    return None


def next_after(due: date, as_of: date, frequency: Frequency, anchor_day: int) -> date | None:
    next_due = next_date(due, frequency, anchor_day)
    while next_due is not None and next_due <= as_of:
        next_due = next_date(next_due, frequency, anchor_day)
    return next_due


def local_date(timestamp, timezone: str) -> date:
    return timestamp.astimezone(ZoneInfo(timezone)).date()
