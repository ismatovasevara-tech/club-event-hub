"""Core business logic for users, sessions, events, attendance, and notifications."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Any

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


def validate_registration_input(username: str, password: str) -> tuple[str, list[str]]:
    """Validate username and password requirements on the server."""
    errors: list[str] = []
    clean_username = (username or "").strip()

    if not clean_username:
        errors.append("Username is required.")
    elif len(clean_username) > 64:
        errors.append("Username must be 64 characters or fewer.")

    if not password or len(password) < 6:
        errors.append("Password must be at least 6 characters long.")

    return clean_username, errors


def register_user(
    conn: sqlite3.Connection,
    username: str,
    password: str,
    now_utc: datetime,
    role: str = "member",
) -> dict[str, Any]:
    """Create a new user account with a salted Argon2id password hash."""
    if role not in ("member", "admin"):
        raise ServiceError("Invalid account role.")

    clean_username, errors = validate_registration_input(username, password)
    if errors:
        raise ServiceError(errors)

    password_hash = hash_password(password)
    created_at = to_utc_iso(now_utc)

    with immediate_transaction(conn):
        existing = conn.execute(
            "SELECT id FROM Users WHERE username = ?",
            (clean_username,),
        ).fetchone()
        if existing is not None:
            raise ServiceError("That username is already taken. Please choose another.")

        try:
            cursor = conn.execute(
                """
                INSERT INTO Users (username, password_hash, role, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (clean_username, password_hash, role, created_at),
            )
        except sqlite3.IntegrityError as exc:
            raise ServiceError(
                "That username is already taken. Please choose another."
            ) from exc

        user_id = cursor.lastrowid
        row = conn.execute(
            "SELECT id, username, role, created_at FROM Users WHERE id = ?",
            (user_id,),
        ).fetchone()
        return dict(row)


def authenticate_user(
    conn: sqlite3.Connection,
    username: str,
    password: str,
) -> dict[str, Any] | None:
    """Look up a user by username and verify the submitted password hash."""
    clean_username = (username or "").strip()
    if not clean_username or not password:
        return None

    row = conn.execute(
        "SELECT id, username, password_hash, role, created_at FROM Users WHERE username = ?",
        (clean_username,),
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
        SELECT u.id, u.username, u.role, u.first_name, u.last_name, u.bio,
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
        "role": row["role"],
        "first_name": row["first_name"] or "",
        "last_name": row["last_name"] or "",
        "bio": row["bio"] or "",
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
) -> tuple[dict[str, Any], str | None]:
    """Update a user's profile fields and optional avatar, returning (user, old_avatar_to_delete)."""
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
    if errors:
        raise ServiceError(errors)

    old_avatar_to_delete: str | None = None
    with immediate_transaction(conn):
        existing = conn.execute(
            "SELECT id, username, role, avatar_filename, created_at FROM Users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if existing is None:
            raise ServiceError("User account not found.", status_code=404)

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
            SET first_name = ?, last_name = ?, bio = ?, avatar_filename = ?
            WHERE id = ?
            """,
            (clean_first, clean_last, clean_bio, final_avatar, user_id),
        )

        row = conn.execute(
            """
            SELECT id, username, role, first_name, last_name, bio, avatar_filename, created_at
            FROM Users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()

    user = {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "first_name": row["first_name"] or "",
        "last_name": row["last_name"] or "",
        "bio": row["bio"] or "",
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
    """List confirmed participants for an event (admin view)."""
    rows = conn.execute(
        """
        SELECT u.id, u.username, u.role, r.created_at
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
        item["registered_at_display"] = format_timestamp(row["created_at"], tz_name)
        result.append(item)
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
                title, start_at_utc, location, price_uzs, capacity, description,
                image_filename, status, created_by, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'scheduled', ?, ?, ?)
            """,
            (
                cleaned["title"],
                cleaned["start_at_utc"],
                cleaned["location"],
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

        user_rows = conn.execute("SELECT id FROM Users").fetchall()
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

    event = get_event_detail(conn, event_id, admin_user_id, tz_name, currency, now_utc)
    assert event is not None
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
            SET title = ?, start_at_utc = ?, location = ?, price_uzs = ?,
                capacity = ?, description = ?, image_filename = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                cleaned["title"],
                cleaned["start_at_utc"],
                cleaned["location"],
                cleaned["price_uzs"],
                cleaned["capacity"],
                cleaned["description"],
                final_image,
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

        if changes:
            participants = conn.execute(
                "SELECT user_id FROM Registrations WHERE event_id = ?",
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

    updated = get_event_detail(conn, event_id, admin_user_id, tz_name, currency, now_utc)
    assert updated is not None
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

        participants = conn.execute(
            "SELECT user_id FROM Registrations WHERE event_id = ?",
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

    cancelled = get_event_detail(conn, event_id, admin_user_id, tz_name, currency, now_utc)
    assert cancelled is not None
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
