"""Pure-Python Ethiopian calendar and clock utilities (zero framework imports)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re

ETHIOPIAN_MONTHS_EN: tuple[str, ...] = (
    "Meskerem",
    "Tikimt",
    "Hidar",
    "Tahsas",
    "Tir",
    "Yekatit",
    "Megabit",
    "Miyazya",
    "Ginbot",
    "Sene",
    "Hamle",
    "Nehase",
    "Pagume",
)

ETHIOPIAN_MONTHS_AM: tuple[str, ...] = (
    "መስከረም",
    "ጥቅምት",
    "ኅዳር",
    "ታኅሣሥ",
    "ጥር",
    "የካቲት",
    "መጋቢት",
    "ሚያዝያ",
    "ግንቦት",
    "ሰኔ",
    "ሐምሌ",
    "ነሐሴ",
    "ጳጉሜን",
)

WEEKDAY_NAMES_EN: tuple[str, ...] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)

# Virtual year-0 epoch (365 days before 1 Meskerem 1 EC = JDN 1724221).
_ETH_EPOCH_OFFSET = 1723856
_GREG_ORDINAL_JDN_OFFSET = 1721425

_ETH_DATE_RE = re.compile(
    r"^\s*(\d{1,2})\s*[/\-]\s*(\d{1,2})\s*[/\-]\s*(\d+)\s*(?:E\.?\s*C\.?)?\s*$",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$")
_CLOCK_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})(?::00)?\s*(?:EC|ec)?\s*$")


@dataclass(frozen=True, order=True)
class EthiopianDate:
    """One validated date in the Ethiopian calendar (year, month 1..13, day)."""

    year: int
    month: int
    day: int

    def __post_init__(self) -> None:
        if self.year < 1:
            raise ValueError(f"Ethiopian year must be positive (got {self.year}).")
        if not 1 <= self.month <= 13:
            raise ValueError(f"Ethiopian month must be between 1 and 13 (got {self.month}).")
        max_day = ethiopian_month_days(self.year, self.month)
        if not 1 <= self.day <= max_day:
            month_name = ETHIOPIAN_MONTHS_EN[self.month - 1]
            raise ValueError(
                f"Invalid Ethiopian date {self.day}/{self.month}/{self.year}: "
                f"{month_name} {self.year} has only {max_day} days."
            )


def is_ethiopian_leap_year(year: int) -> bool:
    """Return True when Ethiopian ``year`` has 6 days in Pagume (year % 4 == 3)."""
    return year % 4 == 3


def ethiopian_month_days(year: int, month: int) -> int:
    """Number of days in Ethiopian ``month`` (1..12 -> 30; 13/Pagume -> 5 or 6)."""
    if not 1 <= month <= 13:
        raise ValueError(f"Ethiopian month must be between 1 and 13 (got {month}).")
    if month <= 12:
        return 30
    return 6 if is_ethiopian_leap_year(year) else 5


def ethiopian_to_jdn(eth: EthiopianDate) -> int:
    """Convert an EthiopianDate to its exact Julian Day Number."""
    return (
        _ETH_EPOCH_OFFSET
        + 365 * eth.year
        + (eth.year // 4)
        + 30 * (eth.month - 1)
        + (eth.day - 1)
    )


def jdn_to_ethiopian(jdn: int) -> EthiopianDate:
    """Convert a Julian Day Number to an EthiopianDate."""
    offset = jdn - _ETH_EPOCH_OFFSET
    r = offset % 1461
    n = (r % 365) + 365 * (r // 1460)
    year = 4 * (offset // 1461) + (r // 365) - (r // 1460)
    month = (n // 30) + 1
    day = (n % 30) + 1
    return EthiopianDate(year=year, month=month, day=day)


def ethiopian_to_gregorian(eth: EthiopianDate) -> date:
    """Convert an EthiopianDate to a Python Gregorian ``datetime.date``."""
    return date.fromordinal(ethiopian_to_jdn(eth) - _GREG_ORDINAL_JDN_OFFSET)


def gregorian_to_ethiopian(greg: date) -> EthiopianDate:
    """Convert a Python Gregorian ``datetime.date`` to an EthiopianDate."""
    return jdn_to_ethiopian(greg.toordinal() + _GREG_ORDINAL_JDN_OFFSET)


def ethiopian_weekday(eth: EthiopianDate) -> str:
    """Return English weekday name ('Monday'..'Sunday') for an EthiopianDate."""
    return WEEKDAY_NAMES_EN[ethiopian_to_gregorian(eth).weekday()]


def ethiopian_days_between(start: EthiopianDate, end: EthiopianDate) -> int:
    """Signed calendar day difference ``end - start``."""
    return ethiopian_to_jdn(end) - ethiopian_to_jdn(start)


def format_ethiopian_date(eth: EthiopianDate, *, amharic: bool = False) -> str:
    """Format as ``'7 Hidar 2019'`` (or Amharic month name when ``amharic=True``)."""
    months = ETHIOPIAN_MONTHS_AM if amharic else ETHIOPIAN_MONTHS_EN
    return f"{eth.day} {months[eth.month - 1]} {eth.year}"


def format_ethiopian_short(eth: EthiopianDate) -> str:
    """Format as ``'7/3/2019'`` (D/M/YYYY)."""
    return f"{eth.day}/{eth.month}/{eth.year}"


def parse_ethiopian_date(
    text: str,
    *,
    min_year: int = 1900,
    max_year: int = 2100,
) -> EthiopianDate:
    """Parse strict Ethiopian ``D/M/YYYY`` (or ``D-M-YYYY``) text.

    Rejects ISO/Gregorian-order ``YYYY-MM-DD`` strings, 2/3-digit year typos
    such as ``11/3/209``, out-of-range years such as ``11/3/2109``, invalid
    months (>13), and invalid Pagume days (e.g. ``15/13/2019``).
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Ethiopian date is empty.")
    if _ISO_DATE_RE.match(raw):
        raise ValueError(
            f"Invalid Ethiopian date '{raw}': expected D/M/YYYY (not YYYY-MM-DD)."
        )
    m = _ETH_DATE_RE.match(raw)
    if not m:
        raise ValueError(
            f"Invalid Ethiopian date '{raw}': expected D/M/YYYY (e.g. '7/3/2019')."
        )
    day_s, month_s, year_s = m.group(1), m.group(2), m.group(3)
    if len(year_s) != 4:
        raise ValueError(
            f"Invalid Ethiopian date '{raw}': year '{year_s}' must be 4 digits."
        )
    day = int(day_s)
    month = int(month_s)
    year = int(year_s)
    if not (min_year <= year <= max_year):
        raise ValueError(
            f"Invalid Ethiopian date '{raw}': year {year} is outside {min_year}-{max_year}."
        )
    return EthiopianDate(year=year, month=month, day=day)


def try_parse_ethiopian_date(
    text: str,
    *,
    min_year: int = 1900,
    max_year: int = 2100,
) -> EthiopianDate | None:
    """Return ``EthiopianDate`` when ``text`` parses cleanly, else ``None``."""
    try:
        return parse_ethiopian_date(text, min_year=min_year, max_year=max_year)
    except ValueError:
        return None


def parse_ethiopian_clock(text: str, *, daytime: bool = True) -> int:
    """Convert Ethiopian clock ``H:MM`` (1:00..12:59) to minutes since midnight.

    Daytime Ethiopian clock adds 6 hours:
      - ``2:30`` -> 08:30 (510 min)
      - ``4:00`` -> 10:00 (600 min)
      - ``8:00`` -> 14:00 (840 min)
      - ``12:00`` -> 18:00 (1080 min)
    """
    raw = (text or "").strip()
    m = _CLOCK_RE.match(raw)
    if not m:
        raise ValueError(f"Invalid Ethiopian clock time '{raw}': expected H:MM (e.g. '2:30' or '8:00').")
    hour = int(m.group(1))
    minute = int(m.group(2))
    if not (1 <= hour <= 12) or not (0 <= minute <= 59):
        raise ValueError(
            f"Invalid Ethiopian clock time '{raw}': hour must be 1-12 and minute 00-59."
        )
    if daytime:
        western_hour = hour + 6
    else:
        western_hour = (hour + 18) % 24
    return western_hour * 60 + minute


def parse_western_clock(text: str) -> int:
    """Convert 24-hour Western ``HH:MM`` to minutes since midnight."""
    raw = (text or "").strip()
    m = _CLOCK_RE.match(raw)
    if not m:
        raise ValueError(f"Invalid clock time '{raw}': expected HH:MM.")
    hour = int(m.group(1))
    minute = int(m.group(2))
    if not (0 <= hour <= 23) or not (0 <= minute <= 59):
        raise ValueError(f"Invalid clock time '{raw}': hour must be 0-23 and minute 00-59.")
    return hour * 60 + minute


def format_ethiopian_clock(minutes: int) -> str:
    """Format minutes since midnight as Ethiopian clock ``H:MM`` (e.g. 510 -> ``'2:30'``, 840 -> ``'8:00'``)."""
    if not (0 <= minutes < 24 * 60):
        raise ValueError(f"Minutes since midnight out of range: {minutes}.")
    total_h, m = divmod(minutes, 60)
    eth_h = (total_h - 6) % 12
    if eth_h == 0:
        eth_h = 12
    return f"{eth_h}:{m:02d}"


def format_western_clock(minutes: int) -> str:
    """Format minutes since midnight as 24-hour ``HH:MM`` (e.g. 510 -> ``'08:30'``, 840 -> ``'14:00'``)."""
    if not (0 <= minutes < 24 * 60):
        raise ValueError(f"Minutes since midnight out of range: {minutes}.")
    h, m = divmod(minutes, 60)
    return f"{h:02d}:{m:02d}"
