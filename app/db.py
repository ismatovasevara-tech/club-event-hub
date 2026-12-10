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
    price_uzs INTEGER NOT NULL CHECK (price_uzs >= 0),
    capacity INTEGER NOT NULL CHECK (capacity >= 1),
    description TEXT NOT NULL DEFAULT '',
    image_filename TEXT,
    status TEXT NOT NULL CHECK (status IN ('scheduled', 'cancelled')) DEFAULT 'scheduled',
    cancellation_reason TEXT,
    cancelled_at TEXT,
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
    kind TEXT NOT NULL CHECK (kind IN ('event_published', 'event_updated', 'event_cancelled', 'announcement')),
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

CREATE INDEX IF NOT EXISTS idx_sessions_user ON Sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON Sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_events_status_start ON Events(status, start_at_utc);
CREATE INDEX IF NOT EXISTS idx_registrations_user ON Registrations(user_id);
CREATE INDEX IF NOT EXISTS idx_registrations_event ON Registrations(event_id);
CREATE INDEX IF NOT EXISTS idx_notifications_user_created ON Notifications(user_id, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_user_unread ON Notifications(user_id, is_read);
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


def init_db(db_path: str) -> None:
    """Initialize all database tables, indexes, and additive schema migrations idempotently."""
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        _ensure_column(conn, "Users", "first_name", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "Users", "last_name", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "Users", "bio", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "Users", "avatar_filename", "TEXT")
        _ensure_column(conn, "Events", "image_filename", "TEXT")
    finally:
        conn.close()
