"""Command-line utilities for initializing the database and creating admin accounts."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import load_config
from app.db import get_connection, immediate_transaction, init_db
from app.services import ServiceError, register_user
from app.time_utils import get_now_utc, to_utc_iso


def cmd_init_db(_args: argparse.Namespace) -> int:
    config = load_config()
    init_db(config["DATABASE_PATH"])
    print(f"Database initialized at: {config['DATABASE_PATH']}")
    return 0


def cmd_create_admin(args: argparse.Namespace) -> int:
    config = load_config()
    init_db(config["DATABASE_PATH"])

    username = (args.username or "").strip()
    if not username:
        username = input("Admin email or username: ").strip()

    email = (getattr(args, "email", None) or "").strip() or None

    password = args.password
    if password is None:
        password = getpass.getpass("Admin password (at least 6 characters): ")
        confirm = getpass.getpass("Confirm admin password: ")
        if password != confirm:
            print("Error: Passwords do not match.", file=sys.stderr)
            return 1

    conn = get_connection(config["DATABASE_PATH"])
    try:
        user = register_user(
            conn,
            username=username,
            email=email,
            password=password,
            now_utc=get_now_utc(),
            role="admin",
        )
    except ServiceError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return 1
    finally:
        conn.close()

    print(f"Admin account '{user['username']}' created successfully.")
    return 0


def cmd_ensure_admin(_args: argparse.Namespace) -> int:
    """Create the initial admin from environment variables if no admin exists yet."""
    config = load_config()
    init_db(config["DATABASE_PATH"])

    conn = get_connection(config["DATABASE_PATH"])
    try:
        existing_admin = conn.execute(
            "SELECT username FROM Users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is not None:
            print(f"Admin account already exists ('{existing_admin['username']}'); skipping bootstrap.")
            return 0

        username = os.environ.get("INITIAL_ADMIN_USERNAME", "").strip()
        email = os.environ.get("INITIAL_ADMIN_EMAIL", "").strip() or None
        password = os.environ.get("INITIAL_ADMIN_PASSWORD", "")
        if not username or not password:
            print("No INITIAL_ADMIN_USERNAME / INITIAL_ADMIN_PASSWORD configured; skipping bootstrap.")
            return 0

        user = register_user(
            conn,
            username=username,
            email=email,
            password=password,
            now_utc=get_now_utc(),
            role="admin",
        )
        print(f"Initial admin account '{user['username']}' created from environment variables.")
        return 0
    except ServiceError as exc:
        print(f"Error creating initial admin: {exc.message}", file=sys.stderr)
        return 1
    finally:
        conn.close()


def cmd_seed_demo(_args: argparse.Namespace) -> int:
    config = load_config()
    init_db(config["DATABASE_PATH"])
    tz = ZoneInfo(config["CLUB_TIMEZONE"])
    now_utc = get_now_utc()
    now_club = now_utc.astimezone(tz)
    now_iso = to_utc_iso(now_utc)

    conn = get_connection(config["DATABASE_PATH"])
    try:
        existing_titles = {
            row["title"] for row in conn.execute("SELECT title FROM Events").fetchall()
        }

        admin_row = conn.execute("SELECT id FROM Users WHERE role = 'admin' LIMIT 1").fetchone()
        admin_id = admin_row["id"] if admin_row else None

        uploads_events = Path(config["UPLOAD_FOLDER"]) / "events"
        uploads_events.mkdir(parents=True, exist_ok=True)
        seed_assets = Path(__file__).resolve().parent / "app" / "seed_assets"

        def _img(name: str) -> str | None:
            target = uploads_events / name
            if not target.is_file():
                bundled = seed_assets / name
                if bundled.is_file():
                    target.write_bytes(bundled.read_bytes())
            return name if target.is_file() else None

        today_evening = now_club.replace(hour=18, minute=30, second=0, microsecond=0)
        if today_evening <= now_club:
            today_evening = (now_club + timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)

        demo_events = [
            (
                "Botanical Sketch & Coffee Club",
                to_utc_iso(today_evening),
                "Horizon Studio Lounge, Mirabad",
                0,
                18,
                "Bring your favorite sketchbook or borrow markers and watercolors from our studio shelf. Freshly brewed coffee and matcha are available while we sketch seasonal plants and swap creative tips.",
                _img("horizon_sketch_meetup.jpg"),
            ),
            (
                "Canvas Tote & Poster Studio",
                to_utc_iso((now_club + timedelta(days=3)).replace(hour=15, minute=0, second=0, microsecond=0)),
                "Art Workshop Room 204, Tashkent",
                45000,
                16,
                "Design and hand-paint your own bold tote bag or graphic print poster with fellow club members. Blank canvas bags, acrylic fabric paints, and brushes are included in the materials fee.",
                _img("horizon_tote_workshop.jpg"),
            ),
            (
                "Rooftop Board Games & Tea Social",
                to_utc_iso((now_club + timedelta(days=8)).replace(hour=19, minute=0, second=0, microsecond=0)),
                "Garden Terrace, Central Hub",
                25000,
                20,
                "Unwind with modern strategy and party board games, hot tea, and light snacks. Newcomers and solo attendees are welcome—we rotate tables every round so everyone meets new friends.",
                _img("horizon_board_game_night.jpg"),
            ),
            (
                "Autumn Photography Walk",
                to_utc_iso((now_club - timedelta(days=7)).replace(hour=16, minute=0, second=0, microsecond=0)),
                "Anhor Canal Promenade",
                0,
                24,
                "A relaxed golden-hour photo walk exploring street colors, shadows, and architecture around the canal, followed by an informal photo-sharing meetup.",
                None,
            ),
        ]

        added = 0
        with immediate_transaction(conn):
            for title, start_iso, loc, price, cap, desc, img in demo_events:
                if title in existing_titles:
                    continue
                conn.execute(
                    """
                    INSERT INTO Events (
                        title, start_at_utc, location, price_uzs, capacity, description,
                        image_filename, status, created_by, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'scheduled', ?, ?, ?)
                    """,
                    (title, start_iso, loc, price, cap, desc, img, admin_id, now_iso, now_iso),
                )
                added += 1

            if admin_id is not None:
                conn.execute(
                    """
                    UPDATE Users
                    SET first_name = CASE WHEN first_name = '' THEN 'Horizon' ELSE first_name END,
                        last_name = CASE WHEN last_name = '' THEN 'Organizer' ELSE last_name END,
                        bio = CASE WHEN bio = '' THEN 'Community organizer hosting creative workshops, design meetups, and weekly socials at Horizon Club.' ELSE bio END
                    WHERE id = ?
                    """,
                    (admin_id,),
                )
    finally:
        conn.close()

    print(f"Seeded {added} Horizon Club demo event(s) successfully.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Management CLI for the Club Event Management website."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser(
        "init-db",
        help="Initialize the SQLite database tables.",
    )
    init_parser.set_defaults(func=cmd_init_db)

    admin_parser = subparsers.add_parser(
        "create-admin",
        help="Create an Admin user account.",
    )
    admin_parser.add_argument(
        "--username",
        help="Unique email or username for the admin account.",
    )
    admin_parser.add_argument(
        "--email",
        help="Optional email address for receiving admin alerts.",
    )
    admin_parser.add_argument(
        "--password",
        help="Password for the admin account (at least 6 characters). Prompts securely if omitted.",
    )
    admin_parser.set_defaults(func=cmd_create_admin)

    ensure_parser = subparsers.add_parser(
        "ensure-admin",
        help="Create the first Admin from INITIAL_ADMIN_USERNAME and INITIAL_ADMIN_PASSWORD if none exists.",
    )
    ensure_parser.set_defaults(func=cmd_ensure_admin)

    seed_parser = subparsers.add_parser(
        "seed-demo",
        help="Populate sample club events if the database currently has none.",
    )
    seed_parser.set_defaults(func=cmd_seed_demo)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
