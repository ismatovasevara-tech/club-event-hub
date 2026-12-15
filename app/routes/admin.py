"""Admin Dashboard, event management, and announcement routes."""

from __future__ import annotations

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from app.mailer import dispatch_emails, is_smtp_configured
from app.routes import (
    admin_required,
    get_current_utc,
    get_db,
    require_valid_csrf,
)
from app.services import (
    ServiceError,
    cancel_event,
    create_event,
    format_user_display_name,
    get_admin_unread_chat_count,
    get_all_member_emails,
    get_event_detail,
    list_admin_chat_threads,
    list_all_events_for_admin,
    list_all_members_for_admin,
    list_member_chat_messages,
    list_recent_announcements,
    send_admin_reply,
    send_announcement,
    update_event,
)
from app.time_utils import format_timestamp
from app.uploads import delete_uploaded_image, save_uploaded_image

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _dispatch_email_payload(payload: dict | None) -> int:
    if not payload or not payload.get("recipients"):
        return 0
    return dispatch_emails(
        current_app.config,
        recipients=payload["recipients"],
        subject=payload["subject"],
        body_text=payload["body"],
        link_url=payload.get("link_path"),
    )


def _build_dashboard_context(
    db,
    tz_name: str,
    currency: str,
    now_utc,
    *,
    announcement_form: dict | None = None,
    announcement_errors: list[str] | None = None,
) -> dict:
    events = list_all_events_for_admin(db, g.user["id"], tz_name, currency, now_utc)
    upcoming_events = [e for e in events if e["display_status"] == "Upcoming"]
    past_events = [e for e in events if e["display_status"] == "Past"]
    cancelled_events = [e for e in events if e["display_status"] == "Cancelled"]
    announcements = list_recent_announcements(db, tz_name)
    members = list_all_members_for_admin(db, tz_name)
    chat_threads = list_admin_chat_threads(db, tz_name)
    unread_chats = get_admin_unread_chat_count(db)

    return {
        "events": events,
        "upcoming_count": len(upcoming_events),
        "past_count": len(past_events),
        "cancelled_count": len(cancelled_events),
        "member_count": len(members),
        "subscriber_count": sum(1 for m in members if m["role"] == "member"),
        "members": members,
        "chat_threads": chat_threads,
        "unread_chat_count": unread_chats,
        "smtp_configured": is_smtp_configured(current_app.config),
        "announcements": announcements,
        "announcement_form": announcement_form or {"title": "", "message": ""},
        "announcement_errors": announcement_errors or [],
    }


@admin_bp.route("", methods=["GET"])
@admin_bp.route("/", methods=["GET"])
@admin_required
def dashboard():
    context = _build_dashboard_context(
        get_db(),
        current_app.config["CLUB_TIMEZONE"],
        current_app.config["CLUB_CURRENCY"],
        get_current_utc(),
    )
    return render_template("admin/dashboard.html", **context)


@admin_bp.route("/events/new", methods=["GET", "POST"])
@admin_required
def create_event_view():
    form_values = {
        "title": "",
        "date": "",
        "start_time": "",
        "location": "",
        "price_uzs": "0",
        "capacity": "20",
        "description": "",
    }
    errors: list[str] = []

    if request.method == "POST":
        require_valid_csrf()
        form_values = {
            "title": request.form.get("title", ""),
            "date": request.form.get("date", ""),
            "start_time": request.form.get("start_time", ""),
            "location": request.form.get("location", ""),
            "price_uzs": request.form.get("price_uzs", ""),
            "capacity": request.form.get("capacity", ""),
            "description": request.form.get("description", ""),
        }
        upload_root = current_app.config["UPLOAD_FOLDER"]
        saved_image: str | None = None
        try:
            saved_image = save_uploaded_image(
                request.files.get("event_image"), upload_root, "events"
            )
        except ValueError as exc:
            errors = [str(exc)]
            return (
                render_template(
                    "admin/event_form.html",
                    mode="create",
                    event=None,
                    form_values=form_values,
                    errors=errors,
                ),
                400,
            )

        try:
            event = create_event(
                get_db(),
                admin_user_id=g.user["id"],
                form_data=form_values,
                tz_name=current_app.config["CLUB_TIMEZONE"],
                currency=current_app.config["CLUB_CURRENCY"],
                now_utc=get_current_utc(),
                image_filename=saved_image,
            )
            emailed = _dispatch_email_payload(event.get("email_payload"))
            msg = f"Event \"{event['title']}\" has been published and members have been notified."
            if emailed > 0:
                msg += f" Email alerts queued for {emailed} address{'es' if emailed != 1 else ''}."
            flash(msg, "success")
            return redirect(url_for("admin.dashboard"))
        except ServiceError as exc:
            if saved_image:
                delete_uploaded_image(upload_root, "events", saved_image)
            errors = exc.errors
            return (
                render_template(
                    "admin/event_form.html",
                    mode="create",
                    event=None,
                    form_values=form_values,
                    errors=errors,
                ),
                400,
            )

    return render_template(
        "admin/event_form.html",
        mode="create",
        event=None,
        form_values=form_values,
        errors=errors,
    )


@admin_bp.route("/events/<int:event_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_event_view(event_id: int):
    tz_name = current_app.config["CLUB_TIMEZONE"]
    currency = current_app.config["CLUB_CURRENCY"]
    now_utc = get_current_utc()

    event = get_event_detail(get_db(), event_id, g.user["id"], tz_name, currency, now_utc)
    if event is None:
        abort(404)

    if not event["is_upcoming"]:
        flash(
            "Only upcoming scheduled events can be edited.",
            "error",
        )
        return redirect(url_for("admin.dashboard"))

    form_values = {
        "title": event["title"],
        "date": event["date_input"],
        "start_time": event["time_input"],
        "location": event["location"],
        "price_uzs": str(event["price_uzs"]),
        "capacity": str(event["capacity"]),
        "description": event["description"],
    }
    errors: list[str] = []

    if request.method == "POST":
        require_valid_csrf()
        form_values = {
            "title": request.form.get("title", ""),
            "date": request.form.get("date", ""),
            "start_time": request.form.get("start_time", ""),
            "location": request.form.get("location", ""),
            "price_uzs": request.form.get("price_uzs", ""),
            "capacity": request.form.get("capacity", ""),
            "description": request.form.get("description", ""),
        }
        remove_image = request.form.get("remove_image") == "1"
        upload_root = current_app.config["UPLOAD_FOLDER"]
        saved_image: str | None = None
        try:
            saved_image = save_uploaded_image(
                request.files.get("event_image"), upload_root, "events"
            )
        except ValueError as exc:
            errors = [str(exc)]
            return (
                render_template(
                    "admin/event_form.html",
                    mode="edit",
                    event=event,
                    form_values=form_values,
                    errors=errors,
                ),
                400,
            )

        try:
            updated_event, notified, old_image = update_event(
                get_db(),
                event_id=event_id,
                admin_user_id=g.user["id"],
                form_data=form_values,
                tz_name=tz_name,
                currency=currency,
                now_utc=now_utc,
                new_image_filename=saved_image,
                remove_image=remove_image,
            )
            if old_image:
                delete_uploaded_image(upload_root, "events", old_image)
            emailed = _dispatch_email_payload(updated_event.get("email_payload"))
            msg = f"Event \"{updated_event['title']}\" has been updated."
            if notified > 0:
                msg += f" {notified} registered participant{'s were' if notified != 1 else ' was'} notified of the changes."
            if emailed > 0:
                msg += f" Email alerts queued for {emailed} address{'es' if emailed != 1 else ''}."
            flash(msg, "success")
            return redirect(url_for("admin.dashboard"))
        except ServiceError as exc:
            if saved_image:
                delete_uploaded_image(upload_root, "events", saved_image)
            if exc.status_code == 404:
                abort(404)
            errors = exc.errors
            return (
                render_template(
                    "admin/event_form.html",
                    mode="edit",
                    event=event,
                    form_values=form_values,
                    errors=errors,
                ),
                400,
            )

    return render_template(
        "admin/event_form.html",
        mode="edit",
        event=event,
        form_values=form_values,
        errors=errors,
    )


@admin_bp.route("/events/<int:event_id>/cancel", methods=["GET", "POST"])
@admin_required
def cancel_event_view(event_id: int):
    tz_name = current_app.config["CLUB_TIMEZONE"]
    currency = current_app.config["CLUB_CURRENCY"]
    now_utc = get_current_utc()

    event = get_event_detail(get_db(), event_id, g.user["id"], tz_name, currency, now_utc)
    if event is None:
        abort(404)

    if request.method == "GET":
        if not event["is_upcoming"]:
            flash("Only upcoming scheduled events can be cancelled.", "error")
            return redirect(url_for("admin.dashboard"))
        return render_template("admin/cancel_event.html", event=event, reason="", errors=[])

    require_valid_csrf()
    reason = request.form.get("reason", "")
    try:
        cancelled, notified = cancel_event(
            get_db(),
            event_id=event_id,
            admin_user_id=g.user["id"],
            reason=reason,
            tz_name=tz_name,
            currency=currency,
            now_utc=now_utc,
        )
        emailed = _dispatch_email_payload(cancelled.get("email_payload"))
        msg = f"Event \"{cancelled['title']}\" has been cancelled and registration is closed."
        if notified > 0:
            msg += f" {notified} registered participant{'s were' if notified != 1 else ' was'} notified."
        if emailed > 0:
            msg += f" Email alerts queued for {emailed} address{'es' if emailed != 1 else ''}."
        flash(msg, "success")
        return redirect(url_for("admin.dashboard"))
    except ServiceError as exc:
        if exc.status_code == 404:
            abort(404)
        flash(exc.message, "error")
        return redirect(url_for("admin.dashboard"))


@admin_bp.route("/announcements", methods=["POST"])
@admin_required
def send_announcement_view():
    require_valid_csrf()
    title = request.form.get("title", "")
    message = request.form.get("message", "")

    db = get_db()
    tz_name = current_app.config["CLUB_TIMEZONE"]
    currency = current_app.config["CLUB_CURRENCY"]
    now_utc = get_current_utc()

    try:
        recipient_count = send_announcement(
            db,
            admin_user_id=g.user["id"],
            title=title,
            message=message,
            now_utc=now_utc,
        )
        email_recipients = get_all_member_emails(db)
        emailed = dispatch_emails(
            current_app.config,
            recipients=email_recipients,
            subject=f"Announcement: {title.strip()}",
            body_text=message.strip(),
            link_url="/notifications",
        )
        msg = f"Announcement sent to {recipient_count} club member{'s' if recipient_count != 1 else ''}."
        if emailed > 0:
            msg += f" Email alerts queued for {emailed} address{'es' if emailed != 1 else ''}."
        flash(msg, "success")
        return redirect(url_for("admin.dashboard"))
    except ServiceError as exc:
        context = _build_dashboard_context(
            db,
            tz_name,
            currency,
            now_utc,
            announcement_form={"title": title, "message": message},
            announcement_errors=exc.errors,
        )
        return render_template("admin/dashboard.html", **context), 400


def _load_member_summary(db, member_id: int, tz_name: str) -> dict | None:
    row = db.execute(
        """
        SELECT
            u.id, u.username, u.email, u.first_name, u.last_name, u.role, u.created_at,
            (SELECT COUNT(*) FROM Registrations r WHERE r.user_id = u.id) AS registered_events_count
        FROM Users u
        WHERE u.id = ?
        """,
        (member_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"] or "",
        "display_name": format_user_display_name(row),
        "role": row["role"],
        "role_display": "Admin" if row["role"] == "admin" else "Member",
        "created_at_display": format_timestamp(row["created_at"], tz_name),
        "registered_events_count": int(row["registered_events_count"]),
    }


@admin_bp.route("/messages", methods=["GET"])
@admin_required
def messages_inbox():
    db = get_db()
    tz_name = current_app.config["CLUB_TIMEZONE"]
    threads = list_admin_chat_threads(db, tz_name)
    if threads:
        return redirect(url_for("admin.message_thread", member_id=threads[0]["member_id"]))

    members = list_all_members_for_admin(db, tz_name)
    return render_template(
        "admin/messages.html",
        threads=threads,
        selected_member=None,
        messages=[],
        members=[m for m in members if m["role"] == "member"],
        reply_body="",
        reply_errors=[],
        smtp_configured=is_smtp_configured(current_app.config),
    )


@admin_bp.route("/messages/<int:member_id>", methods=["GET"])
@admin_required
def message_thread(member_id: int):
    db = get_db()
    tz_name = current_app.config["CLUB_TIMEZONE"]
    selected_member = _load_member_summary(db, member_id, tz_name)
    if selected_member is None:
        abort(404)

    messages = list_member_chat_messages(db, member_id, tz_name, mark_read_for="admin")
    threads = list_admin_chat_threads(db, tz_name)
    g.unread_chat_count = get_admin_unread_chat_count(db)

    return render_template(
        "admin/messages.html",
        threads=threads,
        selected_member=selected_member,
        messages=messages,
        members=[],
        reply_body="",
        reply_errors=[],
        smtp_configured=is_smtp_configured(current_app.config),
    )


@admin_bp.route("/messages/<int:member_id>/reply", methods=["POST"])
@admin_required
def message_reply(member_id: int):
    require_valid_csrf()
    db = get_db()
    tz_name = current_app.config["CLUB_TIMEZONE"]
    now_utc = get_current_utc()

    selected_member = _load_member_summary(db, member_id, tz_name)
    if selected_member is None:
        abort(404)

    reply_body = request.form.get("body", "")
    raw_event_id = (request.form.get("event_id") or "").strip()
    event_id = int(raw_event_id) if raw_event_id.isdigit() else None

    try:
        _msg, email_payload = send_admin_reply(
            db,
            admin_id=g.user["id"],
            member_id=member_id,
            body=reply_body,
            event_id=event_id,
            tz_name=tz_name,
            now_utc=now_utc,
        )
        emailed = _dispatch_email_payload(email_payload)
        flash_msg = f"Reply sent to {selected_member['display_name']}."
        if emailed > 0:
            flash_msg += " Email notification queued."
        flash(flash_msg, "success")
        return redirect(url_for("admin.message_thread", member_id=member_id))
    except ServiceError as exc:
        messages = list_member_chat_messages(db, member_id, tz_name)
        threads = list_admin_chat_threads(db, tz_name)
        return (
            render_template(
                "admin/messages.html",
                threads=threads,
                selected_member=selected_member,
                messages=messages,
                members=[],
                reply_body=reply_body,
                reply_errors=exc.errors,
                smtp_configured=is_smtp_configured(current_app.config),
            ),
            400,
        )
