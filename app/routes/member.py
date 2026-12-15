"""Member dashboard, event browsing, attendance, and notification routes."""

from __future__ import annotations

from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from app.i18n import translate
from app.mailer import dispatch_emails
from app.routes import (
    get_current_utc,
    get_db,
    login_required,
    require_valid_csrf,
)
from app.services import (
    ServiceError,
    get_event_detail,
    get_unread_notification_count,
    list_current_events,
    list_event_participants,
    list_event_posts,
    list_member_chat_messages,
    list_my_events,
    list_past_events,
    list_upcoming_events,
    list_user_notifications,
    mark_all_notifications_read,
    mark_notification_read,
    send_member_question,
    sign_up_for_event,
    withdraw_from_event,
)

member_bp = Blueprint("member", __name__)


_STOP_WORDS = {"the", "and", "for", "with", "club", "event", "at", "in", "of", "to", "a", "an", "on"}


def _title_keywords(title: str) -> set[str]:
    words = [w.strip(".,!?:;-&()").lower() for w in (title or "").split()]
    return {w for w in words if len(w) >= 3 and w not in _STOP_WORDS}


def _attach_catalogue_display_fields(
    events: list[dict],
    available_pool: list[dict],
) -> None:
    """Attach vintage date parts (day/month) and similar/next-session suggestions for full events."""
    open_candidates = [
        ev for ev in available_pool if ev["is_upcoming"] and not ev["is_full"] and not ev["is_registered"]
    ]
    for ev in events:
        # Derive compact day & month tokens from date_display (e.g., "Dec 13, 2026")
        parts = (ev.get("date_display") or "").replace(",", "").split()
        ev["month_short"] = parts[0].upper() if len(parts) >= 1 else ""
        ev["day_num"] = parts[1].zfill(2) if len(parts) >= 2 else ""

        ev["suggested_event"] = None
        if not (ev["is_upcoming"] and ev["is_full"] and not ev["is_registered"]):
            continue

        ev_words = _title_keywords(ev["title"])
        ev_loc = (ev.get("location") or "").strip().lower()
        best = None
        best_score = -1

        for cand in open_candidates:
            if cand["id"] == ev["id"]:
                continue
            overlap = len(ev_words & _title_keywords(cand["title"]))
            same_loc = 1 if ev_loc and ev_loc == (cand.get("location") or "").strip().lower() else 0
            score = overlap * 2 + same_loc
            if score > best_score:
                best_score = score
                best = cand

        if best is not None:
            ev["suggested_event"] = {
                "id": best["id"],
                "title": best["title"],
                "date_display": best["date_display"],
                "time_display": best["time_display"],
                "remaining_places": best["remaining_places"],
                "price_display": best["price_display"],
                "is_similar": best_score > 0,
            }


def _resolve_ticket_event(events: list[dict], ticket_param: str | None) -> dict | None:
    """Return the signed-in user's confirmed event for the inline Digital Ticket banner."""
    if not ticket_param or not ticket_param.isdigit():
        return None
    target_id = int(ticket_param)
    for ev in events:
        if ev["id"] == target_id and ev["is_registered"]:
            return ev
    return None


def _resolve_sold_out_event(events: list[dict], sold_out_param: str | None) -> dict | None:
    """Return a full/unavailable event for the top Sold Out + suggestion alert banner."""
    if not sold_out_param or not sold_out_param.isdigit():
        return None
    target_id = int(sold_out_param)
    for ev in events:
        if ev["id"] == target_id and ev["is_full"] and not ev["is_registered"]:
            return ev
    return None


def _count_my_events(conn, user_id: int) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM Registrations WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    return int(row["cnt"])


@member_bp.route("/", methods=["GET"])
@login_required
def index():
    return redirect(url_for("member.upcoming_events"))


@member_bp.route("/events/upcoming", methods=["GET"])
@login_required
def upcoming_events():
    db = get_db()
    tz_name = current_app.config["CLUB_TIMEZONE"]
    currency = current_app.config["CLUB_CURRENCY"]
    now_utc = get_current_utc()
    events = list_upcoming_events(db, g.user["id"], tz_name, currency, now_utc)
    _attach_catalogue_display_fields(events, events)
    ticket_event = _resolve_ticket_event(events, request.args.get("ticket"))
    sold_out_event = _resolve_sold_out_event(events, request.args.get("sold_out"))
    lang = getattr(g, "lang", "en")
    return render_template(
        "member/events_list.html",
        page_title=translate(lang, "tab_upcoming"),
        page_subtitle=translate(lang, "upcoming_subtitle", tz=tz_name),
        active_nav="upcoming",
        events=events,
        posts=[],
        ticket_event=ticket_event,
        sold_out_event=sold_out_event,
        my_events_count=_count_my_events(db, g.user["id"]),
        empty_title=translate(lang, "empty_upcoming_title"),
        empty_message=translate(lang, "empty_upcoming_msg"),
    )


@member_bp.route("/events/current", methods=["GET"])
@login_required
def current_events():
    db = get_db()
    tz_name = current_app.config["CLUB_TIMEZONE"]
    currency = current_app.config["CLUB_CURRENCY"]
    now_utc = get_current_utc()
    events = list_current_events(db, g.user["id"], tz_name, currency, now_utc)
    upcoming_pool = list_upcoming_events(db, g.user["id"], tz_name, currency, now_utc)
    _attach_catalogue_display_fields(events, upcoming_pool)
    ticket_event = _resolve_ticket_event(events, request.args.get("ticket"))
    sold_out_event = _resolve_sold_out_event(events, request.args.get("sold_out"))
    lang = getattr(g, "lang", "en")
    return render_template(
        "member/events_list.html",
        page_title=translate(lang, "tab_current"),
        page_subtitle=translate(lang, "current_subtitle", tz=tz_name),
        active_nav="current",
        events=events,
        posts=[],
        ticket_event=ticket_event,
        sold_out_event=sold_out_event,
        my_events_count=_count_my_events(db, g.user["id"]),
        empty_title=translate(lang, "empty_current_title"),
        empty_message=translate(lang, "empty_current_msg"),
    )


@member_bp.route("/uploads/<any(events, profiles, posts):category>/<filename>", methods=["GET"])
@login_required
def uploaded_media(category: str, filename: str):
    safe_name = Path(filename).name
    if safe_name != filename or not safe_name:
        abort(404)
    directory = Path(current_app.config["UPLOAD_FOLDER"]) / category
    return send_from_directory(directory, safe_name)


@member_bp.route("/events/past", methods=["GET"])
@login_required
def past_events():
    db = get_db()
    tz_name = current_app.config["CLUB_TIMEZONE"]
    events = list_past_events(
        db,
        g.user["id"],
        tz_name,
        current_app.config["CLUB_CURRENCY"],
        get_current_utc(),
    )
    _attach_catalogue_display_fields(events, [])
    posts = list_event_posts(db, tz_name)
    lang = getattr(g, "lang", "en")
    return render_template(
        "member/events_list.html",
        page_title=translate(lang, "tab_past"),
        page_subtitle=translate(lang, "past_subtitle", tz=tz_name),
        active_nav="past",
        events=events,
        posts=posts,
        ticket_event=None,
        sold_out_event=None,
        my_events_count=_count_my_events(db, g.user["id"]),
        empty_title=translate(lang, "empty_past_title"),
        empty_message=translate(lang, "empty_past_msg"),
    )


@member_bp.route("/my-events", methods=["GET"])
@login_required
def my_events():
    events = list_my_events(
        get_db(),
        g.user["id"],
        current_app.config["CLUB_TIMEZONE"],
        current_app.config["CLUB_CURRENCY"],
        get_current_utc(),
    )
    return render_template(
        "member/my_events.html",
        events=events,
    )


@member_bp.route("/events/<int:event_id>", methods=["GET"])
@login_required
def event_detail(event_id: int):
    db = get_db()
    tz_name = current_app.config["CLUB_TIMEZONE"]
    event = get_event_detail(
        db,
        event_id,
        g.user["id"],
        tz_name,
        current_app.config["CLUB_CURRENCY"],
        get_current_utc(),
    )
    if event is None:
        abort(404)

    # Everyone signed into the club can see who signed up for this event.
    participants = list_event_participants(db, event_id, tz_name)
    event_posts = list_event_posts(db, tz_name, event_id=event_id)

    return render_template(
        "member/event_detail.html",
        event=event,
        participants=participants,
        event_posts=event_posts,
    )


@member_bp.route("/events/<int:event_id>/signup", methods=["POST"])
@login_required
def event_signup(event_id: int):
    require_valid_csrf()
    signup_succeeded = False
    is_full_error = False
    try:
        sign_up_for_event(get_db(), event_id, g.user["id"], get_current_utc())
        signup_succeeded = True
        flash(
            "You are signed up for this event! Your digital ticket is ready below and saved in My Events.",
            "success",
        )
    except ServiceError as exc:
        if exc.status_code == 404:
            abort(404)
        is_full_error = "full" in exc.message.lower()
        flash(exc.message, "error")

    next_view = request.form.get("return_to")
    if next_view in ("upcoming", "current"):
        if signup_succeeded:
            return redirect(url_for("auth.profile", ticket=event_id) + "#my-tickets")
        target_endpoint = "member.upcoming_events" if next_view == "upcoming" else "member.current_events"
        if is_full_error:
            return redirect(url_for(target_endpoint, sold_out=event_id))
        return redirect(url_for(target_endpoint))
    return redirect(url_for("member.event_detail", event_id=event_id))


@member_bp.route("/events/<int:event_id>/withdraw", methods=["POST"])
@login_required
def event_withdraw(event_id: int):
    require_valid_csrf()
    try:
        withdraw_from_event(get_db(), event_id, g.user["id"], get_current_utc())
        flash(
            "You have withdrawn from this event. Your place has been released and the event was removed from My Events.",
            "success",
        )
    except ServiceError as exc:
        if exc.status_code == 404:
            abort(404)
        flash(exc.message, "error")

    next_view = request.form.get("return_to")
    if next_view == "profile":
        return redirect(url_for("auth.profile") + "#my-tickets")
    if next_view == "my_events":
        return redirect(url_for("member.my_events"))
    if next_view == "upcoming":
        return redirect(url_for("member.upcoming_events"))
    if next_view == "current":
        return redirect(url_for("member.current_events"))
    return redirect(url_for("member.event_detail", event_id=event_id))


@member_bp.route("/notifications", methods=["GET"])
@login_required
def notifications():
    db = get_db()
    tz_name = current_app.config["CLUB_TIMEZONE"]
    items = list_user_notifications(db, g.user["id"], tz_name)
    unread_count = get_unread_notification_count(db, g.user["id"])
    return render_template(
        "member/notifications.html",
        notifications=items,
        unread_count=unread_count,
    )


@member_bp.route("/notifications/<int:notification_id>/read", methods=["POST"])
@login_required
def notification_mark_read(notification_id: int):
    require_valid_csrf()
    updated = mark_notification_read(get_db(), g.user["id"], notification_id, get_current_utc())
    if updated:
        flash("Notification marked as read.", "success")
    return redirect(url_for("member.notifications"))


@member_bp.route("/notifications/read-all", methods=["POST"])
@login_required
def notifications_mark_all_read():
    require_valid_csrf()
    count = mark_all_notifications_read(get_db(), g.user["id"], get_current_utc())
    if count > 0:
        flash(f"Marked {count} notification{'s' if count != 1 else ''} as read.", "success")
    else:
        flash("All notifications are already read.", "info")
    return redirect(url_for("member.notifications"))


def _parse_optional_event_id(raw: str | None) -> int | None:
    if raw and raw.strip().isdigit():
        return int(raw.strip())
    return None


@member_bp.route("/messages", methods=["GET", "POST"])
@login_required
def member_messages():
    db = get_db()
    tz_name = current_app.config["CLUB_TIMEZONE"]
    currency = current_app.config["CLUB_CURRENCY"]
    now_utc = get_current_utc()

    selected_event_id = _parse_optional_event_id(
        request.form.get("event_id") if request.method == "POST" else request.args.get("event_id")
    )
    body_value = ""
    errors: list[str] = []

    if request.method == "POST":
        require_valid_csrf()
        body_value = request.form.get("body", "")
        try:
            _msg, email_payload = send_member_question(
                db,
                member_id=g.user["id"],
                body=body_value,
                event_id=selected_event_id,
                tz_name=tz_name,
                now_utc=now_utc,
            )
            if email_payload:
                dispatch_emails(
                    current_app.config,
                    recipients=email_payload["recipients"],
                    subject=email_payload["subject"],
                    body_text=email_payload["body"],
                    link_url=email_payload.get("link_path"),
                )
            flash("Your question has been sent to the club admin.", "success")
            if selected_event_id:
                return redirect(url_for("member.member_messages", event_id=selected_event_id))
            return redirect(url_for("member.member_messages"))
        except ServiceError as exc:
            errors = exc.errors

    # Build deduplicated list of events for the optional question topic selector.
    selectable_events_map: dict[int, dict] = {}
    for ev in list_upcoming_events(db, g.user["id"], tz_name, currency, now_utc):
        selectable_events_map[ev["id"]] = ev
    for ev in list_my_events(db, g.user["id"], tz_name, currency, now_utc):
        selectable_events_map.setdefault(ev["id"], ev)

    selected_event = None
    if selected_event_id is not None:
        selected_event = selectable_events_map.get(selected_event_id)
        if selected_event is None:
            selected_event = get_event_detail(
                db, selected_event_id, g.user["id"], tz_name, currency, now_utc
            )
            if selected_event is not None:
                selectable_events_map[selected_event["id"]] = selected_event

    messages = list_member_chat_messages(
        db,
        g.user["id"],
        tz_name,
        mark_read_for="member",
    )
    g.unread_chat_count = 0

    status_code = 400 if errors else 200
    return (
        render_template(
            "member/messages.html",
            messages=messages,
            selectable_events=list(selectable_events_map.values()),
            selected_event_id=selected_event["id"] if selected_event else None,
            selected_event=selected_event,
            body_value=body_value,
            errors=errors,
        ),
        status_code,
    )
