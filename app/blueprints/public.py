import os
from pathlib import Path
from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    session,
    jsonify,
    send_from_directory,
    abort,
    current_app,
    flash,
    has_request_context,
)
from flask_login import current_user
from sqlalchemy import func, text
from app.extensions import db
from app.models.donation import Donation
from app.models.operations import Certificate, Locality, Review, QRVerification
from app.models.user import Donor, Receiver
from app.services.matching_service import find_nearby_donations
from app.services.qr_service import hash_token
from app.services.status_service import expire_overdue_donations

public_bp = Blueprint("public", __name__)


def compute_real_impact_stats(include_demo_fallback: bool = False) -> dict:
    """
    Compute live social-impact statistics strictly from database records (never fabricated).
    When include_demo_fallback=True and no real production donations exist yet (or a demo
    account is active), clearly computes from is_demo=True records and flags showing_demo=True.
    """
    real_total = Donation.query.filter(Donation.is_deleted.is_(False), Donation.is_demo.is_(False)).count()
    real_completed = Donation.query.filter(
        Donation.is_deleted.is_(False), Donation.is_demo.is_(False), Donation.status == "Completed"
    ).count()
    use_demo = False
    if include_demo_fallback:
        if has_request_context() and getattr(current_user, "is_authenticated", False) and getattr(current_user, "is_demo", False):
            use_demo = True
        elif real_completed == 0 and Donation.query.filter(Donation.is_deleted.is_(False), Donation.is_demo.is_(True), Donation.status == "Completed").count() > 0:
            use_demo = True

    base_q = Donation.query.filter(Donation.is_deleted.is_(False), Donation.is_demo.is_(use_demo))
    total_donations = base_q.count()
    completed_donations = base_q.filter(Donation.status == "Completed").count()
    available_donations = base_q.filter(Donation.status.in_(["Available", "Approved", "Submitted"])).count()

    meals_sum = (
        db.session.query(func.coalesce(func.sum(Donation.estimated_portions), 0))
        .filter(
            Donation.is_deleted.is_(False),
            Donation.is_demo.is_(use_demo),
            Donation.status == "Completed",
            Donation.category.in_(["Food", "Celebration"]),
        )
        .scalar()
        or 0
    )

    food_kg_sum = (
        db.session.query(func.coalesce(func.sum(Donation.quantity_value), 0.0))
        .filter(
            Donation.is_deleted.is_(False),
            Donation.is_demo.is_(use_demo),
            Donation.status == "Completed",
            Donation.category.in_(["Food", "Celebration"]),
            Donation.quantity_unit.ilike("%kg%"),
        )
        .scalar()
        or 0.0
    )

    non_kg_portions = (
        db.session.query(func.coalesce(func.sum(Donation.estimated_portions), 0))
        .filter(
            Donation.is_deleted.is_(False),
            Donation.is_demo.is_(use_demo),
            Donation.status == "Completed",
            Donation.category.in_(["Food", "Celebration"]),
            ~Donation.quantity_unit.ilike("%kg%"),
        )
        .scalar()
        or 0
    )

    # Transparent assumption: direct kg donations + 0.4 kg per meal portion for non-kg donations
    portion_kg_est = round(float(food_kg_sum) + (float(non_kg_portions) * 0.4), 1)

    active_donors = (
        Donor.query.join(Donor.user)
        .filter(Donor.is_demo.is_(use_demo), Donor.user.has(is_deleted=False, is_suspended=False))
        .count()
    )
    verified_orgs = Receiver.query.filter(
        Receiver.verification_status == "verified",
        Receiver.is_demo.is_(use_demo),
    ).count()

    return {
        "total_donations": int(total_donations),
        "completed_donations": int(completed_donations),
        "available_donations": int(available_donations),
        "meals_distributed": int(meals_sum),
        "active_donors": int(active_donors),
        "verified_organizations": int(verified_orgs),
        "estimated_food_waste_prevented_kg": portion_kg_est,
        "showing_demo": use_demo,
        "real_total_donations": int(real_total),
    }


@public_bp.route("/")
def index():
    expire_overdue_donations()
    stats = compute_real_impact_stats(include_demo_fallback=True)
    localities = Locality.query.filter_by(city="Mysuru", is_active=True).order_by(Locality.name.asc()).all()
    recent_donations = (
        Donation.query.filter(
            Donation.is_deleted.is_(False),
            Donation.is_demo.is_(stats["showing_demo"]),
            Donation.status.in_(["Available", "Approved", "Submitted"]),
        )
        .order_by(Donation.created_at.desc())
        .limit(6)
        .all()
    )
    testimonials = (
        Review.query.filter_by(is_approved_testimonial=True)
        .order_by(Review.created_at.desc())
        .limit(6)
        .all()
    )
    return render_template(
        "public/index.html",
        stats=stats,
        localities=localities,
        recent_donations=recent_donations,
        testimonials=testimonials,
    )


@public_bp.route("/about")
def about():
    stats = compute_real_impact_stats()
    return render_template("public/about.html", stats=stats)


@public_bp.route("/how-it-works")
def how_it_works():
    return render_template("public/how_it_works.html")


@public_bp.route("/find-donations")
def find_donations():
    expire_overdue_donations()
    city = request.args.get("city", "Mysuru").strip() or "Mysuru"
    locality = request.args.get("locality", "").strip()
    category = request.args.get("category", "All").strip()
    query_text = request.args.get("q", "").strip()

    def _to_float(val):
        try:
            return float(val) if val not in (None, "") else None
        except ValueError:
            return None

    user_lat = _to_float(request.args.get("lat"))
    user_lng = _to_float(request.args.get("lng"))
    radius_km = _to_float(request.args.get("radius_km"))
    min_qty = _to_float(request.args.get("min_qty"))

    # Show demo donations if demo user is logged in, or fallback if zero real donations exist
    if current_user.is_authenticated and getattr(current_user, "is_demo", False):
        include_demo_flag = True
    elif Donation.query.filter(Donation.is_deleted.is_(False), Donation.is_demo.is_(False)).count() > 0:
        include_demo_flag = False
    else:
        include_demo_flag = True

    matches = find_nearby_donations(
        city=city,
        locality=locality or None,
        category=category,
        min_quantity=min_qty,
        user_lat=user_lat,
        user_lng=user_lng,
        radius_km=radius_km,
        query_text=query_text or None,
        statuses=("Available", "Approved", "Requested", "Submitted"),
        include_demo=include_demo_flag,
    )
    localities = Locality.query.filter_by(is_active=True).order_by(Locality.city.asc(), Locality.name.asc()).all()
    return render_template(
        "public/find_donations.html",
        matches=matches,
        localities=localities,
        filters={
            "city": city,
            "locality": locality,
            "category": category,
            "q": query_text,
            "radius_km": radius_km or "",
            "min_qty": min_qty or "",
            "lat": user_lat or "",
            "lng": user_lng or "",
        },
    )


@public_bp.route("/donations/<int:donation_id>")
def donation_detail(donation_id: int):
    donation = db.session.get(Donation, donation_id)
    if not donation or donation.is_deleted:
        abort(404)

    # Privacy check: never expose private residential pickup address publicly
    can_view_private = False
    if current_user.is_authenticated:
        if current_user.role == "admin":
            can_view_private = True
        elif current_user.role == "donor" and current_user.donor_profile and current_user.donor_profile.id == donation.donor_id:
            can_view_private = True
        elif current_user.role == "receiver" and current_user.receiver_profile and donation.accepted_receiver_id == current_user.receiver_profile.id:
            can_view_private = True
        elif (
            current_user.role == "volunteer"
            and current_user.volunteer_profile
            and donation.pickup_detail
            and donation.pickup_detail.volunteer_id == current_user.volunteer_profile.id
        ):
            can_view_private = True

    return render_template(
        "public/donation_detail.html",
        donation=donation,
        can_view_private=can_view_private,
    )


@public_bp.route("/impact")
def impact():
    stats = compute_real_impact_stats(include_demo_fallback=True)
    is_demo_scope = stats["showing_demo"]
    by_category = (
        db.session.query(Donation.category, func.count(Donation.id))
        .filter(Donation.is_deleted.is_(False), Donation.is_demo.is_(is_demo_scope))
        .group_by(Donation.category)
        .all()
    )
    by_locality = (
        db.session.query(Donation.locality, func.count(Donation.id))
        .filter(Donation.is_deleted.is_(False), Donation.is_demo.is_(is_demo_scope))
        .group_by(Donation.locality)
        .order_by(func.count(Donation.id).desc())
        .limit(10)
        .all()
    )
    return render_template(
        "public/impact.html",
        stats=stats,
        by_category=by_category,
        by_locality=by_locality,
    )


@public_bp.route("/contact")
def contact():
    return render_template("public/contact.html")


@public_bp.route("/set-language/<lang_code>")
def set_language(lang_code: str):
    if lang_code not in current_app.config["SUPPORTED_LANGUAGES"]:
        lang_code = "en"
    session["lang"] = lang_code
    if current_user.is_authenticated:
        current_user.language_pref = lang_code
        db.session.commit()
    next_url = request.referrer or url_for("public.index")
    return redirect(next_url)


@public_bp.route("/media/public/<path:filename>")
def serve_public_media(filename: str):
    root = Path(current_app.config["PUBLIC_UPLOAD_FOLDER"]).resolve()
    target = (root / filename).resolve()
    if root not in target.parents or not target.is_file():
        abort(404)
    return send_from_directory(root, filename)


@public_bp.route("/media/qr/<filename>")
def serve_qr_media(filename: str):
    if not current_user.is_authenticated:
        abort(403)
    qr = QRVerification.query.filter_by(qr_image_path=filename).first_or_404()
    donation = qr.donation
    allowed = current_user.role == "admin"
    if current_user.role == "donor" and current_user.donor_profile and donation.donor_id == current_user.donor_profile.id:
        allowed = True
    if current_user.role == "receiver" and current_user.receiver_profile and donation.accepted_receiver_id == current_user.receiver_profile.id:
        allowed = True
    if (
        current_user.role == "volunteer"
        and current_user.volunteer_profile
        and donation.pickup_detail
        and donation.pickup_detail.volunteer_id == current_user.volunteer_profile.id
    ):
        allowed = True
    if not allowed:
        abort(403)
    qr_dir = Path(current_app.config["QR_FOLDER"]).resolve()
    return send_from_directory(qr_dir, os.path.basename(filename))


@public_bp.route("/verify", methods=["GET", "POST"])
def verify_lookup():
    code = (request.values.get("code") or "").strip()
    if code:
        return redirect(url_for("public.verify_certificate", code=code))
    return render_template("public/verify_certificate.html", certificate=None, code="")


@public_bp.route("/verify/certificate/<code>")
def verify_certificate(code: str):
    cert = Certificate.query.filter_by(verification_code=code.strip()).first()
    return render_template("public/verify_certificate.html", certificate=cert, code=code)


@public_bp.route("/verify/qr")
def verify_qr_landing():
    token = request.args.get("token", "").strip()
    qr = QRVerification.query.filter_by(token_hash=hash_token(token)).first() if token else None
    if not current_user.is_authenticated:
        flash("Please sign in as an authorized Volunteer, Receiver, or Admin to confirm QR handover.", "info")
        return redirect(url_for("auth.login", next=request.url))
    return render_template("public/verify_qr.html", qr=qr, token=token)


@public_bp.route("/health")
def health_check():
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify({"status": "healthy", "database": "connected", "city": "Mysuru"}), 200
    except Exception as exc:
        return jsonify({"status": "unhealthy", "error": str(exc)}), 503
