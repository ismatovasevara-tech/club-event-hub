"""Shared route decorators, database connection helpers, and CSRF guards."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable
from urllib.parse import urlparse

from flask import (
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.db import get_connection
from app.security import generate_csrf_token, verify_csrf_token
from app.time_utils import get_now_utc


def get_db():
    """Return a request-scoped SQLite connection."""
    if "db" not in g:
        g.db = get_connection(current_app.config["DATABASE_PATH"])
    return g.db


def get_current_utc():
    """Return current UTC datetime respecting optional test clock provider."""
    return get_now_utc(current_app.config.get("NOW_PROVIDER"))


def get_csrf_token() -> str:
    """Return the active session CSRF token (authenticated or anonymous)."""
    if getattr(g, "csrf_token", None):
        return g.csrf_token
    token = session.get("anon_csrf_token")
    if not token:
        token = generate_csrf_token()
        session["anon_csrf_token"] = token
    return token


def require_valid_csrf() -> None:
    """Validate CSRF token on state-changing POST requests."""
    if current_app.config.get("WTF_CSRF_ENABLED") is False:
        return
    submitted = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    expected = g.csrf_token if getattr(g, "user", None) else session.get("anon_csrf_token")
    if not verify_csrf_token(expected, submitted):
        abort(400, description="Your form session expired. Please refresh the page and try again.")


def is_safe_redirect_url(target: str | None) -> bool:
    """Only allow relative redirects on the same host."""
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc and target.startswith("/") and not target.startswith("//")


def login_required(view: Callable[..., Any]) -> Callable[..., Any]:
    """Require an authenticated session before accessing a route."""

    @wraps(view)
    def wrapped(*args: Any, **kwargs: Any):
        if getattr(g, "user", None) is None:
            if request.method != "GET":
                return render_template("errors/403.html", message="Please log in to perform this action."), 401
            next_url = request.full_path if request.query_string else request.path
            return redirect(url_for("auth.login", next=next_url))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view: Callable[..., Any]) -> Callable[..., Any]:
    """Enforce Admin role on the server for all admin endpoints."""

    @wraps(view)
    def wrapped(*args: Any, **kwargs: Any):
        if getattr(g, "user", None) is None:
            if request.method != "GET":
                return render_template("errors/403.html", message="Please log in as an admin to perform this action."), 401
            next_url = request.full_path if request.query_string else request.path
            return redirect(url_for("auth.login", next=next_url))
        if g.user["role"] != "admin":
            return render_template(
                "errors/403.html",
                message="You do not have permission to access the Admin Dashboard or perform admin actions.",
            ), 403
        return view(*args, **kwargs)

    return wrapped


def flash_errors(errors: list[str]) -> None:
    """Flash one or more validation error messages."""
    for err in errors:
        flash(err, "error")
