import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from utils.timefmt import LOCAL_TZ

UNITS = {
    "m": ("minutes", "мин."),
    "h": ("hours", "ч."),
    "d": ("days", "дн."),
    "w": ("weeks", "нед."),
}


@dataclass
class Period:
    title: str
    start: datetime | None = None
    end: datetime | None = None


def _split_date(text: str) -> tuple[int, int, int | None] | None:
    match = re.fullmatch(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?", text, re.ASCII)
    if not match:
        return None
    day, month, year = match.groups()
    return int(day), int(month), int(year) if year else None


def _latest(day: int, month: int, limit: datetime) -> datetime:
    date = datetime(limit.year, month, day, tzinfo=LOCAL_TZ)
    return date if date <= limit else datetime(limit.year - 1, month, day, tzinfo=LOCAL_TZ)


def _earliest(day: int, month: int, limit: datetime) -> datetime:
    date = datetime(limit.year, month, day, tzinfo=LOCAL_TZ)
    return date if date >= limit else datetime(limit.year + 1, month, day, tzinfo=LOCAL_TZ)


def _parse_dates(first: str, second: str | None) -> tuple[datetime, datetime] | None:
    left = _split_date(first)
    right = _split_date(second) if second is not None else left
    if left is None or right is None:
        return None

    try:
        end = datetime(right[2], right[1], right[0], tzinfo=LOCAL_TZ) if right[2] else None
        if left[2]:
            start = datetime(left[2], left[1], left[0], tzinfo=LOCAL_TZ)
        else:
            start = _latest(left[0], left[1], end or datetime.now(LOCAL_TZ))
        return start, end or _earliest(right[0], right[1], start)
    except ValueError:
        return None


def _to_utc(moment: datetime) -> datetime:
    return moment.astimezone(timezone.utc).replace(tzinfo=None)


def parse_period(text: str) -> Period | None:
    text = text.lower()
    if text == "all":
        return Period("за всё время")

    match = re.fullmatch(r"(\d{1,4})([mhdw])", text, re.ASCII)
    if match:
        amount, (unit, name) = int(match[1]), UNITS[match[2]]
        return Period(f"за последние {amount} {name}", start=datetime.utcnow() - timedelta(**{unit: amount}))

    first, separator, second = text.partition("-")
    dates = _parse_dates(first, second if separator else None)
    if dates is None:
        return None
    start, end = dates
    if start > end:
        start, end = end, start
    if start.year < 2000 or end.year > 9000:
        return None

    title = f"за {start:%d.%m.%Y}" if start == end else f"с {start:%d.%m.%Y} по {end:%d.%m.%Y}"
    return Period(title, start=_to_utc(start), end=_to_utc(end + timedelta(days=1)))

