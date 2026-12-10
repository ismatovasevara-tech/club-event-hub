"""Time zone, date/time formatting, and currency helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable
from zoneinfo import ZoneInfo


def get_now_utc(now_provider: Callable[[], datetime] | None = None) -> datetime:
    """Return the current aware UTC datetime."""
    if now_provider is not None:
        dt = now_provider()
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def get_now_club(tz_name: str, now_provider: Callable[[], datetime] | None = None) -> datetime:
    """Return the current aware datetime in the configured club time zone."""
    return get_now_utc(now_provider).astimezone(ZoneInfo(tz_name))


def to_utc_iso(dt: datetime) -> str:
    """Convert an aware datetime to a normalized UTC ISO-8601 string."""
    if dt.tzinfo is None:
        raise ValueError("Datetime must be timezone-aware.")
    utc_dt = dt.astimezone(timezone.utc).replace(microsecond=0)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc_iso(value: str) -> datetime:
    """Parse a stored UTC ISO-8601 string into an aware UTC datetime."""
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_club_datetime(utc_iso: str, tz_name: str) -> datetime:
    """Convert a stored UTC ISO-8601 string into the club time zone."""
    return parse_utc_iso(utc_iso).astimezone(ZoneInfo(tz_name))


def parse_club_date_and_time(date_str: str, time_str: str, tz_name: str) -> datetime:
    """Parse HTML date (YYYY-MM-DD) and time (HH:MM) inputs in the club time zone."""
    date_part = (date_str or "").strip()
    time_part = (time_str or "").strip()
    if not date_part or not time_part:
        raise ValueError("Date and start time are required.")

    # Support HH:MM and HH:MM:SS gracefully.
    fmt = "%Y-%m-%d %H:%M:%S" if len(time_part.split(":")) == 3 else "%Y-%m-%d %H:%M"
    naive = datetime.strptime(f"{date_part} {time_part}", fmt)
    return naive.replace(tzinfo=ZoneInfo(tz_name))


def format_event_date(utc_iso: str, tz_name: str) -> str:
    """Format an event's date in the club time zone (e.g., Dec 15, 2026)."""
    dt = to_club_datetime(utc_iso, tz_name)
    return f"{dt.strftime('%b')} {dt.day}, {dt.year}"


def format_event_time(utc_iso: str, tz_name: str) -> str:
    """Format an event's start time in 24-hour HH:MM in the club time zone."""
    dt = to_club_datetime(utc_iso, tz_name)
    return dt.strftime("%H:%M")


def format_event_date_input(utc_iso: str, tz_name: str) -> str:
    """Format date for HTML <input type='date'>."""
    dt = to_club_datetime(utc_iso, tz_name)
    return dt.strftime("%Y-%m-%d")


def format_event_time_input(utc_iso: str, tz_name: str) -> str:
    """Format time for HTML <input type='time'>."""
    dt = to_club_datetime(utc_iso, tz_name)
    return dt.strftime("%H:%M")


def format_timestamp(utc_iso: str, tz_name: str) -> str:
    """Format a full readable timestamp in the club time zone."""
    dt = to_club_datetime(utc_iso, tz_name)
    return f"{dt.strftime('%b')} {dt.day}, {dt.year} at {dt.strftime('%H:%M')}"


def format_price_uzs(price_uzs: int, currency: str = "UZS") -> str:
    """Display 0 as 'Free', otherwise formatted amount with UZS currency."""
    if price_uzs == 0:
        return "Free"
    return f"{price_uzs:,} {currency}"
