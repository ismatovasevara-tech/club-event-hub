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
    get_event_detail,
    list_all_events_for_admin,
    list_recent_announcements,
    send_announcement,
    update_event,
)
from app.uploads import delete_uploaded_image, save_uploaded_image

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("", methods=["GET"])
@admin_bp.route("/", methods=["GET"])
@admin_required
def dashboard():
    db = get_db()
    tz_name = current_app.config["CLUB_TIMEZONE"]
    currency = current_app.config["CLUB_CURRENCY"]
    now_utc = get_current_utc()

    events = list_all_events_for_admin(db, g.user["id"], tz_name, currency, now_utc)
    upcoming_events = [e for e in events if e["display_status"] == "Upcoming"]
    past_events = [e for e in events if e["display_status"] == "Past"]
    cancelled_events = [e for e in events if e["display_status"] == "Cancelled"]
    announcements = list_recent_announcements(db, tz_name)

    member_count = int(db.execute("SELECT COUNT(*) AS cnt FROM Users").fetchone()["cnt"])

    return render_template(
        "admin/dashboard.html",
        events=events,
        upcoming_count=len(upcoming_events),
        past_count=len(past_events),
        cancelled_count=len(cancelled_events),
        member_count=member_count,
        announcements=announcements,
        announcement_form={"title": "", "message": ""},
        announcement_errors=[],
    )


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
            flash(
                f"Event \"{event['title']}\" has been published and members have been notified.",
                "success",
            )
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
            msg = f"Event \"{updated_event['title']}\" has been updated."
            if notified > 0:
                msg += f" {notified} registered participant{'s were' if notified != 1 else ' was'} notified of the changes."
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
        msg = f"Event \"{cancelled['title']}\" has been cancelled and registration is closed."
        if notified > 0:
            msg += f" {notified} registered participant{'s were' if notified != 1 else ' was'} notified."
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
        flash(
            f"Announcement sent to {recipient_count} club member{'s' if recipient_count != 1 else ''}.",
            "success",
        )
        return redirect(url_for("admin.dashboard"))
    except ServiceError as exc:
        events = list_all_events_for_admin(db, g.user["id"], tz_name, currency, now_utc)
        announcements = list_recent_announcements(db, tz_name)
        member_count = int(db.execute("SELECT COUNT(*) AS cnt FROM Users").fetchone()["cnt"])
        return (
            render_template(
                "admin/dashboard.html",
                events=events,
                upcoming_count=sum(1 for e in events if e["display_status"] == "Upcoming"),
                past_count=sum(1 for e in events if e["display_status"] == "Past"),
                cancelled_count=sum(1 for e in events if e["display_status"] == "Cancelled"),
                member_count=member_count,
                announcements=announcements,
                announcement_form={"title": title, "message": message},
                announcement_errors=exc.errors,
            ),
            400,
        )
