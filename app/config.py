"""Application configuration loading with club branding and timezone settings."""

from __future__ import annotations

import json
import os
import re
import secrets
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "club_config.json"
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "club.db"

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULT_CLUB_SETTINGS: dict[str, str] = {
    "club_name": "Horizon Club",
    "club_tagline": "Creative workshops, meetups, and social gatherings",
    "club_category": "Community",
    "logo_mark": "HC",
    "primary_color": "#3D1E16",
    "primary_dark_color": "#26120D",
    "accent_color": "#C2D345",
    "pink_color": "#FAC6E6",
    "cream_color": "#FCFCEE",
    "timezone": "Asia/Tashkent",
    "currency": "UZS",
}


def _sanitize_hex_color(value: str, fallback: str) -> str:
    candidate = (value or "").strip()
    if HEX_COLOR_RE.match(candidate):
        return candidate
    return fallback


def _load_or_create_secret_key(data_dir: Path) -> str:
    env_secret = os.environ.get("SECRET_KEY", "").strip()
    if env_secret:
        return env_secret

    data_dir.mkdir(parents=True, exist_ok=True)
    secret_file = data_dir / ".secret_key"
    if secret_file.exists():
        stored = secret_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored

    generated = secrets.token_hex(32)
    secret_file.write_text(generated, encoding="utf-8")
    return generated


def load_config(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Load configuration from club_config.json, environment variables, and overrides."""
    config_path = Path(os.environ.get("CLUB_CONFIG_PATH", str(DEFAULT_CONFIG_PATH)))
    file_settings: dict[str, Any] = {}
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as fh:
            loaded = json.load(fh)
            if isinstance(loaded, dict):
                file_settings = loaded

    merged = dict(DEFAULT_CLUB_SETTINGS)
    for key in DEFAULT_CLUB_SETTINGS:
        if key in file_settings and file_settings[key] is not None:
            merged[key] = str(file_settings[key]).strip()

    env_map = {
        "club_name": "CLUB_NAME",
        "club_tagline": "CLUB_TAGLINE",
        "club_category": "CLUB_CATEGORY",
        "logo_mark": "CLUB_LOGO_MARK",
        "primary_color": "CLUB_PRIMARY_COLOR",
        "primary_dark_color": "CLUB_PRIMARY_DARK_COLOR",
        "accent_color": "CLUB_ACCENT_COLOR",
        "pink_color": "CLUB_PINK_COLOR",
        "cream_color": "CLUB_CREAM_COLOR",
        "timezone": "CLUB_TIMEZONE",
        "currency": "CLUB_CURRENCY",
    }
    for key, env_var in env_map.items():
        env_val = os.environ.get(env_var)
        if env_val is not None and env_val.strip():
            merged[key] = env_val.strip()

    db_path_str = os.environ.get("DATABASE_PATH", str(DEFAULT_DB_PATH))
    session_cookie_secure = os.environ.get("SESSION_COOKIE_SECURE", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    trust_proxy = os.environ.get("TRUST_PROXY", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    session_ttl_days = int(os.environ.get("SESSION_TTL_DAYS", "14"))
    smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_username = os.environ.get("SMTP_USERNAME", "").strip()
    smtp_password = os.environ.get("SMTP_PASSWORD", "").strip()
    smtp_from_name = os.environ.get("SMTP_FROM_NAME", "").strip() or (
        merged["club_name"] or DEFAULT_CLUB_SETTINGS["club_name"]
    )
    app_base_url = os.environ.get("APP_BASE_URL", "").strip().rstrip("/")

    app_config: dict[str, Any] = {
        "CLUB_NAME": merged["club_name"] or DEFAULT_CLUB_SETTINGS["club_name"],
        "CLUB_TAGLINE": merged["club_tagline"] or DEFAULT_CLUB_SETTINGS["club_tagline"],
        "CLUB_CATEGORY": merged["club_category"] or DEFAULT_CLUB_SETTINGS["club_category"],
        "CLUB_LOGO_MARK": (merged["logo_mark"] or "CL")[:4].upper(),
        "CLUB_PRIMARY_COLOR": _sanitize_hex_color(
            merged["primary_color"], DEFAULT_CLUB_SETTINGS["primary_color"]
        ),
        "CLUB_PRIMARY_DARK_COLOR": _sanitize_hex_color(
            merged["primary_dark_color"], DEFAULT_CLUB_SETTINGS["primary_dark_color"]
        ),
        "CLUB_ACCENT_COLOR": _sanitize_hex_color(
            merged["accent_color"], DEFAULT_CLUB_SETTINGS["accent_color"]
        ),
        "CLUB_PINK_COLOR": _sanitize_hex_color(
            merged["pink_color"], DEFAULT_CLUB_SETTINGS["pink_color"]
        ),
        "CLUB_CREAM_COLOR": _sanitize_hex_color(
            merged["cream_color"], DEFAULT_CLUB_SETTINGS["cream_color"]
        ),
        "CLUB_TIMEZONE": merged["timezone"] or "Asia/Tashkent",
        "CLUB_CURRENCY": merged["currency"] or "UZS",
        "DATABASE_PATH": db_path_str,
        "MAX_CONTENT_LENGTH": 5 * 1024 * 1024,
        "AUTH_COOKIE_NAME": "club_auth_session",
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": session_cookie_secure,
        "TRUST_PROXY": trust_proxy,
        "SESSION_TTL_DAYS": session_ttl_days,
        "SMTP_HOST": smtp_host,
        "SMTP_PORT": smtp_port,
        "SMTP_USERNAME": smtp_username,
        "SMTP_PASSWORD": smtp_password,
        "SMTP_FROM_NAME": smtp_from_name,
        "APP_BASE_URL": app_base_url,
        "EMAIL_SENDER": None,
        "NOW_PROVIDER": None,
    }

    if overrides:
        app_config.update(overrides)

    # Validate timezone early so misconfiguration fails fast.
    tz_name = app_config["CLUB_TIMEZONE"]
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Invalid club time zone configured: {tz_name!r}") from exc

    db_path = Path(app_config["DATABASE_PATH"])
    app_config["DATABASE_PATH"] = str(db_path)
    app_config.setdefault("UPLOAD_FOLDER", str(db_path.parent / "uploads"))

    if "SECRET_KEY" not in app_config or not app_config["SECRET_KEY"]:
        app_config["SECRET_KEY"] = _load_or_create_secret_key(db_path.parent)

    return app_config
