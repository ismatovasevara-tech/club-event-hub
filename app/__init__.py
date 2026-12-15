"""Flask application factory and shared request lifecycle hooks."""

from __future__ import annotations

import logging
import threading
from typing import Any

from flask import Flask, g, jsonify, make_response, redirect, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import load_config
from app.db import get_connection, init_db
from app.i18n import (
    LANG_COOKIE_NAME,
    LANGUAGE_OPTIONS,
    normalize_lang,
    translate,
)
from app.mailer import dispatch_emails
from app.routes import get_csrf_token, get_current_utc, get_db, is_safe_redirect_url
from app.routes.admin import admin_bp
from app.routes.auth import auth_bp
from app.routes.member import member_bp
from app.services import (
    get_admin_unread_chat_count,
    get_member_unread_chat_count,
    get_session_user,
    get_unread_notification_count,
    process_due_event_reminders,
)
from app.time_utils import get_now_utc

logger = logging.getLogger(__name__)


def run_due_event_reminders(app: Flask) -> tuple[int, int]:
    """Process all events starting within 24 hours and send email + in-app reminders.

    Returns (events_reminded, emails_queued).
    """
    now_provider = app.config.get("NOW_PROVIDER")
    now_utc = now_provider() if callable(now_provider) else get_now_utc()
    conn = get_connection(app.config["DATABASE_PATH"])
    try:
        payloads = process_due_event_reminders(
            conn,
            app.config["CLUB_TIMEZONE"],
            app.config["CLUB_CURRENCY"],
            now_utc,
        )
    finally:
        conn.close()

    emails_queued = 0
    for payload in payloads:
        emails_queued += dispatch_emails(
            app.config,
            recipients=payload["recipients"],
            subject=payload["subject"],
            body_text=payload["body"],
            link_url=payload.get("link_path"),
        )
    return len(payloads), emails_queued


def _start_reminder_scheduler(app: Flask) -> None:
    """Run a background daemon loop that checks for due 24-hour event reminders."""
    stop_event = threading.Event()
    interval_seconds = int(app.config.get("REMINDER_CHECK_INTERVAL_SECONDS", 300))

    def _loop() -> None:
        # Short initial delay so startup finishes cleanly before first check.
        if stop_event.wait(5):
            return
        while not stop_event.is_set():
            try:
                events_sent, emails_sent = run_due_event_reminders(app)
                if events_sent > 0:
                    logger.info(
                        "Dispatched 24h reminders for %d event(s) (%d email(s) queued).",
                        events_sent,
                        emails_sent,
                    )
            except Exception as exc:
                logger.warning("24h reminder check failed: %s", exc)
            if stop_event.wait(interval_seconds):
                break

    thread = threading.Thread(target=_loop, name="event-reminder-scheduler", daemon=True)
    thread.start()


def create_app(config_overrides: dict[str, Any] | None = None) -> Flask:
    """Create and configure the club event management Flask application."""
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.update(load_config(config_overrides))

    if app.config.get("TRUST_PROXY"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)  # type: ignore[method-assign]

    # Ensure database schema exists on startup (idempotent).
    init_db(app.config["DATABASE_PATH"])

    if not app.config.get("TESTING"):
        _start_reminder_scheduler(app)

    @app.before_request
    def load_authenticated_user() -> None:
        g.lang = normalize_lang(request.cookies.get(LANG_COOKIE_NAME))
        g.user = None
        g.csrf_token = None
        g.unread_notifications = 0
        g.unread_chat_count = 0

        raw_token = request.cookies.get(app.config["AUTH_COOKIE_NAME"])
        if not raw_token:
            return

        db = get_db()
        result = get_session_user(db, raw_token, get_current_utc())
        if result is not None:
            user, csrf_token = result
            g.user = user
            g.csrf_token = csrf_token
            g.unread_notifications = get_unread_notification_count(db, user["id"])
            if user["role"] == "admin":
                g.unread_chat_count = get_admin_unread_chat_count(db)
            else:
                g.unread_chat_count = get_member_unread_chat_count(db, user["id"])

    @app.teardown_appcontext
    def close_db_connection(_exc: BaseException | None) -> None:
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.context_processor
    def inject_template_globals() -> dict[str, Any]:
        lang = getattr(g, "lang", "en")

        def _t(key: str, **kwargs: Any) -> str:
            return translate(lang, key, **kwargs)

        return {
            "club": {
                "name": app.config["CLUB_NAME"],
                "tagline": app.config["CLUB_TAGLINE"],
                "category": app.config["CLUB_CATEGORY"],
                "logo_mark": app.config["CLUB_LOGO_MARK"],
                "primary_color": app.config["CLUB_PRIMARY_COLOR"],
                "primary_dark_color": app.config["CLUB_PRIMARY_DARK_COLOR"],
                "accent_color": app.config["CLUB_ACCENT_COLOR"],
                "pink_color": app.config["CLUB_PINK_COLOR"],
                "cream_color": app.config["CLUB_CREAM_COLOR"],
                "timezone": app.config["CLUB_TIMEZONE"],
                "currency": app.config["CLUB_CURRENCY"],
            },
            "current_user": getattr(g, "user", None),
            "unread_notifications": getattr(g, "unread_notifications", 0),
            "unread_chat_count": getattr(g, "unread_chat_count", 0),
            "current_lang": lang,
            "language_options": LANGUAGE_OPTIONS,
            "t": _t,
            "csrf_token": get_csrf_token,
        }

    app.register_blueprint(auth_bp)
    app.register_blueprint(member_bp)
    app.register_blueprint(admin_bp)

    @app.route("/set-language/<lang_code>", methods=["GET"])
    def set_language(lang_code: str):
        chosen = normalize_lang(lang_code)
        next_url = request.args.get("next") or ""
        if not is_safe_redirect_url(next_url):
            next_url = url_for("member.upcoming_events") if getattr(g, "user", None) else url_for("auth.login")
        response = make_response(redirect(next_url))
        response.set_cookie(
            LANG_COOKIE_NAME,
            chosen,
            max_age=365 * 24 * 60 * 60,
            samesite="Lax",
            path="/",
        )
        return response

    @app.route("/healthz", methods=["GET"])
    def healthz():
        get_db().execute("SELECT 1").fetchone()
        return jsonify({"status": "ok"}), 200

    @app.errorhandler(400)
    def bad_request(error):
        return (
            render_template(
                "errors/403.html",
                error_code=400,
                error_title="Bad Request",
                message=getattr(error, "description", "The request could not be processed."),
            ),
            400,
        )

    @app.errorhandler(403)
    def forbidden(_error):
        return (
            render_template(
                "errors/403.html",
                error_code=403,
                error_title="Access Denied",
                message="You do not have permission to view this page or perform this action.",
            ),
            403,
        )

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def payload_too_large(_error):
        return (
            render_template(
                "errors/403.html",
                error_code=413,
                error_title="File Too Large",
                message="Uploaded images must be 5 MB or smaller. Please choose a smaller file and try again.",
            ),
            413,
        )

    return app
