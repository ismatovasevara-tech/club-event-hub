"""SQLite database connection, schema initialization, and transaction helpers."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS Users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('member', 'admin')) DEFAULT 'member',
    first_name TEXT NOT NULL DEFAULT '',
    last_name TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    avatar_filename TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS Sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS Events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    start_at_utc TEXT NOT NULL,
    location TEXT NOT NULL,
    location_url TEXT NOT NULL DEFAULT '',
    price_uzs INTEGER NOT NULL CHECK (price_uzs >= 0),
    capacity INTEGER NOT NULL CHECK (capacity >= 1),
    description TEXT NOT NULL DEFAULT '',
    image_filename TEXT,
    status TEXT NOT NULL CHECK (status IN ('scheduled', 'cancelled')) DEFAULT 'scheduled',
    cancellation_reason TEXT,
    cancelled_at TEXT,
    reminder_sent_at TEXT,
    created_by INTEGER REFERENCES Users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS Registrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES Events(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    UNIQUE (event_id, user_id)
);

CREATE TABLE IF NOT EXISTS Notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
    event_id INTEGER REFERENCES Events(id) ON DELETE SET NULL,
    kind TEXT NOT NULL CHECK (kind IN ('event_published', 'event_updated', 'event_cancelled', 'announcement', 'support_message', 'event_reminder')),
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    link_url TEXT,
    is_read INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
    read_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS Announcements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    created_by INTEGER REFERENCES Users(id) ON DELETE SET NULL,
    recipient_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS SupportMessages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
    sender_id INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
    sender_role TEXT NOT NULL CHECK (sender_role IN ('member', 'admin')),
    event_id INTEGER REFERENCES Events(id) ON DELETE SET NULL,
    body TEXT NOT NULL,
    is_read_by_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_read_by_admin IN (0, 1)),
    is_read_by_member INTEGER NOT NULL DEFAULT 0 CHECK (is_read_by_member IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS EventPosts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER REFERENCES Events(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    caption TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES Users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS EventPostPhotos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER NOT NULL REFERENCES EventPosts(id) ON DELETE CASCADE,
    image_filename TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON Sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON Sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_events_status_start ON Events(status, start_at_utc);
CREATE INDEX IF NOT EXISTS idx_registrations_user ON Registrations(user_id);
CREATE INDEX IF NOT EXISTS idx_registrations_event ON Registrations(event_id);
CREATE INDEX IF NOT EXISTS idx_notifications_user_created ON Notifications(user_id, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_user_unread ON Notifications(user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_support_messages_member ON SupportMessages(member_id, created_at ASC, id ASC);
CREATE INDEX IF NOT EXISTS idx_support_messages_admin_unread ON SupportMessages(is_read_by_admin, member_id);
CREATE INDEX IF NOT EXISTS idx_event_posts_created ON EventPosts(created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_event_post_photos_post ON EventPostPhotos(post_id, sort_order ASC, id ASC);
"""


def get_connection(db_path: str) -> sqlite3.Connection:
    """Open a SQLite connection configured for safe concurrent transactions."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def immediate_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Acquire an immediate write lock before reading/writing to prevent race conditions."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _migrate_notifications_kind_check(conn: sqlite3.Connection) -> None:
    """Upgrade legacy Notifications CHECK constraint to allow 'support_message' and 'event_reminder'."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'Notifications'"
    ).fetchone()
    existing_sql = (row["sql"] or "") if row else ""
    if row is None or ("support_message" in existing_sql and "event_reminder" in existing_sql):
        return

    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        with immediate_transaction(conn):
            conn.execute(
                """
                CREATE TABLE Notifications_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES Users(id) ON DELETE CASCADE,
                    event_id INTEGER REFERENCES Events(id) ON DELETE SET NULL,
                    kind TEXT NOT NULL CHECK (
                        kind IN ('event_published', 'event_updated', 'event_cancelled', 'announcement', 'support_message', 'event_reminder')
                    ),
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    link_url TEXT,
                    is_read INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
                    read_at TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                INSERT INTO Notifications_new (id, user_id, event_id, kind, title, message, link_url, is_read, read_at, created_at)
                SELECT id, user_id, event_id, kind, title, message, link_url, is_read, read_at, created_at
                FROM Notifications
                """
            )
            conn.execute("DROP TABLE Notifications")
            conn.execute("ALTER TABLE Notifications_new RENAME TO Notifications")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_notifications_user_created ON Notifications(user_id, created_at DESC, id DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_notifications_user_unread ON Notifications(user_id, is_read)"
            )
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def init_db(db_path: str) -> None:
    """Initialize all database tables, indexes, and additive schema migrations idempotently."""
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        _migrate_notifications_kind_check(conn)
        _ensure_column(conn, "Users", "email", "TEXT")
        _ensure_column(conn, "Users", "first_name", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "Users", "last_name", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "Users", "bio", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "Users", "avatar_filename", "TEXT")
        _ensure_column(conn, "Events", "image_filename", "TEXT")
        _ensure_column(conn, "Events", "location_url", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "Events", "reminder_sent_at", "TEXT")
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_unique
            ON Users(email COLLATE NOCASE)
            WHERE email IS NOT NULL AND email != ''
            """
        )
        # Backfill email for any existing accounts whose username is already an email address.
        conn.execute(
            """
            UPDATE Users
            SET email = lower(username)
            WHERE (email IS NULL OR email = '') AND instr(username, '@') > 1
            """
        )
    finally:
        conn.close()
