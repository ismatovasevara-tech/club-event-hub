"""SMTP / Gmail email notification delivery with non-blocking background dispatch."""

from __future__ import annotations

import logging
import smtplib
import ssl
import threading
from email.message import EmailMessage
from typing import Any, Callable, Iterable

logger = logging.getLogger(__name__)


def is_smtp_configured(config: dict[str, Any]) -> bool:
    """Return True when SMTP credentials are configured for outgoing emails."""
    return bool(config.get("SMTP_USERNAME") and config.get("SMTP_PASSWORD"))


def _send_batch_smtp(
    config: dict[str, Any],
    recipients: list[str],
    subject: str,
    body_text: str,
) -> None:
    host = str(config.get("SMTP_HOST") or "smtp.gmail.com")
    port = int(config.get("SMTP_PORT") or 587)
    username = str(config.get("SMTP_USERNAME") or "")
    password = str(config.get("SMTP_PASSWORD") or "")
    from_name = str(config.get("SMTP_FROM_NAME") or config.get("CLUB_NAME") or "Horizon Club")

    if not username or not password or not recipients:
        return

    context = ssl.create_default_context()
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=15, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=15)
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()

        with server:
            server.login(username, password)
            for recipient in recipients:
                msg = EmailMessage()
                msg["From"] = f"{from_name} <{username}>"
                msg["To"] = recipient
                msg["Subject"] = subject
                msg.set_content(body_text)
                try:
                    server.send_message(msg)
                except Exception as exc:
                    logger.warning("Failed sending email to %s: %s", recipient, exc)
    except Exception as exc:
        logger.warning("SMTP email delivery failed (%s:%s): %s", host, port, exc)


def dispatch_emails(
    config: dict[str, Any],
    recipients: Iterable[str],
    subject: str,
    body_text: str,
    link_url: str | None = None,
) -> int:
    """Queue email notifications to all valid email recipients.

    Uses an optional config['EMAIL_SENDER'] callback in tests, or sends asynchronously
    via Gmail/SMTP when SMTP_USERNAME and SMTP_PASSWORD are configured.
    """
    seen: set[str] = set()
    clean_recipients: list[str] = []
    for raw in recipients:
        addr = (raw or "").strip().lower()
        if addr and "@" in addr and "." in addr.split("@", 1)[-1] and addr not in seen:
            seen.add(addr)
            clean_recipients.append(addr)

    if not clean_recipients:
        return 0

    full_body = body_text.strip()
    base_url = str(config.get("APP_BASE_URL") or "").rstrip("/")
    if link_url:
        target = f"{base_url}{link_url}" if base_url and link_url.startswith("/") else link_url
        full_body += f"\n\nView details: {target}"

    club_name = str(config.get("CLUB_NAME") or "Horizon Club")
    full_body += f"\n\n— {club_name}"

    custom_sender: Callable[[list[str], str, str], None] | None = config.get("EMAIL_SENDER")
    if custom_sender is not None:
        custom_sender(clean_recipients, subject, full_body)
        return len(clean_recipients)

    if not is_smtp_configured(config):
        logger.info(
            "SMTP not configured; skipped sending email '%s' to %d recipient(s).",
            subject,
            len(clean_recipients),
        )
        return 0

    thread = threading.Thread(
        target=_send_batch_smtp,
        args=(dict(config), clean_recipients, subject, full_body),
        daemon=True,
    )
    thread.start()
    return len(clean_recipients)
