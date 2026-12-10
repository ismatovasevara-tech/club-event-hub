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
    list_my_events,
    list_past_events,
    list_upcoming_events,
    list_user_notifications,
    mark_all_notifications_read,
    mark_notification_read,
    sign_up_for_event,
    withdraw_from_event,
)

member_bp = Blueprint("member", __name__)


@member_bp.route("/", methods=["GET"])
@login_required
def index():
    return redirect(url_for("member.upcoming_events"))


@member_bp.route("/events/upcoming", methods=["GET"])
@login_required
def upcoming_events():
    events = list_upcoming_events(
        get_db(),
        g.user["id"],
        current_app.config["CLUB_TIMEZONE"],
        current_app.config["CLUB_CURRENCY"],
        get_current_utc(),
    )
    return render_template(
        "member/events_list.html",
        page_title="Upcoming Events",
        page_subtitle=f"Scheduled events starting soon, shown in {current_app.config['CLUB_TIMEZONE']} time.",
        active_nav="upcoming",
        events=events,
        empty_title="No upcoming events yet",
        empty_message="Check back soon for new club activities and workshops.",
    )


@member_bp.route("/events/current", methods=["GET"])
@login_required
def current_events():
    events = list_current_events(
        get_db(),
        g.user["id"],
        current_app.config["CLUB_TIMEZONE"],
        current_app.config["CLUB_CURRENCY"],
        get_current_utc(),
    )
    return render_template(
        "member/events_list.html",
        page_title="Current Events",
        page_subtitle=f"Club events taking place today ({current_app.config['CLUB_TIMEZONE']}).",
        active_nav="current",
        events=events,
        empty_title="No events scheduled for today",
        empty_message="Browse Upcoming Events to reserve a spot for our next gathering.",
    )


@member_bp.route("/uploads/<any(events, profiles):category>/<filename>", methods=["GET"])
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
    events = list_past_events(
        get_db(),
        g.user["id"],
        current_app.config["CLUB_TIMEZONE"],
        current_app.config["CLUB_CURRENCY"],
        get_current_utc(),
    )
    return render_template(
        "member/events_list.html",
        page_title="Past Events",
        page_subtitle=f"Completed club events ordered from most recent to oldest ({current_app.config['CLUB_TIMEZONE']}).",
        active_nav="past",
        events=events,
        empty_title="No past events yet",
        empty_message="Events will appear here after their scheduled start time passes.",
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
    tz_name = current_app.config["CLUB_TIMEZONE"]
    event = get_event_detail(
        get_db(),
        event_id,
        g.user["id"],
        tz_name,
        current_app.config["CLUB_CURRENCY"],
        get_current_utc(),
    )
    if event is None:
        abort(404)

    participants = []
    if g.user["role"] == "admin":
        participants = list_event_participants(get_db(), event_id, tz_name)

    return render_template(
        "member/event_detail.html",
        event=event,
        participants=participants,
    )


@member_bp.route("/events/<int:event_id>/signup", methods=["POST"])
@login_required
def event_signup(event_id: int):
    require_valid_csrf()
    try:
        sign_up_for_event(get_db(), event_id, g.user["id"], get_current_utc())
        flash(
            "You are signed up for this event! It has been added to My Events.",
            "success",
        )
    except ServiceError as exc:
        if exc.status_code == 404:
            abort(404)
        flash(exc.message, "error")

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
    if next_view == "my_events":
        return redirect(url_for("member.my_events"))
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
