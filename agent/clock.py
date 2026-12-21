"""Time for the whole agent: the organisation's time zone, a demo start time, German date formats.

All dates and times are stored as local, naive ISO strings (one organisation, one time zone).
NOW=2026-10-20T09:00 starts the clock at that moment; from there it runs on in real time, so the
reminder job and the quiet hours behave as they would on that day. The offset is saved in
var/settings.json, so a restart (e.g. a deployment) continues the demo time instead of starting at NOW
again; /reset starts it at NOW again.
"""
import re
from datetime import date, datetime, time, timedelta

from .errors import ConfigError

WEEKDAYS = ('Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So')
WEEKDAY_NAMES = ('Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag')
DAYPARTS = ('morgens', 'nachmittags', 'abends')


def _zone(name: str):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:  # no tz database (Windows without the tzdata package): the machine's local time
        return None


class Clock:
    def __init__(self, timezone: str = 'Europe/Berlin', start: str | None = None):
        self.tz = _zone(timezone)
        self.offset = timedelta(0)
        if start:
            try:
                wanted = datetime.fromisoformat(start)
            except ValueError:
                raise ConfigError(f"NOW={start!r} is not an ISO date/time such as 2026-10-20T09:00") from None
            self.offset = wanted.replace(tzinfo=None) - self._real_now()

    def _real_now(self) -> datetime:
        if self.tz is None:
            return datetime.now().replace(microsecond=0)
        return datetime.now(self.tz).replace(tzinfo=None, microsecond=0)

    def now(self) -> datetime:
        return (self._real_now() + self.offset).replace(microsecond=0)

    def today(self) -> date:
        return self.now().date()

    def set(self, moment: datetime) -> None:
        """Move the clock to `moment` (demo: /zeit); from there it runs on in real time."""
        self.offset = moment.replace(tzinfo=None, microsecond=0) - self._real_now()

    def restore(self, seconds: float) -> None:
        """Continue a demo clock saved before a restart (see Store.clock_offset)."""
        self.offset = timedelta(seconds=seconds)

    @property
    def is_shifted(self) -> bool:
        return abs(self.offset) > timedelta(minutes=1)


# ---------------------------------------------------------------------- formats

def d(value) -> date:
    """A date from an ISO string, a datetime or a date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def fmt_day(value) -> str:
    """06.11."""
    day = d(value)
    return f"{day.day:02d}.{day.month:02d}."


def fmt_date(value) -> str:
    """Fr 06.11.2026"""
    day = d(value)
    return f"{WEEKDAYS[day.weekday()]} {day.day:02d}.{day.month:02d}.{day.year}"


def fmt_dt(value: datetime) -> str:
    """06.11. 08:00"""
    return f"{fmt_day(value)} {value:%H:%M}"


def parse_hhmm(value) -> time:
    text = str(value).strip().replace('.', ':')
    if re.fullmatch(r'\d{1,2}', text):
        text += ':00'
    try:
        return time.fromisoformat(text if len(text) == 5 else text.zfill(5))
    except ValueError:
        raise ValueError(f"Uhrzeit {value!r} nicht verstanden (erwartet HH:MM)") from None


def parse_date(value, today: date) -> date:
    """ISO (2026-11-06) or German (6.11.2026, 6.11., 06.11.26). Without a year: the next such day."""
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        pass
    m = re.fullmatch(r'(\d{1,2})\.(\d{1,2})\.?(\d{2,4})?', text)
    if not m:
        raise ValueError(f"Datum {value!r} nicht verstanden (erwartet JJJJ-MM-TT oder TT.MM.JJJJ)")
    day, month, year = int(m[1]), int(m[2]), m[3]
    if year:
        year = int(year) + (2000 if len(year) == 2 else 0)
        return date(year, month, day)
    candidate = date(today.year, month, day)
    return candidate if candidate >= today else date(today.year + 1, month, day)


def parse_moment(value, today: date) -> datetime:
    """'2026-11-07T10:00', '2026-11-07 10:00', '7.11.2026 10:00' or a date alone (09:00)."""
    text = str(value).strip()
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        pass
    parts = text.split()
    day = parse_date(parts[0], today)
    return datetime.combine(day, parse_hhmm(parts[1]) if len(parts) > 1 else time(9, 0))


def daypart(t: time) -> str:
    if t.hour < 12:
        return 'morgens'
    if t.hour < 18:
        return 'nachmittags'
    return 'abends'


def in_quiet_hours(moment: datetime, start: str, end: str) -> bool:
    """True between start and end (e.g. 22:00-07:00, across midnight)."""
    a, b, t = parse_hhmm(start), parse_hhmm(end), moment.time()
    return (a <= t or t < b) if a > b else (a <= t < b)


def quiet_hours_end(moment: datetime, end: str) -> datetime:
    """The first moment after the quiet hours that contain `moment`."""
    b = parse_hhmm(end)
    candidate = datetime.combine(moment.date(), b)
    return candidate if candidate > moment else candidate + timedelta(days=1)


def months_between(earlier: date, later: date) -> float:
    return (later - earlier).days / 30.44
