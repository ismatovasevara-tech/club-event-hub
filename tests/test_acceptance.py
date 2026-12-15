"""Comprehensive acceptance tests for the Club Event Management website."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from app import create_app, run_due_event_reminders
from app.db import get_connection
from app.services import register_user, sign_up_for_event, ServiceError

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response.")
    return match.group(1)


class ClubEventAcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmpdir.name) / "club_test.db")
        self.current_time = datetime(2026, 12, 20, 10, 0, 0, tzinfo=timezone.utc)  # 15:00 Asia/Tashkent

        self.sent_emails: list[dict] = []
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "CLUB_NAME": "Samarkand Chess Club",
                "CLUB_CATEGORY": "Academic",
                "CLUB_TIMEZONE": "Asia/Tashkent",
                "CLUB_CURRENCY": "UZS",
                "APP_BASE_URL": "https://horizon-club.example.com",
                "EMAIL_SENDER": lambda recipients, subject, body: self.sent_emails.append(
                    {"recipients": recipients, "subject": subject, "body": body}
                ),
                "NOW_PROVIDER": lambda: self.current_time,
            }
        )

        # Create initial admin account directly (same service used by manage.py create-admin).
        conn = get_connection(self.db_path)
        try:
            self.admin = register_user(conn, "clubadmin", "adminpass123", self.current_time, role="admin")
        finally:
            conn.close()

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _login(self, client, email: str, password: str):
        page = client.get("/login")
        csrf = _extract_csrf(page.get_data(as_text=True))
        return client.post(
            "/login",
            data={"email": email, "password": password, "csrf_token": csrf},
            follow_redirects=False,
        )

    def _register(self, client, email: str, password: str, extra: dict | None = None):
        page = client.get("/register")
        csrf = _extract_csrf(page.get_data(as_text=True))
        payload = {"email": email, "password": password, "csrf_token": csrf}
        if extra:
            payload.update(extra)
        return client.post("/register", data=payload, follow_redirects=False)

    # ------------------------------------------------------------------
    # 1. Authentication, registration validation, Argon2id, and RBAC
    # ------------------------------------------------------------------
    def test_visitor_gate_registration_validation_and_rbac(self) -> None:
        visitor = self.app.test_client()

        # Visitor cannot view club content without logging in.
        for path in ("/", "/events/upcoming", "/events/past", "/my-events", "/notifications", "/profile", "/admin"):
            resp = visitor.get(path, follow_redirects=False)
            self.assertEqual(resp.status_code, 302, f"Expected redirect for {path}")
            self.assertIn("/login", resp.headers["Location"])

        # Login page shows "Log In" and link to "Create Account".
        login_html = visitor.get("/login").get_data(as_text=True)
        self.assertIn("Log In", login_html)
        self.assertIn("Create Account", login_html)
        self.assertIn("Samarkand Chess Club", login_html)

        # Unsuccessful login shows clear English error message.
        bad_login = self._login(visitor, "clubadmin", "wrongpassword")
        self.assertEqual(bad_login.status_code, 401)
        self.assertIn("Incorrect email or password.", bad_login.get_data(as_text=True))

        # Invalid email format is rejected on server.
        bad_email = self._register(visitor, "not-an-email", "secret123")
        self.assertEqual(bad_email.status_code, 400)
        self.assertIn("valid email address", bad_email.get_data(as_text=True))

        # Password shorter than 6 characters is rejected on server.
        short_pw = self._register(visitor, "alice@gmail.com", "12345")
        self.assertEqual(short_pw.status_code, 400)
        self.assertIn("Password must be at least 6 characters long.", short_pw.get_data(as_text=True))

        # Valid email registration succeeds and ignores any injected role field.
        alice_client = self.app.test_client()
        ok_reg = self._register(alice_client, "alice@gmail.com", "secret123", extra={"role": "admin"})
        self.assertEqual(ok_reg.status_code, 302)
        self.assertIn("/events/upcoming", ok_reg.headers["Location"])
        cookie_header = ok_reg.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie_header)
        self.assertIn("SameSite=Lax", cookie_header)

        # Duplicate email (including different case) is rejected.
        dup_client = self.app.test_client()
        dup_reg = self._register(dup_client, "ALICE@GMAIL.COM", "anotherpass")
        self.assertEqual(dup_reg.status_code, 400)
        self.assertIn("already exists", dup_reg.get_data(as_text=True))

        # Verify password hash in Users table is salted Argon2id and role is 'member'.
        bob_client = self.app.test_client()
        self._register(bob_client, "bob@gmail.com", "secret123")
        conn = get_connection(self.db_path)
        try:
            alice_row = conn.execute(
                "SELECT username, email, password_hash, role FROM Users WHERE email = 'alice@gmail.com'"
            ).fetchone()
            bob_row = conn.execute(
                "SELECT username, email, password_hash, role FROM Users WHERE email = 'bob@gmail.com'"
            ).fetchone()
        finally:
            conn.close()

        self.assertEqual(alice_row["role"], "member")
        self.assertEqual(alice_row["email"], "alice@gmail.com")
        self.assertTrue(alice_row["password_hash"].startswith("$argon2id$"))
        self.assertNotIn("secret123", alice_row["password_hash"])
        self.assertNotEqual(alice_row["password_hash"], bob_row["password_hash"])  # Unique per-user salt

        # Member header does NOT show Admin Dashboard; My Profile shows email, role, and Log Out.
        upcoming_html = alice_client.get("/events/upcoming").get_data(as_text=True)
        self.assertIn("Upcoming Events", upcoming_html)
        self.assertIn("Past Events", upcoming_html)
        self.assertIn("My Events", upcoming_html)
        self.assertIn("Notifications", upcoming_html)
        self.assertIn("My Profile", upcoming_html)
        self.assertNotIn("Admin Dashboard", upcoming_html)

        profile_html = alice_client.get("/profile").get_data(as_text=True)
        self.assertIn("alice@gmail.com", profile_html)
        self.assertIn("Member", profile_html)
        self.assertIn("Log Out", profile_html)

        # Member cannot perform admin actions even via direct backend requests.
        self.assertEqual(alice_client.get("/admin").status_code, 403)
        self.assertEqual(
            alice_client.post(
                "/admin/events/new",
                data={
                    "title": "Unauthorized Event",
                    "date": "2026-12-25",
                    "start_time": "18:00",
                    "location": "Hall",
                    "price_uzs": "0",
                    "capacity": "10",
                },
            ).status_code,
            403,
        )
        self.assertEqual(
            alice_client.post(
                "/admin/announcements",
                data={"title": "Hack", "message": "No access"},
            ).status_code,
            403,
        )

        # Log Out revokes the session on the server.
        logout_csrf = _extract_csrf(profile_html)
        logout_resp = alice_client.post("/logout", data={"csrf_token": logout_csrf}, follow_redirects=False)
        self.assertEqual(logout_resp.status_code, 302)
        self.assertIn("/login", logout_resp.headers["Location"])
        self.assertEqual(alice_client.get("/events/upcoming", follow_redirects=False).status_code, 302)

    # ------------------------------------------------------------------
    # 2. One-place event, simultaneous sign-up race, withdrawal, re-sign-up
    # ------------------------------------------------------------------
    def test_one_place_concurrent_signup_and_withdrawal(self) -> None:
        alice_client = self.app.test_client()
        bob_client = self.app.test_client()
        admin_client = self.app.test_client()

        self._register(alice_client, "alice@gmail.com", "pass1234")
        self._register(bob_client, "bob@gmail.com", "pass1234")
        self.assertEqual(self._login(admin_client, "clubadmin", "adminpass123").status_code, 302)

        # Admin publishes a one-place free event.
        form_page = admin_client.get("/admin/events/new")
        csrf = _extract_csrf(form_page.get_data(as_text=True))
        create_resp = admin_client.post(
            "/admin/events/new",
            data={
                "csrf_token": csrf,
                "title": "One-Seat Masterclass",
                "date": "2026-12-22",
                "start_time": "19:00",
                "location": "Studio A",
                "price_uzs": "0",
                "capacity": "1",
                "description": "Intensive one-on-one session.",
            },
            follow_redirects=True,
        )
        self.assertEqual(create_resp.status_code, 200)
        self.assertIn("One-Seat Masterclass", create_resp.get_data(as_text=True))
        self.assertIn("Free", create_resp.get_data(as_text=True))

        # Both members receive the publication notification with link to event details.
        for member_client in (alice_client, bob_client):
            notif_html = member_client.get("/notifications").get_data(as_text=True)
            self.assertIn("New Event: One-Seat Masterclass", notif_html)
            self.assertIn("/events/1", notif_html)
            self.assertIn("1 unread notification", notif_html)

        # Look up alice and bob IDs to run a true multi-threaded concurrent transaction race.
        conn = get_connection(self.db_path)
        try:
            alice_id = conn.execute("SELECT id FROM Users WHERE email = 'alice@gmail.com'").fetchone()["id"]
            bob_id = conn.execute("SELECT id FROM Users WHERE email = 'bob@gmail.com'").fetchone()["id"]
        finally:
            conn.close()

        barrier = threading.Barrier(2)
        results: dict[str, str] = {}

        def attempt_signup(label: str, uid: int) -> None:
            local_conn = get_connection(self.db_path)
            try:
                barrier.wait(timeout=5)
                sign_up_for_event(local_conn, 1, uid, self.current_time)
                results[label] = "ok"
            except ServiceError as exc:
                results[label] = exc.message
            finally:
                local_conn.close()

        t1 = threading.Thread(target=attempt_signup, args=("alice", alice_id))
        t2 = threading.Thread(target=attempt_signup, args=("bob", bob_id))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        successes = [k for k, v in results.items() if v == "ok"]
        failures = [k for k, v in results.items() if v != "ok"]
        self.assertEqual(len(successes), 1, f"Expected exactly 1 winner, got {results}")
        self.assertEqual(len(failures), 1)
        self.assertIn("full", results[failures[0]].lower())

        winner_name = successes[0]
        winner_client = alice_client if winner_name == "alice" else bob_client
        loser_client = bob_client if winner_name == "alice" else alice_client

        # Winner sees Withdraw button and event in My Events; duplicate signup is rejected.
        winner_detail = winner_client.get("/events/1").get_data(as_text=True)
        self.assertIn("Withdraw", winner_detail)
        self.assertIn("0 of 1 remaining", winner_detail)
        self.assertIn("One-Seat Masterclass", winner_client.get("/my-events").get_data(as_text=True))

        winner_csrf = _extract_csrf(winner_detail)
        dup_signup = winner_client.post("/events/1/signup", data={"csrf_token": winner_csrf}, follow_redirects=True)
        self.assertIn("already signed up", dup_signup.get_data(as_text=True))

        # Winner withdraws -> place released -> event removed from winner's My Events -> loser can sign up!
        withdraw_resp = winner_client.post("/events/1/withdraw", data={"csrf_token": winner_csrf}, follow_redirects=True)
        self.assertIn("withdrawn", withdraw_resp.get_data(as_text=True).lower())
        self.assertNotIn("One-Seat Masterclass", winner_client.get("/my-events").get_data(as_text=True))

        loser_detail = loser_client.get("/events/1").get_data(as_text=True)
        self.assertIn("Sign Up", loser_detail)
        loser_csrf = _extract_csrf(loser_detail)
        loser_signup = loser_client.post("/events/1/signup", data={"csrf_token": loser_csrf}, follow_redirects=True)
        self.assertIn("You are signed up for this event!", loser_signup.get_data(as_text=True))
        self.assertIn("Withdraw", loser_signup.get_data(as_text=True))

    # ------------------------------------------------------------------
    # 3. Editing, capacity guard, change notifications, cancellation, announcements
    # ------------------------------------------------------------------
    def test_edit_time_cancel_notifications_and_announcements(self) -> None:
        alice_client = self.app.test_client()
        bob_client = self.app.test_client()
        admin_client = self.app.test_client()

        self._register(alice_client, "alice@gmail.com", "pass1234")
        self._register(bob_client, "bob@gmail.com", "pass1234")
        self._login(admin_client, "clubadmin", "adminpass123")

        # Create event priced at 45000 UZS, capacity 2.
        csrf = _extract_csrf(admin_client.get("/admin/events/new").get_data(as_text=True))
        admin_client.post(
            "/admin/events/new",
            data={
                "csrf_token": csrf,
                "title": "Evening Blitz Tournament",
                "date": "2026-12-23",
                "start_time": "18:00",
                "location": "Room 101",
                "price_uzs": "45000",
                "capacity": "2",
                "description": "5+0 blitz rounds.",
            },
        )

        # Only alice signs up (bob stays unregistered).
        alice_csrf = _extract_csrf(alice_client.get("/events/1").get_data(as_text=True))
        alice_client.post("/events/1/signup", data={"csrf_token": alice_csrf})

        # Admin cannot reduce capacity below confirmed participants (tested with 2nd participant or 0).
        edit_csrf = _extract_csrf(admin_client.get("/admin/events/1/edit").get_data(as_text=True))
        bad_edit = admin_client.post(
            "/admin/events/1/edit",
            data={
                "csrf_token": edit_csrf,
                "title": "Evening Blitz Tournament",
                "date": "2026-12-23",
                "start_time": "18:00",
                "location": "Room 101",
                "price_uzs": "-500",
                "capacity": "0",
            },
        )
        self.assertEqual(bad_edit.status_code, 400)
        bad_text = bad_edit.get_data(as_text=True)
        self.assertIn("0 or greater", bad_text)
        self.assertIn("positive whole number", bad_text)

        # Also test capacity < confirmed count (register bob too -> 2 confirmed -> try setting capacity=1).
        bob_csrf = _extract_csrf(bob_client.get("/events/1").get_data(as_text=True))
        bob_client.post("/events/1/signup", data={"csrf_token": bob_csrf})
        cap_fail = admin_client.post(
            "/admin/events/1/edit",
            data={
                "csrf_token": edit_csrf,
                "title": "Evening Blitz Tournament",
                "date": "2026-12-23",
                "start_time": "18:00",
                "location": "Room 101",
                "price_uzs": "45000",
                "capacity": "1",
            },
        )
        self.assertEqual(cap_fail.status_code, 400)
        self.assertIn("confirmed participants (2)", cap_fail.get_data(as_text=True))

        # Bob withdraws so only alice is registered.
        bob_client.post("/events/1/withdraw", data={"csrf_token": bob_csrf})

        # Admin edits start time, location, and price.
        ok_edit = admin_client.post(
            "/admin/events/1/edit",
            data={
                "csrf_token": edit_csrf,
                "title": "Evening Blitz Tournament",
                "date": "2026-12-23",
                "start_time": "19:30",
                "location": "Main Auditorium",
                "price_uzs": "50000",
                "capacity": "2",
                "description": "5+0 blitz rounds.",
            },
            follow_redirects=True,
        )
        self.assertEqual(ok_edit.status_code, 200)

        # Alice receives update notification with old and new values; Bob does NOT.
        alice_notifs = alice_client.get("/notifications").get_data(as_text=True)
        self.assertIn("Event Updated: Evening Blitz Tournament", alice_notifs)
        self.assertIn("18:00 -&gt; 19:30", alice_notifs)
        self.assertIn("Room 101 -&gt; Main Auditorium", alice_notifs)
        self.assertIn("45,000 UZS -&gt; 50,000 UZS", alice_notifs)

        bob_notifs = bob_client.get("/notifications").get_data(as_text=True)
        self.assertNotIn("Event Updated: Evening Blitz Tournament", bob_notifs)

        # Admin cancels the event with a reason.
        cancel_page = admin_client.get("/admin/events/1/cancel")
        self.assertEqual(cancel_page.status_code, 200)
        self.assertIn("Confirm Event Cancellation", cancel_page.get_data(as_text=True))
        cancel_csrf = _extract_csrf(cancel_page.get_data(as_text=True))
        admin_client.post(
            "/admin/events/1/cancel",
            data={"csrf_token": cancel_csrf, "reason": "Venue power outage"},
            follow_redirects=True,
        )

        # Alice receives cancellation notification with reason and sees "Cancelled" in My Events.
        alice_notifs_after = alice_client.get("/notifications").get_data(as_text=True)
        self.assertIn("Event Cancelled: Evening Blitz Tournament", alice_notifs_after)
        self.assertIn("Venue power outage", alice_notifs_after)

        alice_my_events = alice_client.get("/my-events").get_data(as_text=True)
        self.assertIn("Evening Blitz Tournament", alice_my_events)
        self.assertIn("Cancelled", alice_my_events)

        # Event is closed for registration and excluded from Upcoming and Past Events.
        self.assertNotIn("Evening Blitz Tournament", bob_client.get("/events/upcoming").get_data(as_text=True))
        self.assertNotIn("Evening Blitz Tournament", bob_client.get("/events/past").get_data(as_text=True))
        bob_cancelled_signup = bob_client.post(
            "/events/1/signup",
            data={"csrf_token": bob_csrf},
            follow_redirects=True,
        )
        self.assertIn("cancelled", bob_cancelled_signup.get_data(as_text=True).lower())

        # Admin sends a custom announcement to all members.
        dash_csrf = _extract_csrf(admin_client.get("/admin").get_data(as_text=True))
        admin_client.post(
            "/admin/announcements",
            data={
                "csrf_token": dash_csrf,
                "title": "Winter Break Hours",
                "message": "The club room will open at 10:00 AM next week.",
            },
            follow_redirects=True,
        )

        # Both alice and bob receive the announcement and can mark messages as read independently.
        alice_notif_page = alice_client.get("/notifications").get_data(as_text=True)
        self.assertIn("Announcement: Winter Break Hours", alice_notif_page)
        self.assertIn("4 unread notifications", alice_notif_page)

        alice_read_csrf = _extract_csrf(alice_notif_page)
        alice_client.post("/notifications/read-all", data={"csrf_token": alice_read_csrf})
        self.assertIn("No unread notifications", alice_client.get("/notifications").get_data(as_text=True))
        # Bob still has unread notifications.
        self.assertIn("2 unread notifications", bob_client.get("/notifications").get_data(as_text=True))

    # ------------------------------------------------------------------
    # 4. Club time zone rollover from Upcoming Events to Past Events
    # ------------------------------------------------------------------
    def test_timezone_rollover_upcoming_to_past(self) -> None:
        admin_client = self.app.test_client()
        member_client = self.app.test_client()
        self._login(admin_client, "clubadmin", "adminpass123")
        self._register(member_client, "sam@gmail.com", "pass1234")

        # Current time is 2026-12-20 15:00 Asia/Tashkent (10:00 UTC).
        # Publish two events in Asia/Tashkent: 18:00 (13:00 UTC) and 20:00 (15:00 UTC).
        csrf = _extract_csrf(admin_client.get("/admin/events/new").get_data(as_text=True))
        admin_client.post(
            "/admin/events/new",
            data={
                "csrf_token": csrf,
                "title": "Later Evening Talk",
                "date": "2026-12-20",
                "start_time": "20:00",
                "location": "Room B",
                "price_uzs": "10000",
                "capacity": "10",
            },
        )
        admin_client.post(
            "/admin/events/new",
            data={
                "csrf_token": csrf,
                "title": "Early Sunset Meetup",
                "date": "2026-12-20",
                "start_time": "18:00",
                "location": "Room A",
                "price_uzs": "0",
                "capacity": "10",
            },
        )

        # Upcoming Events are ordered soonest to latest.
        upcoming_html = member_client.get("/events/upcoming").get_data(as_text=True)
        self.assertLess(upcoming_html.index("Early Sunset Meetup"), upcoming_html.index("Later Evening Talk"))

        # Member signs up for Early Sunset Meetup (id=2).
        mem_csrf = _extract_csrf(member_client.get("/events/2").get_data(as_text=True))
        member_client.post("/events/2/signup", data={"csrf_token": mem_csrf})

        # At 17:59 Asia/Tashkent (12:59 UTC), Early Sunset Meetup is still Upcoming.
        self.current_time = datetime(2026, 12, 20, 17, 59, 0, tzinfo=ZoneInfo("Asia/Tashkent")).astimezone(timezone.utc)
        self.assertIn("Early Sunset Meetup", member_client.get("/events/upcoming").get_data(as_text=True))
        self.assertNotIn("Early Sunset Meetup", member_client.get("/events/past").get_data(as_text=True))

        # At 18:01 Asia/Tashkent (13:01 UTC), Early Sunset Meetup moves to Past Events!
        self.current_time = datetime(2026, 12, 20, 18, 1, 0, tzinfo=ZoneInfo("Asia/Tashkent")).astimezone(timezone.utc)
        self.assertNotIn("Early Sunset Meetup", member_client.get("/events/upcoming").get_data(as_text=True))
        self.assertIn("Later Evening Talk", member_client.get("/events/upcoming").get_data(as_text=True))
        self.assertIn("Early Sunset Meetup", member_client.get("/events/past").get_data(as_text=True))

        # In My Events, it is labelled "Past" and withdrawal is rejected.
        my_events_html = member_client.get("/my-events").get_data(as_text=True)
        self.assertIn("Early Sunset Meetup", my_events_html)
        self.assertIn("Past", my_events_html)

        past_withdraw = member_client.post("/events/2/withdraw", data={"csrf_token": mem_csrf}, follow_redirects=True)
        self.assertIn("already started", past_withdraw.get_data(as_text=True).lower())

        # At 20:05 Asia/Tashkent, both are Past Events, ordered most recent to oldest.
        self.current_time = datetime(2026, 12, 20, 20, 5, 0, tzinfo=ZoneInfo("Asia/Tashkent")).astimezone(timezone.utc)
        past_html = member_client.get("/events/past").get_data(as_text=True)
        self.assertLess(past_html.index("Later Evening Talk"), past_html.index("Early Sunset Meetup"))

    # ------------------------------------------------------------------
    # 5. CLI commands & data survival across a real server restart
    # ------------------------------------------------------------------
    def test_cli_setup_and_real_server_restart_persistence(self) -> None:
        fresh_db = str(Path(self.tmpdir.name) / "restart_test.db")
        env = os.environ.copy()
        env["DATABASE_PATH"] = fresh_db
        env["CLUB_NAME"] = "Tashkent Art Guild"
        env["CLUB_TIMEZONE"] = "Asia/Tashkent"

        # 1. Run manage.py init-db and create-admin
        res_init = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "manage.py"), "init-db"],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("Database initialized", res_init.stdout)

        res_admin = subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "manage.py"),
                "create-admin",
                "--username",
                "guildadmin",
                "--password",
                "strongpass99",
            ],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("created successfully", res_admin.stdout)

        # 2. Boot app instance #1, log in as admin, publish an event, register a member & sign up.
        app1 = create_app({"TESTING": True, "DATABASE_PATH": fresh_db, "CLUB_NAME": "Tashkent Art Guild"})
        admin1 = app1.test_client()
        login_page = admin1.get("/login")
        csrf = _extract_csrf(login_page.get_data(as_text=True))
        resp = admin1.post("/login", data={"username": "guildadmin", "password": "strongpass99", "csrf_token": csrf})
        self.assertEqual(resp.status_code, 302)

        ev_csrf = _extract_csrf(admin1.get("/admin/events/new").get_data(as_text=True))
        admin1.post(
            "/admin/events/new",
            data={
                "csrf_token": ev_csrf,
                "title": "Persisted Sketch Night",
                "date": "2027-06-15",
                "start_time": "19:00",
                "location": "Gallery Hall",
                "price_uzs": "30000",
                "capacity": "12",
            },
        )

        member1 = app1.test_client()
        reg_csrf = _extract_csrf(member1.get("/register").get_data(as_text=True))
        member1.post("/register", data={"email": "layla@gmail.com", "password": "mypassword", "csrf_token": reg_csrf})
        signup_csrf = _extract_csrf(member1.get("/events/1").get_data(as_text=True))
        member1.post("/events/1/signup", data={"csrf_token": signup_csrf})

        # Send announcement so layla has a notification too.
        ann_csrf = _extract_csrf(admin1.get("/admin").get_data(as_text=True))
        admin1.post(
            "/admin/announcements",
            data={"csrf_token": ann_csrf, "title": "Bring Sketchbooks", "message": "Pencils will be provided."},
        )

        # 3. Simulate full server restart by instantiating a brand-new Flask app against the same SQLite DB.
        del app1
        app2 = create_app({"TESTING": True, "DATABASE_PATH": fresh_db, "CLUB_NAME": "Tashkent Art Guild"})
        member2 = app2.test_client()
        l2_csrf = _extract_csrf(member2.get("/login").get_data(as_text=True))
        l2_resp = member2.post("/login", data={"email": "layla@gmail.com", "password": "mypassword", "csrf_token": l2_csrf})
        self.assertEqual(l2_resp.status_code, 302)

        my_events_html = member2.get("/my-events").get_data(as_text=True)
        self.assertIn("Persisted Sketch Night", my_events_html)
        self.assertIn("30,000 UZS", my_events_html)

        notifs_html = member2.get("/notifications").get_data(as_text=True)
        self.assertIn("Announcement: Bring Sketchbooks", notifs_html)

        # Ensure DB file is not exposed under /static/
        self.assertEqual(member2.get("/static/club.db").status_code, 404)

    # ------------------------------------------------------------------
    # 6. Full WSGI multi-threaded HTTP concurrency + cross-process restart persistence
    # ------------------------------------------------------------------
    def test_concurrent_wsgi_requests_and_cross_process_restart(self) -> None:
        fresh_db = str(Path(self.tmpdir.name) / "restart_process.db")
        env = os.environ.copy()
        env["DATABASE_PATH"] = fresh_db
        env["CLUB_NAME"] = "Process Restart Club"

        subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "manage.py"), "init-db"],
            cwd=str(PROJECT_ROOT),
            env=env,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "manage.py"),
                "create-admin",
                "--username",
                "procadmin",
                "--password",
                "adminpass123",
            ],
            cwd=str(PROJECT_ROOT),
            env=env,
            check=True,
            capture_output=True,
        )

        # Process 1: boot app, publish 1-seat event, race two concurrent WSGI clients, print winner cookie.
        proc1_code = r"""
import re, threading
from app import create_app

def csrf(html):
    return re.search(r'name="csrf_token"\s+value="([^"]+)"', html).group(1)

app = create_app()
admin = app.test_client()
admin.post("/login", data={"username": "procadmin", "password": "adminpass123", "csrf_token": csrf(admin.get("/login").get_data(as_text=True))})

m1 = app.test_client()
m2 = app.test_client()
m1.post("/register", data={"email": "member_one@gmail.com", "password": "password123", "csrf_token": csrf(m1.get("/register").get_data(as_text=True))})
m2.post("/register", data={"email": "member_two@gmail.com", "password": "password123", "csrf_token": csrf(m2.get("/register").get_data(as_text=True))})

admin.post("/admin/events/new", data={
    "csrf_token": csrf(admin.get("/admin/events/new").get_data(as_text=True)),
    "title": "Cross-Process One-Seat Event",
    "date": "2027-08-10",
    "start_time": "17:00",
    "location": "Main Room",
    "price_uzs": "0",
    "capacity": "1",
})

c1 = csrf(m1.get("/events/1").get_data(as_text=True))
c2 = csrf(m2.get("/events/1").get_data(as_text=True))

barrier = threading.Barrier(2)
outcomes = {}

def race(name, client, token):
    barrier.wait(timeout=5)
    resp = client.post("/events/1/signup", data={"csrf_token": token}, follow_redirects=True)
    outcomes[name] = resp.get_data(as_text=True)

t1 = threading.Thread(target=race, args=("m1", m1, c1))
t2 = threading.Thread(target=race, args=("m2", m2, c2))
t1.start(); t2.start()
t1.join(timeout=10); t2.join(timeout=10)

winners = [k for k, h in outcomes.items() if "You are signed up for this event!" in h]
losers = [k for k, h in outcomes.items() if "This event is full." in h]
assert len(winners) == 1 and len(losers) == 1, f"Unexpected race result: {winners}, {losers}"

winner_client = m1 if winners[0] == "m1" else m2
cookie = winner_client.get_cookie("club_auth_session")
assert cookie is not None
print(cookie.value)
"""
        res1 = subprocess.run(
            [sys.executable, "-c", proc1_code],
            cwd=str(PROJECT_ROOT),
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        winner_cookie = res1.stdout.strip().splitlines()[-1]
        self.assertTrue(len(winner_cookie) > 10)

        # Process 2 (fresh OS process simulating full server restart): reuse winner's session cookie!
        proc2_code = r"""
import os
from app import create_app

app = create_app()
client = app.test_client()
client.set_cookie("club_auth_session", os.environ["WINNER_COOKIE"])

my_events = client.get("/my-events").get_data(as_text=True)
assert "Cross-Process One-Seat Event" in my_events
assert "Upcoming" in my_events

notifs = client.get("/notifications").get_data(as_text=True)
assert "New Event: Cross-Process One-Seat Event" in notifs
print("RESTART_VERIFIED_OK")
"""
        env2 = env.copy()
        env2["WINNER_COOKIE"] = winner_cookie
        res2 = subprocess.run(
            [sys.executable, "-c", proc2_code],
            cwd=str(PROJECT_ROOT),
            env=env2,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("RESTART_VERIFIED_OK", res2.stdout)

    # ------------------------------------------------------------------
    # 7. Current Events tab, Profile editing + Photo upload, Event image upload
    # ------------------------------------------------------------------
    def test_current_events_profile_editing_and_image_uploads(self) -> None:
        import io

        admin_client = self.app.test_client()
        member_client = self.app.test_client()
        self._login(admin_client, "clubadmin", "adminpass123")
        self._register(member_client, "diana@gmail.com", "pass1234")

        # Minimal valid 1x1 PNG bytes
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
            b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        )

        # Admin creates an event for today (2026-12-20 19:00 Asia/Tashkent) with an uploaded photo.
        ev_csrf = _extract_csrf(admin_client.get("/admin/events/new").get_data(as_text=True))
        resp = admin_client.post(
            "/admin/events/new",
            data={
                "csrf_token": ev_csrf,
                "title": "Today Photo Workshop",
                "date": "2026-12-20",
                "start_time": "19:00",
                "location": "Studio B",
                "price_uzs": "15000",
                "capacity": "10",
                "description": "Bring a camera.",
                "event_image": (io.BytesIO(png_bytes), "workshop.png"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Today Photo Workshop", resp.get_data(as_text=True))

        # Verify all three tabs appear in order inside the event-tabs navigation and Current Events shows today's event.
        current_html = member_client.get("/events/current").get_data(as_text=True)
        tabs_html = current_html[current_html.index('class="event-tabs"'):]
        self.assertLess(tabs_html.index("Upcoming Events"), tabs_html.index("Current Events"))
        self.assertLess(tabs_html.index("Current Events"), tabs_html.index("Past Events"))
        self.assertIn("Today Photo Workshop", current_html)
        self.assertIn("View Event", current_html)

        # Verify uploaded event image is served to authenticated members and blocked for visitors.
        img_match = re.search(r"/uploads/events/[a-f0-9]+\.png", current_html)
        self.assertIsNotNone(img_match, "Expected uploaded event image URL in card HTML")
        img_url = img_match.group(0)
        self.assertEqual(member_client.get(img_url).status_code, 200)
        visitor = self.app.test_client()
        self.assertEqual(visitor.get(img_url, follow_redirects=False).status_code, 302)

        # Member edits profile (First Name, Last Name, Bio, Profile Photo) and saves changes.
        profile_html = member_client.get("/profile").get_data(as_text=True)
        self.assertIn("First Name", profile_html)
        self.assertIn("Last Name", profile_html)
        self.assertIn("Bio", profile_html)
        self.assertIn("Profile Photo", profile_html)
        self.assertIn("Save Changes", profile_html)

        prof_csrf = _extract_csrf(profile_html)
        save_resp = member_client.post(
            "/profile",
            data={
                "csrf_token": prof_csrf,
                "first_name": "Diana",
                "last_name": "Karimova",
                "bio": "Loves sketching, tea, and weekend design workshops.",
                "profile_photo": (io.BytesIO(png_bytes), "avatar.png"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(save_resp.status_code, 200)
        saved_html = save_resp.get_data(as_text=True)
        self.assertIn("Your profile has been updated.", saved_html)
        self.assertIn("Diana", saved_html)
        self.assertIn("Karimova", saved_html)
        self.assertIn("Loves sketching, tea, and weekend design workshops.", saved_html)
        avatar_match = re.search(r"/uploads/profiles/[a-f0-9]+\.png", saved_html)
        self.assertIsNotNone(avatar_match, "Expected uploaded avatar URL on profile page")
        self.assertEqual(member_client.get(avatar_match.group(0)).status_code, 200)

        # Invalid image upload is cleanly rejected.
        bad_resp = member_client.post(
            "/profile",
            data={
                "csrf_token": prof_csrf,
                "first_name": "Diana",
                "last_name": "Karimova",
                "bio": "Test",
                "profile_photo": (io.BytesIO(b"not an image"), "fake.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertIn("valid JPG, PNG, WebP, or GIF image", bad_resp.get_data(as_text=True))

    # ------------------------------------------------------------------
    # 8. Production health check & idempotent ensure-admin bootstrap
    # ------------------------------------------------------------------
    def test_healthz_and_ensure_admin_bootstrap(self) -> None:
        visitor = self.app.test_client()
        health = visitor.get("/healthz")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json(), {"status": "ok"})

        fresh_db = str(Path(self.tmpdir.name) / "bootstrap.db")
        env = os.environ.copy()
        env["DATABASE_PATH"] = fresh_db
        env["INITIAL_ADMIN_USERNAME"] = "bootadmin"
        env["INITIAL_ADMIN_PASSWORD"] = "bootpass123"

        first = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "manage.py"), "ensure-admin"],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("created from environment variables", first.stdout)

        # Running a second time is idempotent and skips creation.
        second = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "manage.py"), "ensure-admin"],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("already exists", second.stdout)

    # ------------------------------------------------------------------
    # 9. Gmail/SMTP alerts, Admin Subscriber List, and Per-User Event Chats
    # ------------------------------------------------------------------
    def test_email_notifications_subscribers_and_per_user_admin_chats(self) -> None:
        alice_client = self.app.test_client()
        bob_client = self.app.test_client()
        admin_client = self.app.test_client()

        self._register(alice_client, "alice@gmail.com", "pass1234")
        self._register(bob_client, "bob@gmail.com", "pass1234")
        self.assertEqual(self._login(admin_client, "clubadmin", "adminpass123").status_code, 302)

        # 1. Admin Dashboard hides the member list inline and links to /admin/accounts instead.
        dash_html = admin_client.get("/admin").get_data(as_text=True)
        self.assertIn("/admin/accounts", dash_html)
        self.assertNotIn("alice@gmail.com", dash_html)

        # Clicking Registered Accounts (/admin/accounts) displays the full registered user list.
        accounts_html = admin_client.get("/admin/accounts").get_data(as_text=True)
        self.assertIn("alice@gmail.com", accounts_html)
        self.assertIn("bob@gmail.com", accounts_html)
        # Members cannot access /admin/accounts.
        self.assertEqual(alice_client.get("/admin/accounts").status_code, 403)

        # 2. Publishing a new event dispatches email alerts to all registered member emails.
        self.sent_emails.clear()
        ev_csrf = _extract_csrf(admin_client.get("/admin/events/new").get_data(as_text=True))
        admin_client.post(
            "/admin/events/new",
            data={
                "csrf_token": ev_csrf,
                "title": "Spring Pottery Meetup",
                "date": "2026-12-26",
                "start_time": "17:00",
                "location": "Clay Studio",
                "price_uzs": "35000",
                "capacity": "10",
                "description": "Hands-on clay workshop.",
            },
            follow_redirects=True,
        )
        self.assertEqual(len(self.sent_emails), 1)
        self.assertEqual(
            set(self.sent_emails[0]["recipients"]),
            {"alice@gmail.com", "bob@gmail.com"},
        )
        self.assertIn("Spring Pottery Meetup", self.sent_emails[0]["subject"])
        self.assertIn("https://horizon-club.example.com/events/1", self.sent_emails[0]["body"])

        # 3. Only Alice signs up; editing the event emails ONLY Alice (not Bob).
        alice_ev_html = alice_client.get("/events/1").get_data(as_text=True)
        self.assertIn("Ask Admin a Question", alice_ev_html)
        alice_csrf = _extract_csrf(alice_ev_html)
        alice_client.post("/events/1/signup", data={"csrf_token": alice_csrf})

        self.sent_emails.clear()
        edit_csrf = _extract_csrf(admin_client.get("/admin/events/1/edit").get_data(as_text=True))
        admin_client.post(
            "/admin/events/1/edit",
            data={
                "csrf_token": edit_csrf,
                "title": "Spring Pottery Meetup",
                "date": "2026-12-26",
                "start_time": "18:30",
                "location": "Clay Studio",
                "price_uzs": "35000",
                "capacity": "10",
                "description": "Hands-on clay workshop.",
            },
        )
        self.assertEqual(len(self.sent_emails), 1)
        self.assertEqual(self.sent_emails[0]["recipients"], ["alice@gmail.com"])
        self.assertIn("17:00 -> 18:30", self.sent_emails[0]["body"])

        # 4. Announcement emails all registered members.
        self.sent_emails.clear()
        dash_csrf = _extract_csrf(admin_client.get("/admin").get_data(as_text=True))
        admin_client.post(
            "/admin/announcements",
            data={
                "csrf_token": dash_csrf,
                "title": "New Materials Arrived",
                "message": "Fresh clay and glazes are ready for Saturday!",
            },
        )
        self.assertEqual(len(self.sent_emails), 1)
        self.assertEqual(
            set(self.sent_emails[0]["recipients"]),
            {"alice@gmail.com", "bob@gmail.com"},
        )
        self.assertIn("New Materials Arrived", self.sent_emails[0]["subject"])

        # 5. Alice and Bob both ask event questions -> Admin sees two separate per-user chats.
        alice_msg_page = alice_client.get("/messages?event_id=1").get_data(as_text=True)
        self.assertIn("Spring Pottery Meetup", alice_msg_page)
        alice_msg_csrf = _extract_csrf(alice_msg_page)
        alice_send = alice_client.post(
            "/messages",
            data={
                "csrf_token": alice_msg_csrf,
                "event_id": "1",
                "body": "Do I need to bring my own apron?",
            },
            follow_redirects=True,
        )
        self.assertEqual(alice_send.status_code, 200)
        self.assertIn("Do I need to bring my own apron?", alice_send.get_data(as_text=True))

        bob_msg_csrf = _extract_csrf(bob_client.get("/messages?event_id=1").get_data(as_text=True))
        bob_client.post(
            "/messages",
            data={
                "csrf_token": bob_msg_csrf,
                "event_id": "1",
                "body": "Is parking available near Clay Studio?",
            },
            follow_redirects=True,
        )

        # Look up user IDs
        conn = get_connection(self.db_path)
        try:
            alice_id = conn.execute("SELECT id FROM Users WHERE email = 'alice@gmail.com'").fetchone()["id"]
            bob_id = conn.execute("SELECT id FROM Users WHERE email = 'bob@gmail.com'").fetchone()["id"]
        finally:
            conn.close()

        # Members are blocked from admin chat routes (403).
        self.assertEqual(alice_client.get("/admin/messages").status_code, 403)
        self.assertEqual(alice_client.get(f"/admin/messages/{bob_id}").status_code, 403)

        # Admin opens Alice's thread: sees Alice's question (not Bob's message body inside Alice's thread)
        alice_thread_html = admin_client.get(f"/admin/messages/{alice_id}").get_data(as_text=True)
        self.assertIn("alice@gmail.com", alice_thread_html)
        self.assertIn("bob@gmail.com", alice_thread_html)  # Both appear as separate sidebar threads
        self.assertIn("Do I need to bring my own apron?", alice_thread_html)

        # Admin replies ONLY to Alice -> Alice receives reply in chat, notifications, and email; Bob does NOT.
        self.sent_emails.clear()
        reply_csrf = _extract_csrf(alice_thread_html)
        reply_resp = admin_client.post(
            f"/admin/messages/{alice_id}/reply",
            data={
                "csrf_token": reply_csrf,
                "event_id": "1",
                "body": "Aprons are provided at the studio!",
            },
            follow_redirects=True,
        )
        self.assertEqual(reply_resp.status_code, 200)
        self.assertIn("Aprons are provided at the studio!", reply_resp.get_data(as_text=True))

        self.assertEqual(len(self.sent_emails), 1)
        self.assertEqual(self.sent_emails[0]["recipients"], ["alice@gmail.com"])
        self.assertIn("Aprons are provided at the studio!", self.sent_emails[0]["body"])

        alice_chat_after = alice_client.get("/messages").get_data(as_text=True)
        self.assertIn("Aprons are provided at the studio!", alice_chat_after)
        self.assertNotIn("Is parking available near Clay Studio?", alice_chat_after)

        bob_chat_after = bob_client.get("/messages").get_data(as_text=True)
        self.assertIn("Is parking available near Clay Studio?", bob_chat_after)
        self.assertNotIn("Aprons are provided at the studio!", bob_chat_after)

        # 6. Cancelling the event also emails ONLY Alice.
        self.sent_emails.clear()
        cancel_csrf = _extract_csrf(admin_client.get("/admin/events/1/cancel").get_data(as_text=True))
        admin_client.post(
            "/admin/events/1/cancel",
            data={"csrf_token": cancel_csrf, "reason": "Kiln maintenance"},
        )
        self.assertEqual(len(self.sent_emails), 1)
        self.assertEqual(self.sent_emails[0]["recipients"], ["alice@gmail.com"])
        self.assertIn("Kiln maintenance", self.sent_emails[0]["body"])

    # ------------------------------------------------------------------
    # 10. Recap posts in Past Events, EN/UZ/RU i18n, map link, public
    #     participant list, and 24-hour-before email reminders to all
    # ------------------------------------------------------------------
    def test_recap_posts_trilingual_map_links_public_participants_and_24h_reminders(self) -> None:
        import io

        alice_client = self.app.test_client()
        bob_client = self.app.test_client()
        admin_client = self.app.test_client()

        self._register(alice_client, "alice@gmail.com", "pass1234")
        self._register(bob_client, "bob@gmail.com", "pass1234")
        self.assertEqual(self._login(admin_client, "clubadmin", "adminpass123").status_code, 302)

        # 1. Create event rejects unsafe non-http(s) location_url.
        ev_csrf = _extract_csrf(admin_client.get("/admin/events/new").get_data(as_text=True))
        bad_url_resp = admin_client.post(
            "/admin/events/new",
            data={
                "csrf_token": ev_csrf,
                "title": "Bad Map Event",
                "date": "2026-12-22",
                "start_time": "15:00",
                "location": "Tashkent Park",
                "location_url": "javascript:alert(1)",
                "price_uzs": "0",
                "capacity": "10",
            },
        )
        self.assertEqual(bad_url_resp.status_code, 400)
        self.assertIn("starting with https:// or http://", bad_url_resp.get_data(as_text=True))

        # 2. Create event 48 hours ahead (2026-12-22 15:00 Asia/Tashkent) with a Google Maps link.
        ok_ev = admin_client.post(
            "/admin/events/new",
            data={
                "csrf_token": ev_csrf,
                "title": "Sunset Sketch Picnic",
                "date": "2026-12-22",
                "start_time": "15:00",
                "location": "Japanese Garden",
                "location_url": "https://maps.google.com/?q=Japanese+Garden+Tashkent",
                "price_uzs": "0",
                "capacity": "15",
            },
            follow_redirects=True,
        )
        self.assertEqual(ok_ev.status_code, 200)

        # 3. Alice signs up; Bob (another regular member!) can see Alice in Signed-Up Participants + Map link.
        alice_detail = alice_client.get("/events/1").get_data(as_text=True)
        self.assertIn("https://maps.google.com/?q=Japanese+Garden+Tashkent", alice_detail)
        alice_csrf = _extract_csrf(alice_detail)
        alice_client.post("/events/1/signup", data={"csrf_token": alice_csrf})

        bob_detail = bob_client.get("/events/1").get_data(as_text=True)
        self.assertIn("Signed-Up Participants (1)", bob_detail)
        self.assertIn("alice@gmail.com", bob_detail)
        self.assertIn("https://maps.google.com/?q=Japanese+Garden+Tashkent", bob_detail)

        # 4. 24-hour reminder: at 48 hours before start, NO reminder is sent yet.
        self.sent_emails.clear()
        rem_events, rem_emails = run_due_event_reminders(self.app)
        self.assertEqual(rem_events, 0)
        self.assertEqual(rem_emails, 0)

        # Advance clock to 20 hours before start (within the 24-hour window) -> EVERYONE gets emailed!
        self.current_time = self.current_time + timedelta(hours=28)
        rem_events, rem_emails = run_due_event_reminders(self.app)
        self.assertEqual(rem_events, 1)
        self.assertEqual(rem_emails, 2)
        self.assertEqual(len(self.sent_emails), 1)
        self.assertEqual(set(self.sent_emails[0]["recipients"]), {"alice@gmail.com", "bob@gmail.com"})
        self.assertIn("Reminder (Tomorrow): Sunset Sketch Picnic", self.sent_emails[0]["subject"])
        self.assertIn("https://maps.google.com/?q=Japanese+Garden+Tashkent", self.sent_emails[0]["body"])

        # Both Alice and Bob also see the in-app reminder notification.
        self.assertIn("Reminder (Tomorrow): Sunset Sketch Picnic", bob_client.get("/notifications").get_data(as_text=True))

        # Running again does NOT send duplicate reminders!
        self.sent_emails.clear()
        rem_events_2, rem_emails_2 = run_due_event_reminders(self.app)
        self.assertEqual(rem_events_2, 0)
        self.assertEqual(rem_emails_2, 0)

        # 5. Admin publishes an Event Recap Post with 2 photos + caption in Past Events.
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
            b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        # Members cannot create recap posts.
        self.assertEqual(alice_client.get("/admin/posts/new").status_code, 403)

        post_csrf = _extract_csrf(admin_client.get("/admin/posts/new").get_data(as_text=True))
        post_resp = admin_client.post(
            "/admin/posts/new",
            data={
                "csrf_token": post_csrf,
                "event_id": "1",
                "title": "Golden Hour Sketch Highlights",
                "caption": "Thank you everyone for bringing amazing sketches and warm vibes!",
                "post_photos": [
                    (io.BytesIO(png_bytes), "photo1.png"),
                    (io.BytesIO(png_bytes), "photo2.png"),
                ],
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(post_resp.status_code, 200)
        past_html = bob_client.get("/events/past").get_data(as_text=True)
        self.assertIn("Golden Hour Sketch Highlights", past_html)
        self.assertIn("Thank you everyone for bringing amazing sketches and warm vibes!", past_html)
        photo_urls = sorted(set(re.findall(r"/uploads/posts/[a-f0-9]+\.png", past_html)))
        self.assertEqual(len(photo_urls), 2)
        for p_url in photo_urls:
            resp_img = bob_client.get(p_url)
            self.assertEqual(resp_img.status_code, 200)
            resp_img.close()

        # 6. Language switching: Uzbek (uz), Russian (ru), and back to English (en).
        bob_client.get("/set-language/uz?next=/events/upcoming", follow_redirects=False)
        uz_html = bob_client.get("/events/upcoming").get_data(as_text=True)
        self.assertIn('lang="uz"', uz_html)
        self.assertIn("Kutilayotgan tadbirlar", uz_html)
        self.assertIn("Mening profilim", uz_html)

        bob_client.get("/set-language/ru?next=/events/past", follow_redirects=False)
        ru_html = bob_client.get("/events/past").get_data(as_text=True)
        self.assertIn('lang="ru"', ru_html)
        self.assertIn("Прошедшие", ru_html)
        self.assertIn("Фотоотчёты и посты с мероприятий", ru_html)

        bob_client.get("/set-language/en?next=/events/upcoming", follow_redirects=False)
        en_html = bob_client.get("/events/upcoming").get_data(as_text=True)
        self.assertIn('lang="en"', en_html)
        self.assertIn("Upcoming Events", en_html)


if __name__ == "__main__":
    unittest.main()
