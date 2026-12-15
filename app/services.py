"""Core business logic for users, sessions, events, attendance, and notifications."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from app.db import immediate_transaction
from app.security import (
    generate_csrf_token,
    generate_session_token,
    hash_password,
    hash_session_token,
    password_needs_rehash,
    verify_password,
)
from app.time_utils import (
    format_event_date,
    format_event_date_input,
    format_event_time,
    format_event_time_input,
    format_price_uzs,
    format_timestamp,
    parse_club_date_and_time,
    to_utc_iso,
)


class ServiceError(Exception):
    """Domain validation or authorization error with user-facing English messages."""

    def __init__(self, message: str | list[str], status_code: int = 400) -> None:
        if isinstance(message, list):
            self.errors = [m for m in message if m]
            self.message = " ".join(self.errors)
        else:
            self.errors = [message]
            self.message = message
        self.status_code = status_code
        super().__init__(self.message)


# ---------------------------------------------------------------------------
# Users & Sessions
# ---------------------------------------------------------------------------


EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")


def normalize_email(value: str | None) -> str:
    """Normalize an email address by trimming whitespace and lowercasing."""
    return (value or "").strip().lower()


def is_valid_email(value: str | None) -> bool:
    """Return True when value looks like a valid email address."""
    clean = normalize_email(value)
    return bool(clean and len(clean) <= 120 and EMAIL_RE.match(clean))


def format_user_display_name(row: sqlite3.Row | dict[str, Any]) -> str:
    """Return the user's full name if set, otherwise their email or username."""
    first = (row["first_name"] or "").strip() if "first_name" in row.keys() else ""
    last = (row["last_name"] or "").strip() if "last_name" in row.keys() else ""
    full = f"{first} {last}".strip()
    if full:
        return full
    email = (row["email"] or "").strip() if "email" in row.keys() else ""
    return email or str(row["username"])


def validate_registration_input(
    username: str,
    password: str,
    *,
    require_email: bool = False,
) -> tuple[str, list[str]]:
    """Validate email/username and password requirements on the server."""
    errors: list[str] = []
    clean_value = (username or "").strip()

    if require_email:
        clean_value = normalize_email(clean_value)
        if not clean_value:
            errors.append("Email address is required.")
        elif len(clean_value) > 120:
            errors.append("Email address must be 120 characters or fewer.")
        elif not is_valid_email(clean_value):
            errors.append("Please enter a valid email address.")
    else:
        if not clean_value:
            errors.append("Username is required.")
        elif len(clean_value) > 120:
            errors.append("Username must be 120 characters or fewer.")

    if not password or len(password) < 6:
        errors.append("Password must be at least 6 characters long.")

    return clean_value, errors


def register_user(
    conn: sqlite3.Connection,
    username: str,
    password: str,
    now_utc: datetime,
    role: str = "member",
    *,
    email: str | None = None,
    require_email: bool = False,
) -> dict[str, Any]:
    """Create a new user account with a salted Argon2id password hash."""
    if role not in ("member", "admin"):
        raise ServiceError("Invalid account role.")

    raw_identifier = email if (require_email and email is not None) else username
    clean_identifier, errors = validate_registration_input(
        raw_identifier,
        password,
        require_email=require_email,
    )

    clean_email: str | None
    if require_email:
        clean_email = clean_identifier
        clean_username = clean_identifier
    else:
        clean_username = clean_identifier
        if email is not None and email.strip():
            candidate = normalize_email(email)
            if not is_valid_email(candidate):
                errors.append("Please enter a valid email address.")
            clean_email = candidate
        elif is_valid_email(clean_username):
            clean_email = normalize_email(clean_username)
            clean_username = clean_email
        else:
            clean_email = None

    if errors:
        raise ServiceError(errors)

    password_hash = hash_password(password)
    created_at = to_utc_iso(now_utc)
    duplicate_msg = (
        "An account with that email address already exists. Please log in instead."
        if require_email
        else "That username or email is already taken. Please choose another."
    )

    with immediate_transaction(conn):
        if clean_email:
            existing = conn.execute(
                """
                SELECT id FROM Users
                WHERE username = ? COLLATE NOCASE
                   OR email = ? COLLATE NOCASE
                """,
                (clean_username, clean_email),
            ).fetchone()
        else:
            existing = conn.execute(
                "SELECT id FROM Users WHERE username = ? COLLATE NOCASE",
                (clean_username,),
            ).fetchone()

        if existing is not None:
            raise ServiceError(duplicate_msg)

        try:
            cursor = conn.execute(
                """
                INSERT INTO Users (username, email, password_hash, role, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (clean_username, clean_email, password_hash, role, created_at),
            )
        except sqlite3.IntegrityError as exc:
            raise ServiceError(duplicate_msg) from exc

        user_id = cursor.lastrowid
        row = conn.execute(
            "SELECT id, username, email, role, created_at FROM Users WHERE id = ?",
            (user_id,),
        ).fetchone()
        return {
            "id": row["id"],
            "username": row["username"],
            "email": row["email"] or "",
            "role": row["role"],
            "created_at": row["created_at"],
        }


def authenticate_user(
    conn: sqlite3.Connection,
    username: str,
    password: str,
) -> dict[str, Any] | None:
    """Look up a user by email or username and verify the submitted password hash."""
    clean_identifier = (username or "").strip()
    if not clean_identifier or not password:
        return None

    row = conn.execute(
        """
        SELECT id, username, email, password_hash, role, created_at
        FROM Users
        WHERE email = ? COLLATE NOCASE OR username = ? COLLATE NOCASE
        LIMIT 1
        """,
        (clean_identifier, clean_identifier),
    ).fetchone()
    if row is None:
        return None

    if not verify_password(row["password_hash"], password):
        return None

    if password_needs_rehash(row["password_hash"]):
        new_hash = hash_password(password)
        with immediate_transaction(conn):
            conn.execute(
                "UPDATE Users SET password_hash = ? WHERE id = ?",
                (new_hash, row["id"]),
            )

    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"] or "",
        "role": row["role"],
        "created_at": row["created_at"],
    }


def create_session(
    conn: sqlite3.Connection,
    user_id: int,
    ttl_days: int,
    now_utc: datetime,
) -> tuple[str, str]:
    """Create a persistent server-side session and return (raw_token, csrf_token)."""
    raw_token = generate_session_token()
    token_hash = hash_session_token(raw_token)
    csrf_token = generate_csrf_token()
    created_at = to_utc_iso(now_utc)
    expires_at = to_utc_iso(now_utc + timedelta(days=ttl_days))

    with immediate_transaction(conn):
        conn.execute("DELETE FROM Sessions WHERE expires_at <= ?", (created_at,))
        conn.execute(
            """
            INSERT INTO Sessions (token_hash, user_id, csrf_token, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (token_hash, user_id, csrf_token, created_at, expires_at),
        )

    return raw_token, csrf_token


def get_session_user(
    conn: sqlite3.Connection,
    raw_token: str | None,
    now_utc: datetime,
) -> tuple[dict[str, Any], str] | None:
    """Resolve an active session cookie token to (user, csrf_token)."""
    if not raw_token:
        return None

    token_hash = hash_session_token(raw_token)
    now_iso = to_utc_iso(now_utc)

    row = conn.execute(
        """
        SELECT u.id, u.username, u.email, u.role, u.first_name, u.last_name, u.bio,
               u.avatar_filename, u.created_at, s.csrf_token, s.expires_at
        FROM Sessions s
        JOIN Users u ON u.id = s.user_id
        WHERE s.token_hash = ?
        """,
        (token_hash,),
    ).fetchone()
    if row is None:
        return None

    if row["expires_at"] <= now_iso:
        with immediate_transaction(conn):
            conn.execute("DELETE FROM Sessions WHERE token_hash = ?", (token_hash,))
        return None

    user = {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"] or "",
        "role": row["role"],
        "first_name": row["first_name"] or "",
        "last_name": row["last_name"] or "",
        "bio": row["bio"] or "",
        "display_name": format_user_display_name(row),
        "avatar_filename": row["avatar_filename"],
        "avatar_url": f"/uploads/profiles/{row['avatar_filename']}" if row["avatar_filename"] else None,
        "created_at": row["created_at"],
    }
    return user, row["csrf_token"]


def update_user_profile(
    conn: sqlite3.Connection,
    user_id: int,
    first_name: str,
    last_name: str,
    bio: str,
    new_avatar_filename: str | None = None,
    remove_avatar: bool = False,
    email: str | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Update a user's profile fields, optional email, and optional avatar."""
    clean_first = (first_name or "").strip()
    clean_last = (last_name or "").strip()
    clean_bio = (bio or "").strip()

    errors: list[str] = []
    if len(clean_first) > 80:
        errors.append("First name must be 80 characters or fewer.")
    if len(clean_last) > 80:
        errors.append("Last name must be 80 characters or fewer.")
    if len(clean_bio) > 500:
        errors.append("Bio must be 500 characters or fewer.")

    update_email_requested = email is not None
    clean_email: str | None = None
    if update_email_requested:
        raw_email = (email or "").strip()
        if raw_email:
            clean_email = normalize_email(raw_email)
            if not is_valid_email(clean_email):
                errors.append("Please enter a valid email address.")
        else:
            clean_email = None

    if errors:
        raise ServiceError(errors)

    old_avatar_to_delete: str | None = None
    with immediate_transaction(conn):
        existing = conn.execute(
            "SELECT id, username, email, role, avatar_filename, created_at FROM Users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if existing is None:
            raise ServiceError("User account not found.", status_code=404)

        final_email = existing["email"]
        if update_email_requested:
            if clean_email:
                conflict = conn.execute(
                    """
                    SELECT id FROM Users
                    WHERE id != ? AND (email = ? COLLATE NOCASE OR username = ? COLLATE NOCASE)
                    """,
                    (user_id, clean_email, clean_email),
                ).fetchone()
                if conflict is not None:
                    raise ServiceError("That email address is already registered to another account.")
                final_email = clean_email
            elif existing["role"] == "admin":
                final_email = None
            else:
                raise ServiceError("Email address is required for member accounts.")

        current_avatar = existing["avatar_filename"]
        final_avatar = current_avatar
        if new_avatar_filename:
            final_avatar = new_avatar_filename
            if current_avatar and current_avatar != new_avatar_filename:
                old_avatar_to_delete = current_avatar
        elif remove_avatar:
            final_avatar = None
            old_avatar_to_delete = current_avatar

        conn.execute(
            """
            UPDATE Users
            SET first_name = ?, last_name = ?, bio = ?, email = ?, avatar_filename = ?
            WHERE id = ?
            """,
            (clean_first, clean_last, clean_bio, final_email, final_avatar, user_id),
        )

        row = conn.execute(
            """
            SELECT id, username, email, role, first_name, last_name, bio, avatar_filename, created_at
            FROM Users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()

    user = {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"] or "",
        "role": row["role"],
        "first_name": row["first_name"] or "",
        "last_name": row["last_name"] or "",
        "bio": row["bio"] or "",
        "display_name": format_user_display_name(row),
        "avatar_filename": row["avatar_filename"],
        "avatar_url": f"/uploads/profiles/{row['avatar_filename']}" if row["avatar_filename"] else None,
        "created_at": row["created_at"],
    }
    return user, old_avatar_to_delete


def delete_session(conn: sqlite3.Connection, raw_token: str | None) -> None:
    """Revoke a session on log out."""
    if not raw_token:
        return
    token_hash = hash_session_token(raw_token)
    with immediate_transaction(conn):
        conn.execute("DELETE FROM Sessions WHERE token_hash = ?", (token_hash,))


# ---------------------------------------------------------------------------
# Event Formatting & Validation
# ---------------------------------------------------------------------------


def parse_and_validate_event_form(
    form_data: dict[str, Any],
    tz_name: str,
    now_utc: datetime,
) -> dict[str, Any]:
    """Validate event creation/editing fields on the server."""
    errors: list[str] = []

    title = (form_data.get("title") or "").strip()
    date_str = (form_data.get("date") or "").strip()
    start_time_str = (form_data.get("start_time") or "").strip()
    location = (form_data.get("location") or "").strip()
    location_url = (form_data.get("location_url") or "").strip()
    price_raw = (form_data.get("price_uzs") or "").strip()
    capacity_raw = (form_data.get("capacity") or "").strip()
    description = (form_data.get("description") or "").strip()

    if not title:
        errors.append("Event name is required.")
    elif len(title) > 160:
        errors.append("Event name must be 160 characters or fewer.")

    if not date_str:
        errors.append("Date is required.")
    if not start_time_str:
        errors.append("Start time is required.")

    start_at_utc: str | None = None
    if date_str and start_time_str:
        try:
            start_dt_club = parse_club_date_and_time(date_str, start_time_str, tz_name)
            now_iso = to_utc_iso(now_utc)
            candidate_utc = to_utc_iso(start_dt_club)
            if candidate_utc <= now_iso:
                errors.append(
                    f"Event start date and time must be in the future ({tz_name})."
                )
            else:
                start_at_utc = candidate_utc
        except ValueError:
            errors.append("Please enter a valid date and start time.")

    if not location:
        errors.append("Location is required.")
    elif len(location) > 200:
        errors.append("Location must be 200 characters or fewer.")

    if location_url:
        if len(location_url) > 500:
            errors.append("Location link must be 500 characters or fewer.")
        else:
            parsed_url = urlparse(location_url)
            if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
                errors.append("Location link must be a valid URL starting with https:// or http://.")

    price_uzs: int | None = None
    if price_raw == "":
        errors.append("Price in UZS is required (enter 0 for a free event).")
    else:
        try:
            cleaned_price = price_raw.replace(",", "").replace(" ", "")
            if "." in cleaned_price:
                raise ValueError("Not a whole number")
            parsed_price = int(cleaned_price)
            if parsed_price < 0:
                errors.append("Price in UZS must be 0 or greater.")
            else:
                price_uzs = parsed_price
        except ValueError:
            errors.append("Price in UZS must be a whole number of 0 or greater.")

    capacity: int | None = None
    if capacity_raw == "":
        errors.append("Maximum number of participants is required.")
    else:
        try:
            if "." in capacity_raw:
                raise ValueError("Not a whole number")
            parsed_capacity = int(capacity_raw)
            if parsed_capacity < 1:
                errors.append("Maximum number of participants must be a positive whole number.")
            else:
                capacity = parsed_capacity
        except ValueError:
            errors.append("Maximum number of participants must be a positive whole number.")

    if len(description) > 4000:
        errors.append("Description must be 4,000 characters or fewer.")

    if errors:
        raise ServiceError(errors)

    return {
        "title": title,
        "start_at_utc": start_at_utc,
        "location": location,
        "location_url": location_url,
        "price_uzs": price_uzs,
        "capacity": capacity,
        "description": description,
    }


def enrich_event(
    row: sqlite3.Row,
    tz_name: str,
    currency: str,
    now_utc: datetime,
) -> dict[str, Any]:
    """Attach computed display fields, remaining places, and status labels."""
    data = dict(row)
    now_iso = to_utc_iso(now_utc)
    registered_count = int(data.get("registered_count", 0))
    capacity = int(data["capacity"])
    remaining_places = max(0, capacity - registered_count)

    is_cancelled = data["status"] == "cancelled"
    is_past = (not is_cancelled) and (data["start_at_utc"] <= now_iso)
    is_upcoming = (not is_cancelled) and (data["start_at_utc"] > now_iso)

    if is_cancelled:
        display_status = "Cancelled"
    elif is_past:
        display_status = "Past"
    else:
        display_status = "Upcoming"

    data.update(
        {
            "registered_count": registered_count,
            "remaining_places": remaining_places,
            "is_full": remaining_places == 0,
            "is_cancelled": is_cancelled,
            "is_past": is_past,
            "is_upcoming": is_upcoming,
            "display_status": display_status,
            "is_registered": bool(data.get("is_registered", 0)),
            "date_display": format_event_date(data["start_at_utc"], tz_name),
            "time_display": format_event_time(data["start_at_utc"], tz_name),
            "date_input": format_event_date_input(data["start_at_utc"], tz_name),
            "time_input": format_event_time_input(data["start_at_utc"], tz_name),
            "price_display": format_price_uzs(int(data["price_uzs"]), currency),
            "location_url": (data.get("location_url") or "").strip(),
            "image_url": (
                f"/uploads/events/{data['image_filename']}"
                if data.get("image_filename")
                else None
            ),
            "cancelled_at_display": (
                format_timestamp(data["cancelled_at"], tz_name)
                if data.get("cancelled_at")
                else None
            ),
        }
    )
    return data


# ---------------------------------------------------------------------------
# Event Queries
# ---------------------------------------------------------------------------


_EVENT_SELECT_SQL = """
SELECT
    e.*,
    (SELECT COUNT(*) FROM Registrations r WHERE r.event_id = e.id) AS registered_count,
    EXISTS (
        SELECT 1 FROM Registrations r2 WHERE r2.event_id = e.id AND r2.user_id = ?
    ) AS is_registered
FROM Events e
"""


def list_upcoming_events(
    conn: sqlite3.Connection,
    user_id: int,
    tz_name: str,
    currency: str,
    now_utc: datetime,
) -> list[dict[str, Any]]:
    """Scheduled events with a future start time, ordered soonest to latest."""
    now_iso = to_utc_iso(now_utc)
    rows = conn.execute(
        f"""
        {_EVENT_SELECT_SQL}
        WHERE e.status = 'scheduled' AND e.start_at_utc > ?
        ORDER BY e.start_at_utc ASC, e.id ASC
        """,
        (user_id, now_iso),
    ).fetchall()
    return [enrich_event(r, tz_name, currency, now_utc) for r in rows]


def list_current_events(
    conn: sqlite3.Connection,
    user_id: int,
    tz_name: str,
    currency: str,
    now_utc: datetime,
) -> list[dict[str, Any]]:
    """Non-cancelled scheduled events taking place today in the club time zone."""
    from zoneinfo import ZoneInfo

    now_club = now_utc.astimezone(ZoneInfo(tz_name))
    day_start = now_club.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)
    start_iso = to_utc_iso(day_start)
    end_iso = to_utc_iso(day_end)

    rows = conn.execute(
        f"""
        {_EVENT_SELECT_SQL}
        WHERE e.status = 'scheduled'
          AND e.start_at_utc >= ?
          AND e.start_at_utc < ?
        ORDER BY e.start_at_utc ASC, e.id ASC
        """,
        (user_id, start_iso, end_iso),
    ).fetchall()
    return [enrich_event(r, tz_name, currency, now_utc) for r in rows]


def list_past_events(
    conn: sqlite3.Connection,
    user_id: int,
    tz_name: str,
    currency: str,
    now_utc: datetime,
) -> list[dict[str, Any]]:
    """Non-cancelled events whose start time has passed, ordered most recent to oldest."""
    now_iso = to_utc_iso(now_utc)
    rows = conn.execute(
        f"""
        {_EVENT_SELECT_SQL}
        WHERE e.status = 'scheduled' AND e.start_at_utc <= ?
        ORDER BY e.start_at_utc DESC, e.id DESC
        """,
        (user_id, now_iso),
    ).fetchall()
    return [enrich_event(r, tz_name, currency, now_utc) for r in rows]


def list_my_events(
    conn: sqlite3.Connection,
    user_id: int,
    tz_name: str,
    currency: str,
    now_utc: datetime,
) -> list[dict[str, Any]]:
    """All events the user signed up for, keeping past and cancelled events visible."""
    now_iso = to_utc_iso(now_utc)
    rows = conn.execute(
        """
        SELECT
            e.*,
            (SELECT COUNT(*) FROM Registrations r_all WHERE r_all.event_id = e.id) AS registered_count,
            1 AS is_registered,
            my_r.created_at AS registered_at
        FROM Registrations my_r
        JOIN Events e ON e.id = my_r.event_id
        WHERE my_r.user_id = ?
        ORDER BY
            CASE
                WHEN e.status = 'scheduled' AND e.start_at_utc > ? THEN 0
                ELSE 1
            END ASC,
            CASE
                WHEN e.status = 'scheduled' AND e.start_at_utc > ? THEN e.start_at_utc
                ELSE NULL
            END ASC,
            e.start_at_utc DESC,
            e.id DESC
        """,
        (user_id, now_iso, now_iso),
    ).fetchall()
    return [enrich_event(r, tz_name, currency, now_utc) for r in rows]


def list_all_events_for_admin(
    conn: sqlite3.Connection,
    user_id: int,
    tz_name: str,
    currency: str,
    now_utc: datetime,
) -> list[dict[str, Any]]:
    """All events for the Admin Dashboard, upcoming soonest first, then past/cancelled."""
    now_iso = to_utc_iso(now_utc)
    rows = conn.execute(
        f"""
        {_EVENT_SELECT_SQL}
        ORDER BY
            CASE
                WHEN e.status = 'scheduled' AND e.start_at_utc > ? THEN 0
                WHEN e.status = 'scheduled' THEN 1
                ELSE 2
            END ASC,
            CASE
                WHEN e.status = 'scheduled' AND e.start_at_utc > ? THEN e.start_at_utc
                ELSE NULL
            END ASC,
            e.start_at_utc DESC,
            e.id DESC
        """,
        (user_id, now_iso, now_iso),
    ).fetchall()
    return [enrich_event(r, tz_name, currency, now_utc) for r in rows]


def get_event_detail(
    conn: sqlite3.Connection,
    event_id: int,
    user_id: int,
    tz_name: str,
    currency: str,
    now_utc: datetime,
) -> dict[str, Any] | None:
    """Fetch a single event with live attendance counts and current user's status."""
    row = conn.execute(
        f"""
        {_EVENT_SELECT_SQL}
        WHERE e.id = ?
        """,
        (user_id, event_id),
    ).fetchone()
    if row is None:
        return None
    return enrich_event(row, tz_name, currency, now_utc)


def list_event_participants(conn: sqlite3.Connection, event_id: int, tz_name: str) -> list[dict[str, Any]]:
    """List confirmed participants for an event (visible to members and admins)."""
    rows = conn.execute(
        """
        SELECT u.id, u.username, u.email, u.first_name, u.last_name, u.avatar_filename, u.role, r.created_at
        FROM Registrations r
        JOIN Users u ON u.id = r.user_id
        WHERE r.event_id = ?
        ORDER BY r.created_at ASC, r.id ASC
        """,
        (event_id,),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["email"] = row["email"] or ""
        item["display_name"] = format_user_display_name(row)
        item["avatar_url"] = (
            f"/uploads/profiles/{row['avatar_filename']}" if row["avatar_filename"] else None
        )
        item["registered_at_display"] = format_timestamp(row["created_at"], tz_name)
        result.append(item)
    return result


def get_all_member_emails(conn: sqlite3.Connection) -> list[str]:
    """Return deduplicated valid email addresses of all registered club accounts."""
    rows = conn.execute(
        "SELECT email FROM Users WHERE email IS NOT NULL AND TRIM(email) != ''"
    ).fetchall()
    return sorted({normalize_email(r["email"]) for r in rows if is_valid_email(r["email"])})


def get_admin_emails(conn: sqlite3.Connection) -> list[str]:
    """Return deduplicated valid email addresses of all admin accounts."""
    rows = conn.execute(
        "SELECT email FROM Users WHERE role = 'admin' AND email IS NOT NULL AND TRIM(email) != ''"
    ).fetchall()
    return sorted({normalize_email(r["email"]) for r in rows if is_valid_email(r["email"])})


def list_all_members_for_admin(
    conn: sqlite3.Connection,
    tz_name: str,
) -> list[dict[str, Any]]:
    """Return all registered accounts with profile details, signup counts, and chat stats."""
    rows = conn.execute(
        """
        SELECT
            u.id,
            u.username,
            u.email,
            u.first_name,
            u.last_name,
            u.role,
            u.created_at,
            (SELECT COUNT(*) FROM Registrations r WHERE r.user_id = u.id) AS registered_events_count,
            (SELECT COUNT(*) FROM SupportMessages m WHERE m.member_id = u.id) AS chat_messages_count,
            (
                SELECT COUNT(*) FROM SupportMessages m
                WHERE m.member_id = u.id AND m.sender_role = 'member' AND m.is_read_by_admin = 0
            ) AS unread_chat_count
        FROM Users u
        ORDER BY
            CASE WHEN u.role = 'member' THEN 0 ELSE 1 END,
            u.created_at DESC,
            u.id DESC
        """
    ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        full_name = f"{(row['first_name'] or '').strip()} {(row['last_name'] or '').strip()}".strip()
        result.append(
            {
                "id": row["id"],
                "username": row["username"],
                "email": row["email"] or "",
                "full_name": full_name,
                "display_name": format_user_display_name(row),
                "role": row["role"],
                "role_display": "Admin" if row["role"] == "admin" else "Member",
                "created_at": row["created_at"],
                "created_at_display": format_timestamp(row["created_at"], tz_name),
                "registered_events_count": int(row["registered_events_count"]),
                "chat_messages_count": int(row["chat_messages_count"]),
                "unread_chat_count": int(row["unread_chat_count"]),
            }
        )
    return result


# ---------------------------------------------------------------------------
# Admin Event Mutations & Automatic Notifications
# ---------------------------------------------------------------------------


def create_event(
    conn: sqlite3.Connection,
    admin_user_id: int,
    form_data: dict[str, Any],
    tz_name: str,
    currency: str,
    now_utc: datetime,
    image_filename: str | None = None,
) -> dict[str, Any]:
    """Create a new scheduled event and notify all club members."""
    cleaned = parse_and_validate_event_form(form_data, tz_name, now_utc)
    now_iso = to_utc_iso(now_utc)

    with immediate_transaction(conn):
        cursor = conn.execute(
            """
            INSERT INTO Events (
                title, start_at_utc, location, location_url, price_uzs, capacity, description,
                image_filename, status, created_by, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'scheduled', ?, ?, ?)
            """,
            (
                cleaned["title"],
                cleaned["start_at_utc"],
                cleaned["location"],
                cleaned["location_url"],
                cleaned["price_uzs"],
                cleaned["capacity"],
                cleaned["description"],
                image_filename,
                admin_user_id,
                now_iso,
                now_iso,
            ),
        )
        event_id = int(cursor.lastrowid)

        date_disp = format_event_date(cleaned["start_at_utc"], tz_name)
        time_disp = format_event_time(cleaned["start_at_utc"], tz_name)
        price_disp = format_price_uzs(cleaned["price_uzs"], currency)
        notif_title = f"New Event: {cleaned['title']}"
        notif_message = (
            f"\"{cleaned['title']}\" has been published for {date_disp} at {time_disp} "
            f"({tz_name}) at {cleaned['location']}. Price: {price_disp}."
        )
        link_url = f"/events/{event_id}"

        user_rows = conn.execute("SELECT id, email FROM Users").fetchall()
        conn.executemany(
            """
            INSERT INTO Notifications (user_id, event_id, kind, title, message, link_url, is_read, created_at)
            VALUES (?, ?, 'event_published', ?, ?, ?, 0, ?)
            """,
            [
                (u["id"], event_id, notif_title, notif_message, link_url, now_iso)
                for u in user_rows
            ],
        )
        recipient_emails = sorted(
            {normalize_email(u["email"]) for u in user_rows if is_valid_email(u["email"])}
        )

    event = get_event_detail(conn, event_id, admin_user_id, tz_name, currency, now_utc)
    assert event is not None
    event["email_payload"] = {
        "recipients": recipient_emails,
        "subject": notif_title,
        "body": notif_message,
        "link_path": link_url,
    }
    return event


def update_event(
    conn: sqlite3.Connection,
    event_id: int,
    admin_user_id: int,
    form_data: dict[str, Any],
    tz_name: str,
    currency: str,
    now_utc: datetime,
    new_image_filename: str | None = None,
    remove_image: bool = False,
) -> tuple[dict[str, Any], int, str | None]:
    """Edit an upcoming event and notify registered participants of schedule/location/price changes."""
    cleaned = parse_and_validate_event_form(form_data, tz_name, now_utc)
    now_iso = to_utc_iso(now_utc)
    notified_count = 0
    old_image_to_delete: str | None = None

    with immediate_transaction(conn):
        existing = conn.execute("SELECT * FROM Events WHERE id = ?", (event_id,)).fetchone()
        if existing is None:
            raise ServiceError("Event not found.", status_code=404)
        if existing["status"] == "cancelled":
            raise ServiceError("Cancelled events cannot be edited.")
        if existing["start_at_utc"] <= now_iso:
            raise ServiceError("Past events cannot be edited.")

        confirmed_count = int(
            conn.execute(
                "SELECT COUNT(*) AS cnt FROM Registrations WHERE event_id = ?",
                (event_id,),
            ).fetchone()["cnt"]
        )
        if cleaned["capacity"] < confirmed_count:
            raise ServiceError(
                f"Maximum number of participants cannot be reduced below the number of "
                f"confirmed participants ({confirmed_count})."
            )

        current_image = existing["image_filename"]
        final_image = current_image
        if new_image_filename:
            final_image = new_image_filename
            if current_image and current_image != new_image_filename:
                old_image_to_delete = current_image
        elif remove_image:
            final_image = None
            old_image_to_delete = current_image

        conn.execute(
            """
            UPDATE Events
            SET title = ?, start_at_utc = ?, location = ?, location_url = ?, price_uzs = ?,
                capacity = ?, description = ?, image_filename = ?,
                reminder_sent_at = CASE WHEN start_at_utc != ? THEN NULL ELSE reminder_sent_at END,
                updated_at = ?
            WHERE id = ?
            """,
            (
                cleaned["title"],
                cleaned["start_at_utc"],
                cleaned["location"],
                cleaned["location_url"],
                cleaned["price_uzs"],
                cleaned["capacity"],
                cleaned["description"],
                final_image,
                cleaned["start_at_utc"],
                now_iso,
                event_id,
            ),
        )

        # Detect changes to date, start time, location, or price.
        old_date = format_event_date(existing["start_at_utc"], tz_name)
        new_date = format_event_date(cleaned["start_at_utc"], tz_name)
        old_time = format_event_time(existing["start_at_utc"], tz_name)
        new_time = format_event_time(cleaned["start_at_utc"], tz_name)
        old_location = existing["location"]
        new_location = cleaned["location"]
        old_price = format_price_uzs(int(existing["price_uzs"]), currency)
        new_price = format_price_uzs(int(cleaned["price_uzs"]), currency)

        changes: list[str] = []
        if old_date != new_date:
            changes.append(f"Date: {old_date} -> {new_date}")
        if old_time != new_time:
            changes.append(f"Start time: {old_time} -> {new_time} ({tz_name})")
        if old_location != new_location:
            changes.append(f"Location: {old_location} -> {new_location}")
        if int(existing["price_uzs"]) != int(cleaned["price_uzs"]):
            changes.append(f"Price: {old_price} -> {new_price}")

        email_payload: dict[str, Any] | None = None
        if changes:
            participants = conn.execute(
                """
                SELECT r.user_id, u.email
                FROM Registrations r
                JOIN Users u ON u.id = r.user_id
                WHERE r.event_id = ?
                """,
                (event_id,),
            ).fetchall()
            if participants:
                notif_title = f"Event Updated: {cleaned['title']}"
                change_summary = "; ".join(changes)
                notif_message = (
                    f"Details for \"{cleaned['title']}\" have been updated: {change_summary}."
                )
                link_url = f"/events/{event_id}"
                conn.executemany(
                    """
                    INSERT INTO Notifications (user_id, event_id, kind, title, message, link_url, is_read, created_at)
                    VALUES (?, ?, 'event_updated', ?, ?, ?, 0, ?)
                    """,
                    [
                        (p["user_id"], event_id, notif_title, notif_message, link_url, now_iso)
                        for p in participants
                    ],
                )
                notified_count = len(participants)
                recipient_emails = sorted(
                    {normalize_email(p["email"]) for p in participants if is_valid_email(p["email"])}
                )
                if recipient_emails:
                    email_payload = {
                        "recipients": recipient_emails,
                        "subject": notif_title,
                        "body": notif_message,
                        "link_path": link_url,
                    }

    updated = get_event_detail(conn, event_id, admin_user_id, tz_name, currency, now_utc)
    assert updated is not None
    updated["email_payload"] = email_payload
    return updated, notified_count, old_image_to_delete


def cancel_event(
    conn: sqlite3.Connection,
    event_id: int,
    admin_user_id: int,
    reason: str,
    tz_name: str,
    currency: str,
    now_utc: datetime,
) -> tuple[dict[str, Any], int]:
    """Cancel an upcoming event, close registration, and notify registered participants."""
    clean_reason = (reason or "").strip()
    if len(clean_reason) > 1000:
        raise ServiceError("Cancellation reason must be 1,000 characters or fewer.")

    now_iso = to_utc_iso(now_utc)
    notified_count = 0

    with immediate_transaction(conn):
        existing = conn.execute("SELECT * FROM Events WHERE id = ?", (event_id,)).fetchone()
        if existing is None:
            raise ServiceError("Event not found.", status_code=404)
        if existing["status"] == "cancelled":
            raise ServiceError("This event has already been cancelled.")
        if existing["start_at_utc"] <= now_iso:
            raise ServiceError("Past events cannot be cancelled.")

        conn.execute(
            """
            UPDATE Events
            SET status = 'cancelled',
                cancellation_reason = ?,
                cancelled_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (clean_reason or None, now_iso, now_iso, event_id),
        )

        email_payload: dict[str, Any] | None = None
        participants = conn.execute(
            """
            SELECT r.user_id, u.email
            FROM Registrations r
            JOIN Users u ON u.id = r.user_id
            WHERE r.event_id = ?
            """,
            (event_id,),
        ).fetchall()
        if participants:
            date_disp = format_event_date(existing["start_at_utc"], tz_name)
            time_disp = format_event_time(existing["start_at_utc"], tz_name)
            notif_title = f"Event Cancelled: {existing['title']}"
            notif_message = (
                f"\"{existing['title']}\" scheduled for {date_disp} at {time_disp} "
                f"({tz_name}) has been cancelled."
            )
            if clean_reason:
                notif_message += f" Reason: {clean_reason}"
            link_url = f"/events/{event_id}"

            conn.executemany(
                """
                INSERT INTO Notifications (user_id, event_id, kind, title, message, link_url, is_read, created_at)
                VALUES (?, ?, 'event_cancelled', ?, ?, ?, 0, ?)
                """,
                [
                    (p["user_id"], event_id, notif_title, notif_message, link_url, now_iso)
                    for p in participants
                ],
            )
            notified_count = len(participants)
            recipient_emails = sorted(
                {normalize_email(p["email"]) for p in participants if is_valid_email(p["email"])}
            )
            if recipient_emails:
                email_payload = {
                    "recipients": recipient_emails,
                    "subject": notif_title,
                    "body": notif_message,
                    "link_path": link_url,
                }

    cancelled = get_event_detail(conn, event_id, admin_user_id, tz_name, currency, now_utc)
    assert cancelled is not None
    cancelled["email_payload"] = email_payload
    return cancelled, notified_count


# ---------------------------------------------------------------------------
# Transactional Event Registration & Withdrawal
# ---------------------------------------------------------------------------


def sign_up_for_event(
    conn: sqlite3.Connection,
    event_id: int,
    user_id: int,
    now_utc: datetime,
) -> None:
    """Atomically reserve one place for the user within a database transaction."""
    now_iso = to_utc_iso(now_utc)

    with immediate_transaction(conn):
        event = conn.execute(
            "SELECT id, status, start_at_utc, capacity FROM Events WHERE id = ?",
            (event_id,),
        ).fetchone()
        if event is None:
            raise ServiceError("Event not found.", status_code=404)

        if event["status"] == "cancelled":
            raise ServiceError("Registration is closed because this event has been cancelled.")

        if event["start_at_utc"] <= now_iso:
            raise ServiceError("Registration is closed because this event has already started.")

        existing_reg = conn.execute(
            "SELECT id FROM Registrations WHERE event_id = ? AND user_id = ?",
            (event_id, user_id),
        ).fetchone()
        if existing_reg is not None:
            raise ServiceError("You are already signed up for this event.")

        confirmed_count = int(
            conn.execute(
                "SELECT COUNT(*) AS cnt FROM Registrations WHERE event_id = ?",
                (event_id,),
            ).fetchone()["cnt"]
        )
        if confirmed_count >= int(event["capacity"]):
            raise ServiceError("This event is full. No places are remaining.")

        try:
            conn.execute(
                """
                INSERT INTO Registrations (event_id, user_id, created_at)
                VALUES (?, ?, ?)
                """,
                (event_id, user_id, now_iso),
            )
        except sqlite3.IntegrityError as exc:
            raise ServiceError("You are already signed up for this event.") from exc


def withdraw_from_event(
    conn: sqlite3.Connection,
    event_id: int,
    user_id: int,
    now_utc: datetime,
) -> None:
    """Release the user's reserved place before a scheduled event starts."""
    now_iso = to_utc_iso(now_utc)

    with immediate_transaction(conn):
        event = conn.execute(
            "SELECT id, status, start_at_utc FROM Events WHERE id = ?",
            (event_id,),
        ).fetchone()
        if event is None:
            raise ServiceError("Event not found.", status_code=404)

        if event["status"] == "cancelled":
            raise ServiceError("You cannot withdraw because this event has been cancelled.")

        if event["start_at_utc"] <= now_iso:
            raise ServiceError("You cannot withdraw because this event has already started.")

        cursor = conn.execute(
            "DELETE FROM Registrations WHERE event_id = ? AND user_id = ?",
            (event_id, user_id),
        )
        if cursor.rowcount == 0:
            raise ServiceError("You are not signed up for this event.")


# ---------------------------------------------------------------------------
# Notifications & Announcements
# ---------------------------------------------------------------------------


def send_announcement(
    conn: sqlite3.Connection,
    admin_user_id: int,
    title: str,
    message: str,
    now_utc: datetime,
) -> int:
    """Send a custom announcement to all club members."""
    clean_title = (title or "").strip()
    clean_message = (message or "").strip()

    errors: list[str] = []
    if not clean_title:
        errors.append("Announcement subject is required.")
    elif len(clean_title) > 160:
        errors.append("Announcement subject must be 160 characters or fewer.")

    if not clean_message:
        errors.append("Announcement message is required.")
    elif len(clean_message) > 4000:
        errors.append("Announcement message must be 4,000 characters or fewer.")

    if errors:
        raise ServiceError(errors)

    now_iso = to_utc_iso(now_utc)
    with immediate_transaction(conn):
        user_rows = conn.execute("SELECT id FROM Users").fetchall()
        recipient_count = len(user_rows)

        conn.execute(
            """
            INSERT INTO Announcements (title, message, created_by, recipient_count, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (clean_title, clean_message, admin_user_id, recipient_count, now_iso),
        )

        if user_rows:
            conn.executemany(
                """
                INSERT INTO Notifications (user_id, event_id, kind, title, message, link_url, is_read, created_at)
                VALUES (?, NULL, 'announcement', ?, ?, NULL, 0, ?)
                """,
                [
                    (u["id"], f"Announcement: {clean_title}", clean_message, now_iso)
                    for u in user_rows
                ],
            )

    return recipient_count


def list_user_notifications(
    conn: sqlite3.Connection,
    user_id: int,
    tz_name: str,
) -> list[dict[str, Any]]:
    """Return a user's notifications ordered newest first."""
    rows = conn.execute(
        """
        SELECT id, event_id, kind, title, message, link_url, is_read, read_at, created_at
        FROM Notifications
        WHERE user_id = ?
        ORDER BY created_at DESC, id DESC
        """,
        (user_id,),
    ).fetchall()

    kind_labels = {
        "event_published": "New Event",
        "event_updated": "Event Update",
        "event_cancelled": "Cancellation",
        "announcement": "Announcement",
        "support_message": "Direct Message",
        "event_reminder": "24h Reminder",
    }

    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["is_read"] = bool(row["is_read"])
        item["kind_label"] = kind_labels.get(row["kind"], "Notification")
        item["created_at_display"] = format_timestamp(row["created_at"], tz_name)
        result.append(item)
    return result


def get_unread_notification_count(conn: sqlite3.Connection, user_id: int) -> int:
    """Count unread notifications for a user."""
    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM Notifications WHERE user_id = ? AND is_read = 0",
        (user_id,),
    ).fetchone()
    return int(row["cnt"])


def mark_notification_read(
    conn: sqlite3.Connection,
    user_id: int,
    notification_id: int,
    now_utc: datetime,
) -> bool:
    """Mark a single notification as read for its recipient."""
    now_iso = to_utc_iso(now_utc)
    with immediate_transaction(conn):
        cursor = conn.execute(
            """
            UPDATE Notifications
            SET is_read = 1, read_at = COALESCE(read_at, ?)
            WHERE id = ? AND user_id = ?
            """,
            (now_iso, notification_id, user_id),
        )
    return cursor.rowcount > 0


def mark_all_notifications_read(
    conn: sqlite3.Connection,
    user_id: int,
    now_utc: datetime,
) -> int:
    """Mark all unread notifications as read for a user."""
    now_iso = to_utc_iso(now_utc)
    with immediate_transaction(conn):
        cursor = conn.execute(
            """
            UPDATE Notifications
            SET is_read = 1, read_at = ?
            WHERE user_id = ? AND is_read = 0
            """,
            (now_iso, user_id),
        )
    return int(cursor.rowcount)


def list_recent_announcements(
    conn: sqlite3.Connection,
    tz_name: str,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Return recent announcements for the Admin Dashboard."""
    rows = conn.execute(
        """
        SELECT a.id, a.title, a.message, a.recipient_count, a.created_at, u.username AS author
        FROM Announcements a
        LEFT JOIN Users u ON u.id = a.created_by
        ORDER BY a.created_at DESC, a.id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["created_at_display"] = format_timestamp(row["created_at"], tz_name)
        result.append(item)
    return result


# ---------------------------------------------------------------------------
# Member <-> Admin Event Questions & Per-User Chat Threads
# ---------------------------------------------------------------------------


def send_member_question(
    conn: sqlite3.Connection,
    member_id: int,
    body: str,
    event_id: int | None,
    tz_name: str,
    now_utc: datetime,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Save a member's question to admin and create per-user chat notification."""
    clean_body = (body or "").strip()
    if not clean_body:
        raise ServiceError("Please write a message before sending.")
    if len(clean_body) > 2000:
        raise ServiceError("Message must be 2,000 characters or fewer.")

    now_iso = to_utc_iso(now_utc)
    event_title: str | None = None
    verified_event_id: int | None = None

    with immediate_transaction(conn):
        member_row = conn.execute(
            "SELECT id, username, email, first_name, last_name, role FROM Users WHERE id = ?",
            (member_id,),
        ).fetchone()
        if member_row is None:
            raise ServiceError("Account not found.", status_code=404)

        if event_id is not None:
            ev_row = conn.execute(
                "SELECT id, title FROM Events WHERE id = ?",
                (event_id,),
            ).fetchone()
            if ev_row is not None:
                verified_event_id = int(ev_row["id"])
                event_title = str(ev_row["title"])

        cursor = conn.execute(
            """
            INSERT INTO SupportMessages (
                member_id, sender_id, sender_role, event_id, body,
                is_read_by_admin, is_read_by_member, created_at
            )
            VALUES (?, ?, 'member', ?, ?, 0, 1, ?)
            """,
            (member_id, member_id, verified_event_id, clean_body, now_iso),
        )
        msg_id = int(cursor.lastrowid)

        sender_label = format_user_display_name(member_row)
        if event_title:
            notif_title = f"Question from {sender_label} about {event_title}"
        else:
            notif_title = f"New Message from {sender_label}"
        link_url = f"/admin/messages/{member_id}"

        admin_rows = conn.execute(
            "SELECT id, email FROM Users WHERE role = 'admin'"
        ).fetchall()
        if admin_rows:
            conn.executemany(
                """
                INSERT INTO Notifications (user_id, event_id, kind, title, message, link_url, is_read, created_at)
                VALUES (?, ?, 'support_message', ?, ?, ?, 0, ?)
                """,
                [
                    (a["id"], verified_event_id, notif_title, clean_body, link_url, now_iso)
                    for a in admin_rows
                ],
            )
        admin_emails = sorted(
            {normalize_email(a["email"]) for a in admin_rows if is_valid_email(a["email"])}
        )

    email_payload: dict[str, Any] | None = None
    if admin_emails:
        email_payload = {
            "recipients": admin_emails,
            "subject": notif_title,
            "body": f"{sender_label} sent a question:\n\n{clean_body}",
            "link_path": link_url,
        }

    return (
        {
            "id": msg_id,
            "member_id": member_id,
            "event_id": verified_event_id,
            "event_title": event_title,
            "body": clean_body,
            "created_at_display": format_timestamp(now_iso, tz_name),
        },
        email_payload,
    )


def send_admin_reply(
    conn: sqlite3.Connection,
    admin_id: int,
    member_id: int,
    body: str,
    event_id: int | None,
    tz_name: str,
    now_utc: datetime,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Save an admin reply to a specific member's chat thread and notify that member."""
    clean_body = (body or "").strip()
    if not clean_body:
        raise ServiceError("Please write a reply before sending.")
    if len(clean_body) > 2000:
        raise ServiceError("Reply must be 2,000 characters or fewer.")

    now_iso = to_utc_iso(now_utc)
    verified_event_id: int | None = None
    event_title: str | None = None

    with immediate_transaction(conn):
        member_row = conn.execute(
            "SELECT id, username, email, first_name, last_name FROM Users WHERE id = ?",
            (member_id,),
        ).fetchone()
        if member_row is None:
            raise ServiceError("Member account not found.", status_code=404)

        if event_id is not None:
            ev_row = conn.execute(
                "SELECT id, title FROM Events WHERE id = ?",
                (event_id,),
            ).fetchone()
            if ev_row is not None:
                verified_event_id = int(ev_row["id"])
                event_title = str(ev_row["title"])

        # Mark incoming member messages in this thread as read by admin.
        conn.execute(
            """
            UPDATE SupportMessages
            SET is_read_by_admin = 1
            WHERE member_id = ? AND sender_role = 'member' AND is_read_by_admin = 0
            """,
            (member_id,),
        )

        cursor = conn.execute(
            """
            INSERT INTO SupportMessages (
                member_id, sender_id, sender_role, event_id, body,
                is_read_by_admin, is_read_by_member, created_at
            )
            VALUES (?, ?, 'admin', ?, ?, 1, 0, ?)
            """,
            (member_id, admin_id, verified_event_id, clean_body, now_iso),
        )
        msg_id = int(cursor.lastrowid)

        notif_title = (
            f"Admin Reply about {event_title}" if event_title else "New Reply from Club Admin"
        )
        link_url = "/messages"
        conn.execute(
            """
            INSERT INTO Notifications (user_id, event_id, kind, title, message, link_url, is_read, created_at)
            VALUES (?, ?, 'support_message', ?, ?, ?, 0, ?)
            """,
            (member_id, verified_event_id, notif_title, clean_body, link_url, now_iso),
        )
        member_email = normalize_email(member_row["email"]) if is_valid_email(member_row["email"]) else ""

    email_payload: dict[str, Any] | None = None
    if member_email:
        email_payload = {
            "recipients": [member_email],
            "subject": notif_title,
            "body": f"Club Admin replied to your message:\n\n{clean_body}",
            "link_path": link_url,
        }

    return (
        {
            "id": msg_id,
            "member_id": member_id,
            "event_id": verified_event_id,
            "event_title": event_title,
            "body": clean_body,
            "created_at_display": format_timestamp(now_iso, tz_name),
        },
        email_payload,
    )


def list_member_chat_messages(
    conn: sqlite3.Connection,
    member_id: int,
    tz_name: str,
    *,
    mark_read_for: str | None = None,
) -> list[dict[str, Any]]:
    """Return chronological messages in a member's direct chat with admins."""
    if mark_read_for == "admin":
        with immediate_transaction(conn):
            conn.execute(
                """
                UPDATE SupportMessages
                SET is_read_by_admin = 1
                WHERE member_id = ? AND sender_role = 'member' AND is_read_by_admin = 0
                """,
                (member_id,),
            )
    elif mark_read_for == "member":
        with immediate_transaction(conn):
            conn.execute(
                """
                UPDATE SupportMessages
                SET is_read_by_member = 1
                WHERE member_id = ? AND sender_role = 'admin' AND is_read_by_member = 0
                """,
                (member_id,),
            )

    rows = conn.execute(
        """
        SELECT
            m.id,
            m.member_id,
            m.sender_id,
            m.sender_role,
            m.event_id,
            m.body,
            m.created_at,
            u.username AS sender_username,
            u.email AS sender_email,
            u.first_name AS sender_first_name,
            u.last_name AS sender_last_name,
            e.title AS event_title
        FROM SupportMessages m
        JOIN Users u ON u.id = m.sender_id
        LEFT JOIN Events e ON e.id = m.event_id
        WHERE m.member_id = ?
        ORDER BY m.created_at ASC, m.id ASC
        """,
        (member_id,),
    ).fetchall()

    messages: list[dict[str, Any]] = []
    for row in rows:
        full_name = f"{(row['sender_first_name'] or '').strip()} {(row['sender_last_name'] or '').strip()}".strip()
        if row["sender_role"] == "admin":
            sender_display = full_name or "Club Admin"
        else:
            sender_display = full_name or row["sender_email"] or row["sender_username"]
        messages.append(
            {
                "id": row["id"],
                "member_id": row["member_id"],
                "sender_id": row["sender_id"],
                "sender_role": row["sender_role"],
                "sender_display": sender_display,
                "event_id": row["event_id"],
                "event_title": row["event_title"] or "",
                "body": row["body"],
                "created_at": row["created_at"],
                "created_at_display": format_timestamp(row["created_at"], tz_name),
            }
        )
    return messages


def list_admin_chat_threads(
    conn: sqlite3.Connection,
    tz_name: str,
) -> list[dict[str, Any]]:
    """Return one chat conversation summary per user who has messaged the club."""
    rows = conn.execute(
        """
        SELECT
            u.id AS member_id,
            u.username,
            u.email,
            u.first_name,
            u.last_name,
            u.role,
            COUNT(m.id) AS message_count,
            SUM(CASE WHEN m.sender_role = 'member' AND m.is_read_by_admin = 0 THEN 1 ELSE 0 END) AS unread_count,
            MAX(m.id) AS last_message_id
        FROM SupportMessages m
        JOIN Users u ON u.id = m.member_id
        GROUP BY u.id
        ORDER BY
            SUM(CASE WHEN m.sender_role = 'member' AND m.is_read_by_admin = 0 THEN 1 ELSE 0 END) DESC,
            MAX(m.created_at) DESC,
            MAX(m.id) DESC
        """
    ).fetchall()

    threads: list[dict[str, Any]] = []
    for row in rows:
        last_msg = conn.execute(
            """
            SELECT m.body, m.sender_role, m.created_at, m.event_id, e.title AS event_title
            FROM SupportMessages m
            LEFT JOIN Events e ON e.id = m.event_id
            WHERE m.id = ?
            """,
            (row["last_message_id"],),
        ).fetchone()
        preview_raw = (last_msg["body"] or "").strip() if last_msg else ""
        preview = preview_raw if len(preview_raw) <= 85 else preview_raw[:82] + "..."
        threads.append(
            {
                "member_id": row["member_id"],
                "username": row["username"],
                "email": row["email"] or "",
                "display_name": format_user_display_name(row),
                "message_count": int(row["message_count"]),
                "unread_count": int(row["unread_count"] or 0),
                "last_body": preview,
                "last_sender_role": last_msg["sender_role"] if last_msg else "member",
                "last_event_title": (last_msg["event_title"] or "") if last_msg else "",
                "last_at_display": format_timestamp(last_msg["created_at"], tz_name) if last_msg else "",
            }
        )
    return threads


def get_admin_unread_chat_count(conn: sqlite3.Connection) -> int:
    """Count unread incoming member messages across all chat threads."""
    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM SupportMessages WHERE sender_role = 'member' AND is_read_by_admin = 0"
    ).fetchone()
    return int(row["cnt"])


def get_member_unread_chat_count(conn: sqlite3.Connection, member_id: int) -> int:
    """Count unread admin replies for a specific member."""
    row = conn.execute(
        """
        SELECT COUNT(*) AS cnt FROM SupportMessages
        WHERE member_id = ? AND sender_role = 'admin' AND is_read_by_member = 0
        """,
        (member_id,),
    ).fetchone()
    return int(row["cnt"])


# ---------------------------------------------------------------------------
# Past Events Recap Posts (Photos + Captions)
# ---------------------------------------------------------------------------


def create_event_post(
    conn: sqlite3.Connection,
    admin_user_id: int,
    title: str,
    caption: str,
    event_id: int | None,
    photo_filenames: list[str],
    tz_name: str,
    now_utc: datetime,
) -> dict[str, Any]:
    """Publish a photo & caption recap post shown in the Past Events section."""
    clean_title = (title or "").strip()
    clean_caption = (caption or "").strip()
    errors: list[str] = []

    if not clean_title:
        errors.append("Post title is required.")
    elif len(clean_title) > 180:
        errors.append("Post title must be 180 characters or fewer.")

    if len(clean_caption) > 4000:
        errors.append("Caption must be 4,000 characters or fewer.")

    if not clean_caption and not photo_filenames:
        errors.append("Please add at least one photo or write a caption for the post.")

    if errors:
        raise ServiceError(errors)

    now_iso = to_utc_iso(now_utc)
    verified_event_id: int | None = None

    with immediate_transaction(conn):
        if event_id is not None:
            ev_row = conn.execute(
                "SELECT id FROM Events WHERE id = ?",
                (event_id,),
            ).fetchone()
            if ev_row is not None:
                verified_event_id = int(ev_row["id"])

        cursor = conn.execute(
            """
            INSERT INTO EventPosts (event_id, title, caption, created_by, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (verified_event_id, clean_title, clean_caption, admin_user_id, now_iso),
        )
        post_id = int(cursor.lastrowid)

        if photo_filenames:
            conn.executemany(
                """
                INSERT INTO EventPostPhotos (post_id, image_filename, sort_order, created_at)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (post_id, fname, idx, now_iso)
                    for idx, fname in enumerate(photo_filenames)
                ],
            )

    posts = list_event_posts(conn, tz_name, post_id=post_id)
    assert posts
    return posts[0]


def list_event_posts(
    conn: sqlite3.Connection,
    tz_name: str,
    *,
    event_id: int | None = None,
    post_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return event recap posts with their attached photo galleries, newest first."""
    where_clauses: list[str] = []
    params: list[Any] = []
    if event_id is not None:
        where_clauses.append("p.event_id = ?")
        params.append(event_id)
    if post_id is not None:
        where_clauses.append("p.id = ?")
        params.append(post_id)

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    rows = conn.execute(
        f"""
        SELECT
            p.id,
            p.event_id,
            p.title,
            p.caption,
            p.created_at,
            u.username AS author_username,
            u.email AS author_email,
            u.first_name AS author_first_name,
            u.last_name AS author_last_name,
            e.title AS event_title,
            e.start_at_utc AS event_start_at_utc
        FROM EventPosts p
        LEFT JOIN Users u ON u.id = p.created_by
        LEFT JOIN Events e ON e.id = p.event_id
        {where_sql}
        ORDER BY p.created_at DESC, p.id DESC
        """,
        params,
    ).fetchall()

    if not rows:
        return []

    post_ids = [int(r["id"]) for r in rows]
    placeholders = ",".join("?" for _ in post_ids)
    photo_rows = conn.execute(
        f"""
        SELECT post_id, image_filename
        FROM EventPostPhotos
        WHERE post_id IN ({placeholders})
        ORDER BY sort_order ASC, id ASC
        """,
        post_ids,
    ).fetchall()

    photos_by_post: dict[int, list[str]] = {pid: [] for pid in post_ids}
    for pr in photo_rows:
        photos_by_post[int(pr["post_id"])].append(f"/uploads/posts/{pr['image_filename']}")

    result: list[dict[str, Any]] = []
    for row in rows:
        full_name = f"{(row['author_first_name'] or '').strip()} {(row['author_last_name'] or '').strip()}".strip()
        author_display = full_name or row["author_email"] or row["author_username"] or "Club Admin"
        result.append(
            {
                "id": row["id"],
                "event_id": row["event_id"],
                "event_title": row["event_title"] or "",
                "event_date_display": (
                    format_event_date(row["event_start_at_utc"], tz_name)
                    if row["event_start_at_utc"]
                    else ""
                ),
                "title": row["title"],
                "caption": row["caption"],
                "author_display": author_display,
                "photos": photos_by_post.get(int(row["id"]), []),
                "created_at": row["created_at"],
                "created_at_display": format_timestamp(row["created_at"], tz_name),
            }
        )
    return result


def delete_event_post(conn: sqlite3.Connection, post_id: int) -> list[str]:
    """Delete a recap post and return its photo filenames for disk cleanup."""
    with immediate_transaction(conn):
        existing = conn.execute("SELECT id FROM EventPosts WHERE id = ?", (post_id,)).fetchone()
        if existing is None:
            raise ServiceError("Post not found.", status_code=404)
        photo_rows = conn.execute(
            "SELECT image_filename FROM EventPostPhotos WHERE post_id = ?",
            (post_id,),
        ).fetchall()
        filenames = [str(r["image_filename"]) for r in photo_rows]
        conn.execute("DELETE FROM EventPosts WHERE id = ?", (post_id,))
    return filenames


# ---------------------------------------------------------------------------
# Automated 1-Day-Before Event Email & In-App Reminders (to Everyone)
# ---------------------------------------------------------------------------


def process_due_event_reminders(
    conn: sqlite3.Connection,
    tz_name: str,
    currency: str,
    now_utc: datetime,
) -> list[dict[str, Any]]:
    """Find scheduled events starting within 24 hours that haven't sent reminders yet.

    Atomically marks each event as reminded, creates in-app reminder notifications
    for every club account, and returns email payloads ready for dispatch_emails().
    """
    now_iso = to_utc_iso(now_utc)
    window_end_iso = to_utc_iso(now_utc + timedelta(hours=24))

    candidates = conn.execute(
        """
        SELECT id FROM Events
        WHERE status = 'scheduled'
          AND reminder_sent_at IS NULL
          AND start_at_utc > ?
          AND start_at_utc <= ?
        ORDER BY start_at_utc ASC, id ASC
        """,
        (now_iso, window_end_iso),
    ).fetchall()

    email_payloads: list[dict[str, Any]] = []
    for cand in candidates:
        event_id = int(cand["id"])
        with immediate_transaction(conn):
            ev = conn.execute(
                """
                SELECT id, title, start_at_utc, location, location_url, price_uzs, status, reminder_sent_at
                FROM Events
                WHERE id = ?
                """,
                (event_id,),
            ).fetchone()
            if (
                ev is None
                or ev["status"] != "scheduled"
                or ev["reminder_sent_at"] is not None
                or ev["start_at_utc"] <= now_iso
                or ev["start_at_utc"] > window_end_iso
            ):
                continue

            conn.execute(
                "UPDATE Events SET reminder_sent_at = ? WHERE id = ?",
                (now_iso, event_id),
            )

            date_disp = format_event_date(ev["start_at_utc"], tz_name)
            time_disp = format_event_time(ev["start_at_utc"], tz_name)
            price_disp = format_price_uzs(int(ev["price_uzs"]), currency)

            notif_title = f"Reminder (Tomorrow): {ev['title']}"
            notif_message = (
                f"Reminder: \"{ev['title']}\" is coming up on {date_disp} at {time_disp} "
                f"({tz_name}) at {ev['location']}. Price: {price_disp}."
            )
            if (ev["location_url"] or "").strip():
                notif_message += f" Map: {ev['location_url'].strip()}"
            link_url = f"/events/{event_id}"

            user_rows = conn.execute("SELECT id, email FROM Users").fetchall()
            if user_rows:
                conn.executemany(
                    """
                    INSERT INTO Notifications (user_id, event_id, kind, title, message, link_url, is_read, created_at)
                    VALUES (?, ?, 'event_reminder', ?, ?, ?, 0, ?)
                    """,
                    [
                        (u["id"], event_id, notif_title, notif_message, link_url, now_iso)
                        for u in user_rows
                    ],
                )

            recipient_emails = sorted(
                {normalize_email(u["email"]) for u in user_rows if is_valid_email(u["email"])}
            )
            if recipient_emails:
                email_payloads.append(
                    {
                        "event_id": event_id,
                        "recipients": recipient_emails,
                        "subject": notif_title,
                        "body": notif_message,
                        "link_path": link_url,
                    }
                )

    return email_payloads
