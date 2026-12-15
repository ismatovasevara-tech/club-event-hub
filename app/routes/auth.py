"""Authentication and profile routes."""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)

from app.routes import (
    get_current_utc,
    get_db,
    is_safe_redirect_url,
    login_required,
    require_valid_csrf,
)
from app.services import (
    ServiceError,
    authenticate_user,
    create_session,
    delete_session,
    get_unread_notification_count,
    list_my_events,
    register_user,
    update_user_profile,
)
from app.time_utils import format_timestamp
from app.uploads import delete_uploaded_image, save_uploaded_image

auth_bp = Blueprint("auth", __name__)


def _set_session_cookie(response, raw_token: str) -> None:
    max_age = int(current_app.config["SESSION_TTL_DAYS"]) * 24 * 60 * 60
    response.set_cookie(
        current_app.config["AUTH_COOKIE_NAME"],
        raw_token,
        max_age=max_age,
        httponly=bool(current_app.config["SESSION_COOKIE_HTTPONLY"]),
        samesite=current_app.config["SESSION_COOKIE_SAMESITE"],
        secure=bool(current_app.config["SESSION_COOKIE_SECURE"]),
        path="/",
    )


def _clear_session_cookie(response) -> None:
    response.delete_cookie(
        current_app.config["AUTH_COOKIE_NAME"],
        path="/",
        samesite=current_app.config["SESSION_COOKIE_SAMESITE"],
    )


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("member.upcoming_events"))

    next_url = request.args.get("next") or request.form.get("next") or ""
    email_value = ""
    error_message: str | None = None

    if request.method == "POST":
        require_valid_csrf()
        email_value = (
            request.form.get("email")
            or request.form.get("username")
            or ""
        ).strip()
        password = request.form.get("password") or ""

        user = authenticate_user(get_db(), email_value, password)
        if user is None:
            error_message = "Incorrect email or password."
            return (
                render_template(
                    "auth/login.html",
                    email=email_value,
                    username=email_value,
                    error_message=error_message,
                    next_url=next_url,
                ),
                401,
            )

        raw_token, _ = create_session(
            get_db(),
            user["id"],
            int(current_app.config["SESSION_TTL_DAYS"]),
            get_current_utc(),
        )
        destination = (
            next_url
            if is_safe_redirect_url(next_url)
            else url_for("member.upcoming_events")
        )
        response = make_response(redirect(destination))
        _set_session_cookie(response, raw_token)
        return response

    return render_template(
        "auth/login.html",
        email=email_value,
        username=email_value,
        error_message=error_message,
        next_url=next_url,
    )


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("member.upcoming_events"))

    email_value = ""
    errors: list[str] = []

    if request.method == "POST":
        require_valid_csrf()
        email_value = (
            request.form.get("email")
            or request.form.get("username")
            or ""
        ).strip()
        password = request.form.get("password") or ""

        try:
            # Public registration requires a valid email and always assigns the Member role.
            user = register_user(
                get_db(),
                username=email_value,
                email=email_value,
                password=password,
                now_utc=get_current_utc(),
                role="member",
                require_email=True,
            )
        except ServiceError as exc:
            errors = exc.errors
            return (
                render_template(
                    "auth/register.html",
                    email=email_value,
                    username=email_value,
                    errors=errors,
                ),
                400,
            )

        raw_token, _ = create_session(
            get_db(),
            user["id"],
            int(current_app.config["SESSION_TTL_DAYS"]),
            get_current_utc(),
        )
        flash("Welcome! Your member account has been created.", "success")
        response = make_response(redirect(url_for("member.upcoming_events")))
        _set_session_cookie(response, raw_token)
        return response

    return render_template(
        "auth/register.html",
        email=email_value,
        username=email_value,
        errors=errors,
    )


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    require_valid_csrf()
    raw_token = request.cookies.get(current_app.config["AUTH_COOKIE_NAME"])
    delete_session(get_db(), raw_token)
    flash("You have been logged out.", "success")
    response = make_response(redirect(url_for("auth.login")))
    _clear_session_cookie(response)
    return response


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    tz_name = current_app.config["CLUB_TIMEZONE"]
    currency = current_app.config["CLUB_CURRENCY"]
    now_utc = get_current_utc()
    db = get_db()

    form_values = {
        "email": g.user.get("email", ""),
        "first_name": g.user.get("first_name", ""),
        "last_name": g.user.get("last_name", ""),
        "bio": g.user.get("bio", ""),
    }
    errors: list[str] = []

    if request.method == "POST":
        require_valid_csrf()
        submitted_email = request.form.get("email")
        form_values = {
            "email": submitted_email if submitted_email is not None else g.user.get("email", ""),
            "first_name": request.form.get("first_name", ""),
            "last_name": request.form.get("last_name", ""),
            "bio": request.form.get("bio", ""),
        }
        remove_avatar = request.form.get("remove_photo") == "1"
        upload_root = current_app.config["UPLOAD_FOLDER"]
        saved_avatar: str | None = None

        try:
            saved_avatar = save_uploaded_image(
                request.files.get("profile_photo"), upload_root, "profiles"
            )
        except ValueError as exc:
            errors.append(str(exc))

        if not errors:
            try:
                updated_user, old_avatar = update_user_profile(
                    db,
                    user_id=g.user["id"],
                    first_name=form_values["first_name"],
                    last_name=form_values["last_name"],
                    bio=form_values["bio"],
                    new_avatar_filename=saved_avatar,
                    remove_avatar=remove_avatar,
                    email=submitted_email,
                )
                g.user = updated_user
                if old_avatar:
                    delete_uploaded_image(upload_root, "profiles", old_avatar)
                flash("Your profile has been updated.", "success")
                return redirect(url_for("auth.profile"))
            except ServiceError as exc:
                if saved_avatar:
                    delete_uploaded_image(upload_root, "profiles", saved_avatar)
                errors = exc.errors

    my_events = list_my_events(db, g.user["id"], tz_name, currency, now_utc)
    for ev in my_events:
        parts = (ev.get("date_display") or "").replace(",", "").split()
        ev["month_short"] = parts[0].upper() if len(parts) >= 1 else ""
        ev["day_num"] = parts[1].zfill(2) if len(parts) >= 2 else ""

    ticket_event = None
    ticket_param = request.args.get("ticket")
    if ticket_param and ticket_param.isdigit():
        target_id = int(ticket_param)
        for ev in my_events:
            if ev["id"] == target_id:
                ticket_event = ev
                break

    upcoming_count = sum(1 for ev in my_events if ev["display_status"] == "Upcoming")
    unread_count = get_unread_notification_count(db, g.user["id"])

    status_code = 400 if errors else 200
    return (
        render_template(
            "member/profile.html",
            role_display="Admin" if g.user["role"] == "admin" else "Member",
            member_since=format_timestamp(g.user["created_at"], tz_name),
            my_events=my_events,
            ticket_event=ticket_event,
            total_my_events=len(my_events),
            upcoming_my_events=upcoming_count,
            unread_count=unread_count,
            form_values=form_values,
            errors=errors,
        ),
        status_code,
    )
