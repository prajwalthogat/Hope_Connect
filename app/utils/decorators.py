from functools import wraps
from flask import abort, flash, redirect, url_for
from flask_login import current_user


def role_required(*roles: str):
    """Enforce role-based access control on views and APIs."""

    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                return redirect(url_for("auth.login"))
            if not current_user.is_active:
                flash("Your account is suspended or inactive.", "danger")
                abort(403)
            if current_user.role not in roles:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


def verified_receiver_required(view_func):
    """Ensure receiver organization is verified by Admin before claiming donations."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != "receiver":
            abort(403)
        profile = current_user.receiver_profile
        if not profile or profile.verification_status != "verified":
            flash(
                "Your organization verification is currently pending admin approval. "
                "You can browse donations, and claim once verified.",
                "warning",
            )
            return redirect(url_for("receiver.dashboard"))
        return view_func(*args, **kwargs)

    return wrapped
