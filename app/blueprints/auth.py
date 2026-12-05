import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlparse
from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app
from flask_login import login_user, logout_user, current_user, login_required
from app.extensions import db, limiter
from app.forms.auth_forms import (
    LoginForm,
    DonorRegisterForm,
    ReceiverRegisterForm,
    VolunteerRegisterForm,
    ForgotPasswordForm,
    ResetPasswordForm,
)
from app.models.operations import Locality, NotificationPreference
from app.models.user import (
    User,
    Donor,
    Receiver,
    Volunteer,
    PasswordResetToken,
    EmailVerificationToken,
    utcnow,
)
from app.services.audit_service import log_audit
from app.services.matching_service import resolve_locality_coords
from app.services.notification_service import notify_user, send_email_notification
from app.services.upload_service import save_validated_document, save_validated_image, UploadValidationError
from app.utils.helpers import normalize_indian_phone

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def _redirect_for_role(role: str) -> str:
    mapping = {
        "donor": "donor.dashboard",
        "receiver": "receiver.dashboard",
        "volunteer": "volunteer.dashboard",
        "admin": "admin.dashboard",
    }
    return url_for(mapping.get(role, "public.index"))


def _is_safe_next(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.netloc and not parsed.scheme and target.startswith("/")


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("15 per minute")
def login():
    if current_user.is_authenticated:
        return redirect(_redirect_for_role(current_user.role))

    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User.query.filter_by(email=email, is_deleted=False).first()
        if not user or not user.check_password(form.password.data):
            log_audit("auth_login_failed", "user", details={"email": email})
            db.session.commit()
            flash("Invalid email or password.", "danger")
            return render_template("auth/login.html", form=form)

        if user.is_suspended or not user.is_active_account:
            flash("Your account has been suspended or deactivated. Contact HopeConnect support.", "danger")
            return render_template("auth/login.html", form=form)

        user.last_login_at = utcnow()
        login_user(user, remember=form.remember_me.data)
        log_audit("auth_login_success", "user", target_id=user.id, actor_id=user.id)
        db.session.commit()

        flash(f"Welcome back, {user.full_name}!", "success")
        next_page = request.args.get("next")
        if _is_safe_next(next_page):
            return redirect(next_page)
        return redirect(_redirect_for_role(user.role))

    return render_template("auth/login.html", form=form)


@auth_bp.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def register():
    if current_user.is_authenticated:
        return redirect(_redirect_for_role(current_user.role))

    active_tab = request.args.get("role", request.form.get("account_role", "donor"))
    if active_tab not in ("donor", "receiver", "volunteer"):
        active_tab = "donor"

    donor_form = DonorRegisterForm(prefix="donor")
    receiver_form = ReceiverRegisterForm(prefix="receiver")
    volunteer_form = VolunteerRegisterForm(prefix="volunteer")
    localities = Locality.query.filter_by(is_active=True).order_by(Locality.name.asc()).all()

    if request.method == "POST":
        role = request.form.get("account_role", "donor")
        if role == "donor" and donor_form.validate_on_submit():
            email = donor_form.email.data.strip().lower()
            if User.query.filter_by(email=email).first():
                flash("An account with this email already exists.", "warning")
                return render_template(
                    "auth/register.html",
                    active_tab="donor",
                    donor_form=donor_form,
                    receiver_form=receiver_form,
                    volunteer_form=volunteer_form,
                    localities=localities,
                )

            user = User(
                email=email,
                role="donor",
                full_name=donor_form.full_name.data.strip(),
                phone=normalize_indian_phone(donor_form.phone.data),
            )
            user.set_password(donor_form.password.data)
            db.session.add(user)
            db.session.flush()

            lat = donor_form.latitude.data
            lng = donor_form.longitude.data
            if lat is None or lng is None:
                lat, lng = resolve_locality_coords(donor_form.locality.data, donor_form.city.data)

            donor = Donor(
                user_id=user.id,
                donor_type=donor_form.donor_type.data,
                business_name=(donor_form.business_name.data or "").strip() or None,
                address=donor_form.address.data.strip(),
                city=donor_form.city.data.strip() or "Mysuru",
                locality=donor_form.locality.data.strip(),
                pincode=donor_form.pincode.data.strip(),
                latitude=lat,
                longitude=lng,
            )
            db.session.add(donor)
            db.session.add(NotificationPreference(user_id=user.id))
            _create_email_token(user)
            log_audit("donor_registered", "user", target_id=user.id, actor_id=user.id)
            db.session.commit()

            login_user(user)
            flash("Welcome to HopeConnect Mysuru! Your donor account is ready.", "success")
            return redirect(url_for("donor.dashboard"))

        if role == "receiver" and receiver_form.validate_on_submit():
            email = receiver_form.email.data.strip().lower()
            if User.query.filter_by(email=email).first():
                flash("An account with this email already exists.", "warning")
                return render_template(
                    "auth/register.html",
                    active_tab="receiver",
                    donor_form=donor_form,
                    receiver_form=receiver_form,
                    volunteer_form=volunteer_form,
                    localities=localities,
                )

            doc_path = None
            logo_path = None
            try:
                if receiver_form.registration_doc.data and receiver_form.registration_doc.data.filename:
                    doc_res = save_validated_document(receiver_form.registration_doc.data, subfolder="receiver_docs")
                    doc_path = doc_res["rel_path"]
                if receiver_form.organization_logo.data and receiver_form.organization_logo.data.filename:
                    logo_res = save_validated_image(receiver_form.organization_logo.data, subfolder="logos", public=True)
                    logo_path = logo_res["rel_path"]
            except UploadValidationError as exc:
                flash(str(exc), "danger")
                return render_template(
                    "auth/register.html",
                    active_tab="receiver",
                    donor_form=donor_form,
                    receiver_form=receiver_form,
                    volunteer_form=volunteer_form,
                    localities=localities,
                )

            user = User(
                email=email,
                role="receiver",
                full_name=receiver_form.admin_officer_name.data.strip(),
                phone=normalize_indian_phone(receiver_form.contact_number.data),
            )
            user.set_password(receiver_form.password.data)
            db.session.add(user)
            db.session.flush()

            lat = receiver_form.latitude.data
            lng = receiver_form.longitude.data
            if lat is None or lng is None:
                lat, lng = resolve_locality_coords(receiver_form.locality.data, receiver_form.city.data)

            receiver = Receiver(
                user_id=user.id,
                organization_name=receiver_form.organization_name.data.strip(),
                organization_type=receiver_form.organization_type.data,
                admin_officer_name=receiver_form.admin_officer_name.data.strip(),
                contact_number=normalize_indian_phone(receiver_form.contact_number.data),
                telephone_number=(receiver_form.telephone_number.data or "").strip() or None,
                full_address=receiver_form.full_address.data.strip(),
                city=receiver_form.city.data.strip() or "Mysuru",
                locality=receiver_form.locality.data.strip(),
                pincode=receiver_form.pincode.data.strip(),
                people_served=receiver_form.people_served.data,
                description=receiver_form.description.data.strip(),
                preferred_categories=receiver_form.preferred_categories.data.strip() or "Food,Clothes,Essentials,Celebration",
                registration_doc_path=doc_path,
                logo_path=logo_path,
                latitude=lat,
                longitude=lng,
                verification_status="pending",
            )
            db.session.add(receiver)
            db.session.add(NotificationPreference(user_id=user.id))
            _create_email_token(user)

            # Notify admins of new receiver pending verification
            admins = User.query.filter_by(role="admin", is_deleted=False).all()
            for adm in admins:
                notify_user(
                    adm.id,
                    "New Organization Verification Request",
                    f"{receiver.organization_name} ({receiver.locality}) registered and requires admin verification.",
                    category="verification",
                    link_url=url_for("admin.receivers"),
                )

            log_audit("receiver_registered_pending", "receiver", target_id=user.id, actor_id=user.id)
            db.session.commit()

            login_user(user)
            flash(
                "Organization registered! Admin verification is mandatory before claiming donations.",
                "info",
            )
            return redirect(url_for("receiver.dashboard"))

        if role == "volunteer" and volunteer_form.validate_on_submit():
            email = volunteer_form.email.data.strip().lower()
            if User.query.filter_by(email=email).first():
                flash("An account with this email already exists.", "warning")
                return render_template(
                    "auth/register.html",
                    active_tab="volunteer",
                    donor_form=donor_form,
                    receiver_form=receiver_form,
                    volunteer_form=volunteer_form,
                    localities=localities,
                )

            user = User(
                email=email,
                role="volunteer",
                full_name=volunteer_form.full_name.data.strip(),
                phone=normalize_indian_phone(volunteer_form.phone.data),
            )
            user.set_password(volunteer_form.password.data)
            db.session.add(user)
            db.session.flush()

            lat = volunteer_form.latitude.data
            lng = volunteer_form.longitude.data
            if lat is None or lng is None:
                lat, lng = resolve_locality_coords(volunteer_form.locality.data, volunteer_form.city.data)

            vol = Volunteer(
                user_id=user.id,
                city=volunteer_form.city.data.strip() or "Mysuru",
                locality=volunteer_form.locality.data.strip(),
                address=(volunteer_form.address.data or "").strip() or None,
                pincode=(volunteer_form.pincode.data or "").strip() or None,
                vehicle_type=volunteer_form.vehicle_type.data,
                service_radius_km=volunteer_form.service_radius_km.data,
                latitude=lat,
                longitude=lng,
            )
            db.session.add(vol)
            db.session.add(NotificationPreference(user_id=user.id))
            _create_email_token(user)
            log_audit("volunteer_registered", "user", target_id=user.id, actor_id=user.id)
            db.session.commit()

            login_user(user)
            flash("Welcome aboard! Your Mysuru Volunteer profile is active.", "success")
            return redirect(url_for("volunteer.dashboard"))

        active_tab = role

    return render_template(
        "auth/register.html",
        active_tab=active_tab,
        donor_form=donor_form,
        receiver_form=receiver_form,
        volunteer_form=volunteer_form,
        localities=localities,
    )


def _create_email_token(user: User) -> str:
    raw = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    db.session.add(
        EmailVerificationToken(
            user_id=user.id,
            token_hash=digest,
            expires_at=utcnow() + timedelta(hours=24),
        )
    )
    try:
        verify_url = url_for("auth.verify_email", token=raw, _external=True)
        send_email_notification(
            user.email,
            "Verify your HopeConnect Mysuru email",
            f"Hello {user.full_name},\n\nPlease verify your email address:\n{verify_url}\n\nThank you for supporting Mysuru!",
        )
    except RuntimeError:
        pass
    return raw


@auth_bp.route("/verify-email/<token>")
def verify_email(token: str):
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    record = EmailVerificationToken.query.filter_by(token_hash=digest).first()
    if not record or record.used_at is not None or record.expires_at < utcnow():
        flash("Verification link is invalid or expired.", "danger")
        return redirect(url_for("auth.login"))
    record.used_at = utcnow()
    record.user.is_email_verified = True
    log_audit("email_verified", "user", target_id=record.user_id, actor_id=record.user_id)
    db.session.commit()
    flash("Email verified successfully!", "success")
    return redirect(url_for("auth.login"))


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit("8 per minute")
def forgot_password():
    form = ForgotPasswordForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User.query.filter_by(email=email, is_deleted=False).first()
        if user:
            raw = secrets.token_urlsafe(32)
            digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            db.session.add(
                PasswordResetToken(
                    user_id=user.id,
                    token_hash=digest,
                    expires_at=utcnow() + timedelta(hours=1),
                )
            )
            log_audit("password_reset_requested", "user", target_id=user.id, actor_id=user.id)
            db.session.commit()
            reset_url = url_for("auth.reset_password", token=raw, _external=True)
            send_email_notification(
                user.email,
                "HopeConnect Password Reset",
                f"Use this link within 1 hour to reset your password:\n{reset_url}",
            )
            if current_app.config.get("DEBUG") and not current_app.config.get("MAIL_USERNAME"):
                flash(f"[Dev Mode] Mail not configured. Reset link: {reset_url}", "info")
        flash("If an account matches that email, a password reset link has been sent.", "info")
        return redirect(url_for("auth.login"))
    return render_template("auth/forgot_password.html", form=form)


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token: str):
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    record = PasswordResetToken.query.filter_by(token_hash=digest).first()
    if not record or record.used_at is not None or record.expires_at < utcnow():
        flash("Password reset link is invalid or has expired.", "danger")
        return redirect(url_for("auth.forgot_password"))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        record.user.set_password(form.password.data)
        record.used_at = utcnow()
        log_audit("password_reset_completed", "user", target_id=record.user_id, actor_id=record.user_id)
        db.session.commit()
        flash("Your password has been updated. Please sign in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", form=form)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    log_audit("auth_logout", "user", target_id=current_user.id, actor_id=current_user.id)
    db.session.commit()
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("public.index"))
