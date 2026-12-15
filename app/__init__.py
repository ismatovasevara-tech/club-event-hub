"""Flask application factory and shared request lifecycle hooks."""

from __future__ import annotations

from typing import Any

from flask import Flask, g, jsonify, render_template, request
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import load_config
from app.db import init_db
from app.routes import get_csrf_token, get_current_utc, get_db
from app.routes.admin import admin_bp
from app.routes.auth import auth_bp
from app.routes.member import member_bp
from app.services import (
    get_admin_unread_chat_count,
    get_member_unread_chat_count,
    get_session_user,
    get_unread_notification_count,
)


def create_app(config_overrides: dict[str, Any] | None = None) -> Flask:
    """Create and configure the club event management Flask application."""
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.update(load_config(config_overrides))

    if app.config.get("TRUST_PROXY"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)  # type: ignore[method-assign]

    # Ensure database schema exists on startup (idempotent).
    init_db(app.config["DATABASE_PATH"])

    @app.before_request
    def load_authenticated_user() -> None:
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
            "csrf_token": get_csrf_token,
        }

    app.register_blueprint(auth_bp)
    app.register_blueprint(member_bp)
    app.register_blueprint(admin_bp)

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
