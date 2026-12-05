from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    flash,
    request,
    Response,
    current_app,
    send_from_directory,
    abort,
)
from flask_login import login_required, login_user, current_user
from sqlalchemy import func, or_
from app.extensions import db, limiter
from app.models.donation import Donation, DonationRequest, FoodAssessment, PickupDetail
from app.models.operations import AuditLog, Beneficiary, Complaint, Locality, Notification, NotificationPreference, OrganizationRequirement, Review, SystemSetting
from app.models.user import AdminProfile, Donor, Organization, Receiver, User, Volunteer, utcnow
from app.services.audit_service import log_audit
from app.services.demo_seed_service import clear_demo_data, reset_demo_data, seed_demo_data
from app.services.matching_service import resolve_locality_coords
from app.services.notification_service import notify_user
from app.services.report_service import build_csv_report, build_pdf_report
from app.services.status_service import DONATION_STATUSES, InvalidStatusTransition, transition_donation_status
from app.utils.decorators import role_required
from app.utils.helpers import normalize_indian_phone

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _admin_sidebar_counts() -> dict:
    return {
        "pending_donations": Donation.query.filter(
            Donation.is_deleted.is_(False),
            Donation.status.in_(["Submitted", "Pending", "Under Review"]),
        ).count(),
        "pending_receivers": Receiver.query.filter_by(verification_status="pending").count(),
        "pending_orgs": Organization.query.filter_by(is_deleted=False, verification_status="pending").count(),
        "pending_requests": DonationRequest.query.filter_by(status="pending").count(),
        "open_complaints": Complaint.query.filter(Complaint.status.in_(["open", "in_progress"])).count(),
        "pending_food_reviews": FoodAssessment.query.filter_by(admin_reviewed=False).count(),
    }


@admin_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("12 per minute")
def login():
    if current_user.is_authenticated:
        if current_user.role == "admin":
            return redirect(url_for("admin.dashboard"))
        abort(403)

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        user = User.query.filter_by(email=email, is_deleted=False).first()

        if not user or user.role != "admin" or not user.check_password(password):
            log_audit("admin_login_failed", "admin", details={"email": email})
            db.session.commit()
            flash("Invalid administrator credentials or unauthorized account.", "danger")
            return render_template("admin/login.html")

        if user.is_suspended or not user.is_active_account:
            flash("Administrator account is suspended or inactive.", "danger")
            return render_template("admin/login.html")

        user.last_login_at = utcnow()
        login_user(user, remember=bool(request.form.get("remember_me")))
        log_audit("admin_login_success", "admin", target_id=user.id, actor_id=user.id)
        db.session.commit()
        flash("Signed in to HopeConnect Admin Control Center.", "success")
        return redirect(url_for("admin.dashboard"))

    demo_admin_exists = User.query.filter_by(email="admin@hopeconnect.in", role="admin", is_demo=True).first() is not None
    return render_template("admin/login.html", demo_admin_exists=demo_admin_exists)


@admin_bp.route("/dashboard")
@login_required
@role_required("admin")
def dashboard():
    total_donors = Donor.query.join(User).filter(User.is_deleted.is_(False)).count()
    total_orphanages = Organization.query.filter(
        Organization.is_deleted.is_(False),
        Organization.organization_type.in_(["Orphanage", "Special Children Home"]),
    ).count()
    total_ngos = Organization.query.filter(
        Organization.is_deleted.is_(False),
        Organization.organization_type.in_(["NGO", "Charitable Trust"]),
    ).count()
    total_food_donations = Donation.query.filter(
        Donation.is_deleted.is_(False), Donation.category == "Food"
    ).count()
    total_clothes_donations = Donation.query.filter(
        Donation.is_deleted.is_(False), Donation.category == "Clothes"
    ).count()
    pending_requests = DonationRequest.query.filter_by(status="pending").count()
    completed_donations = Donation.query.filter_by(is_deleted=False, status="Completed").count()
    total_beneficiaries_helped = (
        db.session.query(func.coalesce(func.sum(Beneficiary.beneficiary_count), 0)).scalar() or 0
    )
    total_active_users = User.query.filter_by(
        is_deleted=False, is_suspended=False, is_active_account=True
    ).count()

    demo_donations_count = Donation.query.filter_by(is_demo=True, is_deleted=False).count()
    demo_orgs_count = Organization.query.filter_by(is_demo=True, is_deleted=False).count()

    recent_donations = Donation.query.filter_by(is_deleted=False).order_by(Donation.created_at.desc()).limit(8).all()
    pending_donations_list = (
        Donation.query.filter(
            Donation.is_deleted.is_(False),
            Donation.status.in_(["Submitted", "Pending", "Under Review"]),
        )
        .order_by(Donation.created_at.desc())
        .limit(6)
        .all()
    )
    recent_logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(10).all()

    return render_template(
        "admin/dashboard.html",
        counts=_admin_sidebar_counts(),
        metrics={
            "total_donors": total_donors,
            "total_orphanages": total_orphanages,
            "total_ngos": total_ngos,
            "total_food_donations": total_food_donations,
            "total_clothes_donations": total_clothes_donations,
            "pending_requests": pending_requests,
            "completed_donations": completed_donations,
            "total_beneficiaries": int(total_beneficiaries_helped),
            "total_active_users": total_active_users,
        },
        demo_summary={"donations": demo_donations_count, "organizations": demo_orgs_count},
        recent_donations=recent_donations,
        pending_donations_list=pending_donations_list,
        recent_logs=recent_logs,
    )


# ---------------- DONOR MANAGEMENT (FULL CRUD + SEARCH + PAGINATION) ----------------
@admin_bp.route("/donors")
@login_required
@role_required("admin")
def donors():
    q_text = (request.args.get("q") or "").strip()
    page = request.args.get("page", 1, type=int)

    q = Donor.query.join(User).filter(User.is_deleted.is_(False))
    if q_text:
        like = f"%{q_text}%"
        q = q.filter(
            or_(
                User.full_name.ilike(like),
                User.email.ilike(like),
                Donor.business_name.ilike(like),
                Donor.locality.ilike(like),
                Donor.city.ilike(like),
            )
        )
    pagination = q.order_by(Donor.created_at.desc()).paginate(page=page, per_page=10, error_out=False)
    localities = Locality.query.filter_by(is_active=True).order_by(Locality.name.asc()).all()
    return render_template(
        "admin/donors.html",
        donors=pagination.items,
        pagination=pagination,
        q_text=q_text,
        localities=localities,
        counts=_admin_sidebar_counts(),
    )


@admin_bp.route("/donors/create", methods=["POST"])
@login_required
@role_required("admin")
def create_donor():
    email = (request.form.get("email") or "").strip().lower()
    full_name = (request.form.get("full_name") or "").strip()
    phone = normalize_indian_phone(request.form.get("phone"))
    password = request.form.get("password") or "Donor@123"
    if not email or not full_name:
        flash("Full name and email are required.", "warning")
        return redirect(url_for("admin.donors"))
    if User.query.filter_by(email=email).first():
        flash("A user with this email already exists.", "warning")
        return redirect(url_for("admin.donors"))

    user = User(email=email, role="donor", full_name=full_name, phone=phone or "+919000000000", is_email_verified=True)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()

    city = (request.form.get("city") or "Mysuru").strip()
    locality = (request.form.get("locality") or "Vijayanagar").strip()
    lat, lng = resolve_locality_coords(locality, city)
    donor = Donor(
        user_id=user.id,
        donor_type=request.form.get("donor_type") or "Individual",
        business_name=(request.form.get("business_name") or "").strip() or None,
        address=(request.form.get("address") or "Mysuru").strip(),
        city=city,
        locality=locality,
        pincode=(request.form.get("pincode") or "570001").strip(),
        latitude=lat,
        longitude=lng,
        id_verification_status=request.form.get("id_verification_status") or "pending",
        gov_id_type=(request.form.get("gov_id_type") or "").strip() or None,
        gov_id_masked=(request.form.get("gov_id_masked") or "").strip() or None,
        is_verified=(request.form.get("id_verification_status") == "verified"),
    )
    db.session.add(donor)
    db.session.add(NotificationPreference(user_id=user.id))
    log_audit("admin_donor_created", "donor", target_id=user.id, actor_id=current_user.id, details={"email": email})
    db.session.commit()
    flash(f"Donor {full_name} added successfully.", "success")
    return redirect(url_for("admin.donors"))


@admin_bp.route("/donors/<int:donor_id>")
@login_required
@role_required("admin")
def donor_detail(donor_id: int):
    donor = Donor.query.get_or_404(donor_id)
    donations = Donation.query.filter_by(donor_id=donor.id, is_deleted=False).order_by(Donation.created_at.desc()).all()
    return render_template("admin/donor_detail.html", donor=donor, donations=donations, counts=_admin_sidebar_counts())


@admin_bp.route("/donors/<int:donor_id>/edit", methods=["POST"])
@login_required
@role_required("admin")
def edit_donor(donor_id: int):
    donor = Donor.query.get_or_404(donor_id)
    donor.user.full_name = (request.form.get("full_name") or donor.user.full_name).strip()
    donor.user.phone = normalize_indian_phone(request.form.get("phone") or donor.user.phone)
    donor.donor_type = request.form.get("donor_type") or donor.donor_type
    donor.business_name = (request.form.get("business_name") or "").strip() or None
    donor.address = (request.form.get("address") or donor.address).strip()
    donor.city = (request.form.get("city") or donor.city).strip()
    donor.locality = (request.form.get("locality") or donor.locality).strip()
    donor.pincode = (request.form.get("pincode") or donor.pincode).strip()
    donor.id_verification_status = request.form.get("id_verification_status") or donor.id_verification_status
    donor.is_verified = donor.id_verification_status == "verified"
    donor.gov_id_type = (request.form.get("gov_id_type") or "").strip() or donor.gov_id_type
    donor.gov_id_masked = (request.form.get("gov_id_masked") or "").strip() or donor.gov_id_masked

    log_audit("admin_donor_updated", "donor", target_id=donor.id, actor_id=current_user.id)
    db.session.commit()
    flash("Donor details updated.", "success")
    return redirect(request.referrer or url_for("admin.donors"))


@admin_bp.route("/donors/<int:donor_id>/verify-id", methods=["POST"])
@login_required
@role_required("admin")
def verify_donor_id(donor_id: int):
    donor = Donor.query.get_or_404(donor_id)
    status = request.form.get("status", "verified")
    if status not in ("verified", "rejected", "pending", "unverified"):
        abort(400)
    donor.id_verification_status = status
    donor.is_verified = status == "verified"
    log_audit("admin_donor_id_verified", "donor", target_id=donor.id, actor_id=current_user.id, details={"status": status})
    db.session.commit()
    flash(f"Donor identity status set to {status}.", "success")
    return redirect(request.referrer or url_for("admin.donors"))


@admin_bp.route("/donors/<int:donor_id>/delete", methods=["POST"])
@login_required
@role_required("admin")
def delete_donor(donor_id: int):
    donor = Donor.query.get_or_404(donor_id)
    donor.user.is_deleted = True
    donor.user.is_active_account = False
    donor.user.deleted_at = utcnow()
    log_audit("admin_donor_deleted", "donor", target_id=donor.id, actor_id=current_user.id)
    db.session.commit()
    flash("Donor account removed (soft-deleted).", "info")
    return redirect(url_for("admin.donors"))


# ---------------- ORPHANAGE & NGO MANAGEMENT (FULL CRUD + SEARCH + PAGINATION) ----------------
@admin_bp.route("/organizations")
@login_required
@role_required("admin")
def organizations():
    q_text = (request.args.get("q") or "").strip()
    org_type = (request.args.get("type") or "All").strip()
    page = request.args.get("page", 1, type=int)

    q = Organization.query.filter_by(is_deleted=False)
    if org_type and org_type != "All":
        q = q.filter_by(organization_type=org_type)
    if q_text:
        like = f"%{q_text}%"
        q = q.filter(
            or_(
                Organization.organization_name.ilike(like),
                Organization.contact_person.ilike(like),
                Organization.locality.ilike(like),
                Organization.city.ilike(like),
            )
        )
    pagination = q.order_by(Organization.created_at.desc()).paginate(page=page, per_page=10, error_out=False)
    return render_template(
        "admin/organizations.html",
        organizations=pagination.items,
        pagination=pagination,
        q_text=q_text,
        org_type=org_type,
        counts=_admin_sidebar_counts(),
    )


@admin_bp.route("/organizations/create", methods=["POST"])
@login_required
@role_required("admin")
def create_organization():
    name = (request.form.get("organization_name") or "").strip()
    if not name:
        flash("Organization name is required.", "warning")
        return redirect(url_for("admin.organizations"))

    org = Organization(
        organization_name=name,
        organization_type=request.form.get("organization_type") or "Orphanage",
        contact_person=(request.form.get("contact_person") or "").strip(),
        email=(request.form.get("email") or "").strip().lower(),
        phone=normalize_indian_phone(request.form.get("phone")),
        address=(request.form.get("address") or "").strip(),
        city=(request.form.get("city") or "Mysuru").strip(),
        locality=(request.form.get("locality") or "Mysuru").strip(),
        pincode=(request.form.get("pincode") or "").strip(),
        beneficiaries_count=request.form.get("beneficiaries_count", type=int) or 0,
        required_donations=(request.form.get("required_donations") or "Food, Clothes").strip(),
        verification_status=request.form.get("verification_status") or "pending",
        is_demo=bool(request.form.get("is_demo")),
    )
    db.session.add(org)
    log_audit("admin_org_created", "organization", actor_id=current_user.id, details={"name": name})
    db.session.commit()
    flash(f"Organization '{name}' added.", "success")
    return redirect(url_for("admin.organizations"))


@admin_bp.route("/organizations/<int:org_id>")
@login_required
@role_required("admin")
def organization_detail(org_id: int):
    org = Organization.query.filter_by(id=org_id, is_deleted=False).first_or_404()
    received = Donation.query.filter_by(assigned_organization_id=org.id, is_deleted=False).order_by(Donation.created_at.desc()).all()
    beneficiaries = Beneficiary.query.filter_by(organization_id=org.id).order_by(Beneficiary.assistance_date.desc()).all()
    return render_template(
        "admin/organization_detail.html",
        org=org,
        received=received,
        beneficiaries=beneficiaries,
        counts=_admin_sidebar_counts(),
    )


@admin_bp.route("/organizations/<int:org_id>/edit", methods=["POST"])
@login_required
@role_required("admin")
def edit_organization(org_id: int):
    org = Organization.query.filter_by(id=org_id, is_deleted=False).first_or_404()
    org.organization_name = (request.form.get("organization_name") or org.organization_name).strip()
    org.organization_type = request.form.get("organization_type") or org.organization_type
    org.contact_person = (request.form.get("contact_person") or org.contact_person).strip()
    org.email = (request.form.get("email") or org.email).strip().lower()
    org.phone = normalize_indian_phone(request.form.get("phone") or org.phone)
    org.address = (request.form.get("address") or org.address).strip()
    org.city = (request.form.get("city") or org.city).strip()
    org.locality = (request.form.get("locality") or org.locality).strip()
    org.beneficiaries_count = request.form.get("beneficiaries_count", type=int) or org.beneficiaries_count
    org.required_donations = (request.form.get("required_donations") or org.required_donations).strip()
    if request.form.get("verification_status") in ("pending", "verified", "rejected"):
        org.verification_status = request.form.get("verification_status")

    log_audit("admin_org_updated", "organization", target_id=org.id, actor_id=current_user.id)
    db.session.commit()
    flash("Organization updated.", "success")
    return redirect(request.referrer or url_for("admin.organizations"))


@admin_bp.route("/organizations/<int:org_id>/verify", methods=["POST"])
@login_required
@role_required("admin")
def verify_organization(org_id: int):
    org = Organization.query.filter_by(id=org_id, is_deleted=False).first_or_404()
    decision = request.form.get("decision", "verified")
    if decision not in ("verified", "rejected", "pending"):
        abort(400)
    org.verification_status = decision
    if org.receiver:
        org.receiver.verification_status = decision
        org.receiver.verified_by = current_user.id
        org.receiver.verified_at = utcnow()
    log_audit(f"admin_org_{decision}", "organization", target_id=org.id, actor_id=current_user.id)
    db.session.commit()
    flash(f"{org.organization_name} status updated to {decision}.", "success")
    return redirect(request.referrer or url_for("admin.organizations"))


@admin_bp.route("/organizations/<int:org_id>/delete", methods=["POST"])
@login_required
@role_required("admin")
def delete_organization(org_id: int):
    org = Organization.query.filter_by(id=org_id, is_deleted=False).first_or_404()
    org.is_deleted = True
    log_audit("admin_org_deleted", "organization", target_id=org.id, actor_id=current_user.id)
    db.session.commit()
    flash("Organization deleted.", "info")
    return redirect(url_for("admin.organizations"))


# ---------------- RECEIVER MANAGEMENT ----------------
@admin_bp.route("/receivers")
@login_required
@role_required("admin")
def receivers():
    q_text = (request.args.get("q") or "").strip()
    page = request.args.get("page", 1, type=int)

    q = Receiver.query.join(User, Receiver.user_id == User.id).filter(User.is_deleted.is_(False))
    if q_text:
        like = f"%{q_text}%"
        q = q.filter(
            or_(
                Receiver.organization_name.ilike(like),
                Receiver.admin_officer_name.ilike(like),
                Receiver.locality.ilike(like),
                User.email.ilike(like),
            )
        )
    pagination = q.order_by(Receiver.created_at.desc()).paginate(page=page, per_page=10, error_out=False)
    return render_template(
        "admin/receivers.html",
        receivers=pagination.items,
        pagination=pagination,
        q_text=q_text,
        counts=_admin_sidebar_counts(),
    )


@admin_bp.route("/receivers/<int:receiver_id>/edit", methods=["POST"])
@login_required
@role_required("admin")
def edit_receiver(receiver_id: int):
    receiver = Receiver.query.get_or_404(receiver_id)
    receiver.organization_name = (request.form.get("organization_name") or receiver.organization_name).strip()
    receiver.admin_officer_name = (request.form.get("admin_officer_name") or receiver.admin_officer_name).strip()
    receiver.contact_number = normalize_indian_phone(request.form.get("contact_number") or receiver.contact_number)
    receiver.locality = (request.form.get("locality") or receiver.locality).strip()
    receiver.city = (request.form.get("city") or receiver.city).strip()
    receiver.people_served = request.form.get("people_served", type=int) or receiver.people_served
    receiver.preferred_categories = (request.form.get("preferred_categories") or receiver.preferred_categories).strip()
    log_audit("admin_receiver_edited", "receiver", target_id=receiver.id, actor_id=current_user.id)
    db.session.commit()
    flash("Receiver profile updated.", "success")
    return redirect(url_for("admin.receivers"))


@admin_bp.route("/receivers/<int:receiver_id>/verify", methods=["POST"])
@login_required
@role_required("admin")
def verify_receiver(receiver_id: int):
    receiver = Receiver.query.get_or_404(receiver_id)
    decision = request.form.get("decision", "verified")
    reason = request.form.get("reason", "").strip()
    if decision not in ("verified", "rejected", "pending"):
        abort(400)

    receiver.verification_status = decision
    receiver.verified_by = current_user.id
    receiver.verified_at = utcnow()
    receiver.rejection_reason = reason if decision == "rejected" else None

    if receiver.organization:
        receiver.organization.verification_status = decision

    notify_user(
        receiver.user_id,
        f"Organization Verification {decision.title()}",
        f"Your organization '{receiver.organization_name}' status is now: {decision.upper()}." + (f" Note: {reason}" if reason else ""),
        category="verification",
        link_url=url_for("receiver.dashboard"),
    )
    log_audit(f"receiver_{decision}", "receiver", target_id=receiver.id, actor_id=current_user.id, details={"reason": reason})
    db.session.commit()
    flash(f"{receiver.organization_name} marked as {decision}.", "success")
    return redirect(url_for("admin.receivers"))


@admin_bp.route("/receivers/<int:receiver_id>/document")
@login_required
@role_required("admin")
def view_receiver_document(receiver_id: int):
    receiver = Receiver.query.get_or_404(receiver_id)
    if not receiver.registration_doc_path:
        abort(404)
    private_root = current_app.config["PRIVATE_UPLOAD_FOLDER"].resolve()
    target = (private_root / receiver.registration_doc_path).resolve()
    if private_root not in target.parents or not target.is_file():
        abort(404)
    log_audit("admin_viewed_receiver_doc", "receiver", target_id=receiver.id, actor_id=current_user.id, commit=True)
    return send_from_directory(private_root, receiver.registration_doc_path)


@admin_bp.route("/volunteers")
@login_required
@role_required("admin")
def volunteers():
    vols = Volunteer.query.join(User).filter(User.is_deleted.is_(False)).order_by(Volunteer.created_at.desc()).all()
    return render_template("admin/volunteers.html", volunteers=vols, counts=_admin_sidebar_counts())


@admin_bp.route("/users/<int:user_id>/toggle-suspend", methods=["POST"])
@login_required
@role_required("admin")
def toggle_suspend_user(user_id: int):
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash("You cannot suspend your own administrator account.", "danger")
        return redirect(request.referrer or url_for("admin.dashboard"))
    user.is_suspended = not user.is_suspended
    action = "user_suspended" if user.is_suspended else "user_reactivated"
    log_audit(action, "user", target_id=user.id, actor_id=current_user.id)
    db.session.commit()
    flash(f"User {user.email} {'suspended' if user.is_suspended else 'reactivated'}.", "info")
    return redirect(request.referrer or url_for("admin.dashboard"))


# ---------------- CENTRALIZED DONATION MANAGEMENT + CATEGORY VIEWS ----------------
def _render_donations_view(category_filter: str | None = None, page_title: str = "Donation Management"):
    status_filter = request.args.get("status", "All")
    q_text = (request.args.get("q") or "").strip()
    page = request.args.get("page", 1, type=int)

    q = Donation.query.filter_by(is_deleted=False)
    if category_filter:
        q = q.filter_by(category=category_filter)
    if status_filter and status_filter != "All":
        q = q.filter_by(status=status_filter)
    if q_text:
        like = f"%{q_text}%"
        q = q.filter(or_(Donation.title.ilike(like), Donation.reference_code.ilike(like), Donation.locality.ilike(like)))

    pagination = q.order_by(Donation.created_at.desc()).paginate(page=page, per_page=12, error_out=False)
    orgs = Organization.query.filter_by(is_deleted=False).order_by(Organization.organization_name.asc()).all()
    return render_template(
        "admin/donations.html",
        donations=pagination.items,
        pagination=pagination,
        status_filter=status_filter,
        category_filter=category_filter or "All",
        page_title=page_title,
        q_text=q_text,
        organizations=orgs,
        all_statuses=DONATION_STATUSES,
        counts=_admin_sidebar_counts(),
    )


@admin_bp.route("/donations")
@login_required
@role_required("admin")
def donations():
    return _render_donations_view(None, "Donation Management")


@admin_bp.route("/donations/food")
@login_required
@role_required("admin")
def food_donations():
    return _render_donations_view("Food", "Food Donations")


@admin_bp.route("/donations/clothes")
@login_required
@role_required("admin")
def clothes_donations():
    return _render_donations_view("Clothes", "Clothes Donations")


@admin_bp.route("/donations/celebration")
@login_required
@role_required("admin")
def celebration_donations():
    return _render_donations_view("Celebration", "Celebration Donations")


@admin_bp.route("/donations/<int:donation_id>/moderate", methods=["POST"])
@login_required
@role_required("admin")
def moderate_donation(donation_id: int):
    donation = Donation.query.filter_by(id=donation_id, is_deleted=False).first_or_404()
    action = request.form.get("action")
    remarks = request.form.get("remarks", "").strip()

    try:
        if action == "approve":
            if donation.status in ("Submitted", "Pending", "Under Review"):
                transition_donation_status(donation, "Approved", actor_id=current_user.id, remarks=remarks or "Approved by admin.")
            if donation.status == "Approved":
                transition_donation_status(donation, "Available", actor_id=current_user.id, remarks="Published as Available.")
            donation.admin_remarks = remarks or "Approved"
            if donation.donor and donation.donor.user:
                notify_user(
                    donation.donor.user_id,
                    "Donation Approved & Live",
                    f"Your donation '{donation.title}' ({donation.reference_code}) is now Available.",
                    category="donation",
                    link_url=url_for("donor.track_donation", donation_id=donation.id),
                )
        elif action == "reject":
            transition_donation_status(donation, "Rejected", actor_id=current_user.id, remarks=remarks or "Rejected by admin.")
            donation.admin_remarks = remarks or "Rejected"
            if donation.donor and donation.donor.user:
                notify_user(
                    donation.donor.user_id,
                    "Donation Rejected",
                    f"Your donation '{donation.title}' was not approved. Remarks: {remarks or 'Policy review.'}",
                    category="donation",
                    link_url=url_for("donor.track_donation", donation_id=donation.id),
                )
        else:
            abort(400)
    except InvalidStatusTransition as exc:
        flash(str(exc), "danger")
        return redirect(request.referrer or url_for("admin.donations"))

    log_audit(f"donation_{action}", "donation", target_id=donation.id, actor_id=current_user.id, details={"remarks": remarks})
    db.session.commit()
    flash(f"Donation {donation.reference_code} {action}d.", "success")
    return redirect(request.referrer or url_for("admin.donations"))


@admin_bp.route("/donations/<int:donation_id>/assign", methods=["POST"])
@login_required
@role_required("admin")
def assign_donation(donation_id: int):
    donation = Donation.query.filter_by(id=donation_id, is_deleted=False).first_or_404()
    org_id = request.form.get("organization_id", type=int)
    org = Organization.query.filter_by(id=org_id, is_deleted=False).first_or_404()

    donation.assigned_organization_id = org.id
    if org.receiver_id:
        donation.accepted_receiver_id = org.receiver_id

    if donation.status in ("Submitted", "Pending", "Under Review", "Approved", "Available", "Requested"):
        transition_donation_status(
            donation,
            "Assigned",
            actor_id=current_user.id,
            remarks=f"Assigned by admin to {org.organization_name}.",
        )
    if org.receiver and org.receiver.user_id:
        notify_user(
            org.receiver.user_id,
            "Donation Assigned to Your Organization",
            f"Admin assigned donation {donation.reference_code} ({donation.title}) to {org.organization_name}.",
            category="donation",
        )
    log_audit("donation_assigned_org", "donation", target_id=donation.id, actor_id=current_user.id, details={"organization_id": org.id})
    db.session.commit()
    flash(f"Assigned {donation.reference_code} to {org.organization_name}.", "success")
    return redirect(request.referrer or url_for("admin.donations"))


@admin_bp.route("/donations/<int:donation_id>/status", methods=["POST"])
@login_required
@role_required("admin")
def update_donation_status(donation_id: int):
    donation = Donation.query.filter_by(id=donation_id, is_deleted=False).first_or_404()
    new_status = request.form.get("status", "").strip()
    remarks = request.form.get("remarks", "").strip()
    try:
        transition_donation_status(donation, new_status, actor_id=current_user.id, remarks=remarks or f"Updated by admin to {new_status}.", force=True)
        log_audit("admin_status_override", "donation", target_id=donation.id, actor_id=current_user.id, details={"new_status": new_status})
        db.session.commit()
        flash(f"{donation.reference_code} status updated to {new_status}.", "success")
    except InvalidStatusTransition as exc:
        flash(str(exc), "danger")
    return redirect(request.referrer or url_for("admin.donations"))


# ---------------- DONATION REQUESTS ----------------
@admin_bp.route("/requests")
@login_required
@role_required("admin")
def donation_requests():
    reqs = DonationRequest.query.order_by(DonationRequest.created_at.desc()).all()
    org_reqs = OrganizationRequirement.query.order_by(OrganizationRequirement.created_at.desc()).all()
    return render_template("admin/requests.html", requests_list=reqs, org_reqs=org_reqs, counts=_admin_sidebar_counts())


@admin_bp.route("/requirements/<int:req_id>/decide", methods=["POST"])
@login_required
@role_required("admin")
def decide_requirement(req_id: int):
    req_obj = OrganizationRequirement.query.get_or_404(req_id)
    decision = request.form.get("decision", "approved")
    if decision not in ("approved", "rejected"):
        abort(400)
    req_obj.status = decision
    req_obj.approved_by = current_user.id
    if req_obj.receiver and req_obj.receiver.user_id:
        notify_user(
            req_obj.receiver.user_id,
            f"Requirement {decision.title()}",
            f"Your request for {req_obj.quantity_needed:g} {req_obj.unit} {req_obj.item_name} was {decision} by Admin.",
            category="donation",
        )
    if decision == "approved":
        # Notify matching donors (same demo/prod boundary)
        donors = Donor.query.filter_by(is_demo=req_obj.is_demo).limit(10).all()
        for d in donors:
            notify_user(
                d.user_id,
                "Approved Community Requirement",
                f"{req_obj.organization.organization_name if req_obj.organization else 'Care Home'} needs {req_obj.quantity_needed:g} {req_obj.unit} {req_obj.item_name}.",
                category="donation",
                link_url=url_for("donor.dashboard"),
            )
    log_audit(f"requirement_{decision}", "organization_requirement", target_id=req_obj.id, actor_id=current_user.id)
    db.session.commit()
    flash(f"Organization requirement {decision}.", "success")
    return redirect(url_for("admin.donation_requests"))


@admin_bp.route("/requests/<int:req_id>/decide", methods=["POST"])
@login_required
@role_required("admin")
def decide_request(req_id: int):
    req_row = DonationRequest.query.get_or_404(req_id)
    decision = request.form.get("decision", "accepted")
    if decision not in ("accepted", "rejected"):
        abort(400)
    req_row.status = decision
    req_row.reviewed_by = current_user.id
    req_row.reviewed_at = utcnow()
    if decision == "accepted" and req_row.donation:
        if req_row.receiver_id:
            req_row.donation.accepted_receiver_id = req_row.receiver_id
        if req_row.organization_id:
            req_row.donation.assigned_organization_id = req_row.organization_id
        if req_row.donation.status in ("Submitted", "Pending", "Approved", "Available", "Requested"):
            transition_donation_status(req_row.donation, "Assigned", actor_id=current_user.id, remarks="Request approved by administrator.")
    log_audit(f"request_{decision}", "donation_request", target_id=req_row.id, actor_id=current_user.id)
    db.session.commit()
    flash(f"Donation request {decision}.", "success")
    return redirect(url_for("admin.donation_requests"))


# ---------------- BENEFICIARIES MANAGEMENT (FULL CRUD) ----------------
@admin_bp.route("/beneficiaries", methods=["GET", "POST"])
@login_required
@role_required("admin")
def beneficiaries():
    if request.method == "POST":
        action = request.form.get("action", "create")
        if action == "create":
            full_name = (request.form.get("full_name") or "").strip()
            if not full_name:
                flash("Beneficiary or group name is required.", "warning")
                return redirect(url_for("admin.beneficiaries"))
            ben = Beneficiary(
                organization_id=request.form.get("organization_id", type=int),
                donation_id=request.form.get("donation_id", type=int),
                full_name=full_name,
                age_group=request.form.get("age_group") or "Child",
                category=request.form.get("category") or "Orphanage Resident",
                support_received=(request.form.get("support_received") or "Nutritious Meals").strip(),
                beneficiary_count=request.form.get("beneficiary_count", type=int) or 1,
                locality=(request.form.get("locality") or "Mysuru").strip(),
                city=(request.form.get("city") or "Mysuru").strip(),
                notes=(request.form.get("notes") or "").strip() or None,
            )
            db.session.add(ben)
            log_audit("beneficiary_created", "beneficiary", actor_id=current_user.id, details={"name": full_name, "count": ben.beneficiary_count})
            db.session.commit()
            flash("Beneficiary record added.", "success")
        elif action == "edit":
            ben = Beneficiary.query.get_or_404(request.form.get("beneficiary_id", type=int))
            ben.full_name = (request.form.get("full_name") or ben.full_name).strip()
            ben.age_group = request.form.get("age_group") or ben.age_group
            ben.category = request.form.get("category") or ben.category
            ben.support_received = (request.form.get("support_received") or ben.support_received).strip()
            ben.beneficiary_count = request.form.get("beneficiary_count", type=int) or ben.beneficiary_count
            ben.locality = (request.form.get("locality") or ben.locality).strip()
            ben.city = (request.form.get("city") or ben.city).strip()
            log_audit("beneficiary_updated", "beneficiary", target_id=ben.id, actor_id=current_user.id)
            db.session.commit()
            flash("Beneficiary record updated.", "success")
        elif action == "delete":
            ben = Beneficiary.query.get_or_404(request.form.get("beneficiary_id", type=int))
            db.session.delete(ben)
            log_audit("beneficiary_deleted", "beneficiary", target_id=ben.id, actor_id=current_user.id)
            db.session.commit()
            flash("Beneficiary record deleted.", "info")
        return redirect(url_for("admin.beneficiaries"))

    q_text = (request.args.get("q") or "").strip()
    page = request.args.get("page", 1, type=int)
    q = Beneficiary.query
    if q_text:
        like = f"%{q_text}%"
        q = q.filter(or_(Beneficiary.full_name.ilike(like), Beneficiary.locality.ilike(like), Beneficiary.category.ilike(like)))

    pagination = q.order_by(Beneficiary.assistance_date.desc()).paginate(page=page, per_page=12, error_out=False)
    total_helped = db.session.query(func.coalesce(func.sum(Beneficiary.beneficiary_count), 0)).scalar() or 0
    orgs = Organization.query.filter_by(is_deleted=False).order_by(Organization.organization_name.asc()).all()
    completed_donations = Donation.query.filter_by(is_deleted=False, status="Completed").order_by(Donation.created_at.desc()).limit(50).all()
    return render_template(
        "admin/beneficiaries.html",
        beneficiaries=pagination.items,
        pagination=pagination,
        total_helped=int(total_helped),
        organizations=orgs,
        completed_donations=completed_donations,
        q_text=q_text,
        counts=_admin_sidebar_counts(),
    )


# ---------------- REPORTS & ANALYTICS (CSV & PDF) ----------------
@admin_bp.route("/analytics")
@login_required
@role_required("admin")
def analytics():
    return render_template("admin/analytics.html", counts=_admin_sidebar_counts())


@admin_bp.route("/reports")
@login_required
@role_required("admin")
def reports():
    return render_template("admin/reports.html", counts=_admin_sidebar_counts())


@admin_bp.route("/reports/download/<report_type>/<fmt>")
@login_required
@role_required("admin")
def download_report(report_type: str, fmt: str):
    valid_types = {"donors", "organizations", "monthly_donations", "food_distribution", "beneficiaries", "pending_donations"}
    if report_type not in valid_types or fmt not in ("csv", "pdf"):
        abort(404)

    log_audit("admin_downloaded_report", "report", actor_id=current_user.id, details={"type": report_type, "format": fmt}, commit=True)
    if fmt == "csv":
        data = build_csv_report(report_type)
        return Response(
            data,
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename=hopeconnect_{report_type}.csv"},
        )
    data = build_pdf_report(report_type)
    return Response(
        data,
        mimetype="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=hopeconnect_{report_type}.pdf"},
    )


@admin_bp.route("/reports/export-csv")
@login_required
@role_required("admin")
def export_donations_csv():
    return download_report("food_distribution", "csv")


# ---------------- PROFILE, SETTINGS, DEMO CONTROLS & SUPPORT ----------------
@admin_bp.route("/profile", methods=["GET", "POST"])
@login_required
@role_required("admin")
def profile():
    admin_prof = current_user.admin_profile
    if not admin_prof:
        admin_prof = AdminProfile(user_id=current_user.id)
        db.session.add(admin_prof)
        db.session.commit()

    if request.method == "POST":
        action = request.form.get("action", "profile")
        if action == "profile":
            current_user.full_name = (request.form.get("full_name") or current_user.full_name).strip()
            current_user.phone = normalize_indian_phone(request.form.get("phone") or current_user.phone)
            admin_prof.designation = (request.form.get("designation") or admin_prof.designation).strip()
            admin_prof.department = (request.form.get("department") or admin_prof.department).strip()
            log_audit("admin_profile_updated", "admin", target_id=current_user.id, actor_id=current_user.id)
            db.session.commit()
            flash("Administrator profile updated.", "success")
        elif action == "password":
            curr_pw = request.form.get("current_password") or ""
            new_pw = request.form.get("new_password") or ""
            if not current_user.check_password(curr_pw):
                flash("Current password is incorrect.", "danger")
            elif len(new_pw) < 8:
                flash("New password must be at least 8 characters.", "warning")
            else:
                current_user.set_password(new_pw)
                log_audit("admin_password_changed", "admin", target_id=current_user.id, actor_id=current_user.id)
                db.session.commit()
                flash("Administrator password updated.", "success")
        return redirect(url_for("admin.profile"))

    return render_template("admin/profile.html", admin_profile=admin_prof, counts=_admin_sidebar_counts())


@admin_bp.route("/demo-data/<action>", methods=["POST"])
@login_required
@role_required("admin")
def manage_demo_data(action: str):
    if action == "seed":
        res = seed_demo_data()
        flash(f"Demo dataset status: {res['status']} (50 donors, 25 organizations, 100 donations, 30 requests, 100 beneficiaries).", "success")
    elif action == "reset":
        res = reset_demo_data()
        log_audit("demo_data_reset", "system", actor_id=current_user.id, details=res)
        db.session.commit()
        flash("Demonstration dataset cleanly reset to initial state. Production records untouched.", "success")
    elif action == "clear":
        counts = clear_demo_data(keep_demo_admin=True)
        log_audit("demo_data_purged", "system", actor_id=current_user.id, details=counts)
        db.session.commit()
        flash("All demonstration donors, organizations, donations, requests, and beneficiaries have been purged.", "info")
    else:
        abort(400)
    return redirect(request.referrer or url_for("admin.settings"))


@admin_bp.route("/food-verification", methods=["GET", "POST"])
@login_required
@role_required("admin")
def food_verification():
    if request.method == "POST":
        assessment_id = request.form.get("assessment_id", type=int)
        decision = request.form.get("decision", "approved")
        assessment = FoodAssessment.query.get_or_404(assessment_id)
        assessment.admin_reviewed = True
        assessment.admin_decision = decision
        assessment.reviewed_by = current_user.id
        assessment.reviewed_at = utcnow()
        log_audit("food_assessment_reviewed", "food_assessment", target_id=assessment.id, actor_id=current_user.id, details={"decision": decision})
        db.session.commit()
        flash("Food safety screening review saved.", "success")
        return redirect(url_for("admin.food_verification"))

    assessments = FoodAssessment.query.order_by(FoodAssessment.created_at.desc()).all()
    return render_template("admin/food_verification.html", assessments=assessments, counts=_admin_sidebar_counts())


@admin_bp.route("/pickups", methods=["GET", "POST"])
@login_required
@role_required("admin")
def pickups():
    if request.method == "POST":
        pickup_id = request.form.get("pickup_id", type=int)
        volunteer_id = request.form.get("volunteer_id", type=int)
        pickup = PickupDetail.query.get_or_404(pickup_id)
        pickup.volunteer_id = volunteer_id
        if volunteer_id:
            pickup.status = "assigned"
            vol = db.session.get(Volunteer, volunteer_id)
            if vol and vol.user:
                notify_user(
                    vol.user_id,
                    "Admin Assigned Pickup Task",
                    f"Pickup assigned for {pickup.donation.reference_code} ({pickup.donation.locality}).",
                    category="pickup",
                    link_url=url_for("volunteer.dashboard"),
                )
        log_audit("admin_assigned_volunteer", "pickup", target_id=pickup.id, actor_id=current_user.id, details={"volunteer_id": volunteer_id})
        db.session.commit()
        flash("Volunteer assignment updated.", "success")
        return redirect(url_for("admin.pickups"))

    pickups_list = PickupDetail.query.order_by(PickupDetail.created_at.desc()).all()
    available_vols = Volunteer.query.join(User).filter(User.is_deleted.is_(False), User.is_suspended.is_(False)).all()
    return render_template("admin/pickups.html", pickups=pickups_list, volunteers=available_vols, counts=_admin_sidebar_counts())


@admin_bp.route("/complaints", methods=["GET", "POST"])
@login_required
@role_required("admin")
def complaints():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "respond_complaint":
            comp = Complaint.query.get_or_404(request.form.get("complaint_id", type=int))
            comp.status = request.form.get("status", "resolved")
            comp.admin_response = request.form.get("admin_response", "").strip()
            comp.responded_by = current_user.id
            comp.responded_at = utcnow()
            notify_user(
                comp.user_id,
                f"Complaint Update: {comp.subject}",
                f"Status: {comp.status.upper()} | Response: {comp.admin_response}",
                category="support",
            )
            log_audit("complaint_responded", "complaint", target_id=comp.id, actor_id=current_user.id)
            db.session.commit()
            flash("Complaint response saved.", "success")
        elif action == "toggle_testimonial":
            rev = Review.query.get_or_404(request.form.get("review_id", type=int))
            rev.is_approved_testimonial = not rev.is_approved_testimonial
            rev.approved_by = current_user.id
            log_audit("testimonial_toggled", "review", target_id=rev.id, actor_id=current_user.id, details={"approved": rev.is_approved_testimonial})
            db.session.commit()
            flash("Testimonial visibility updated.", "success")
        return redirect(url_for("admin.complaints"))

    complaints_list = Complaint.query.order_by(Complaint.created_at.desc()).all()
    reviews_list = Review.query.order_by(Review.created_at.desc()).all()
    return render_template("admin/complaints.html", complaints=complaints_list, reviews=reviews_list, counts=_admin_sidebar_counts())


@admin_bp.route("/notifications", methods=["GET", "POST"])
@login_required
@role_required("admin")
def notifications():
    if request.method == "POST":
        target_role = request.form.get("target_role", "all")
        title = request.form.get("title", "").strip()
        message = request.form.get("message", "").strip()
        if title and message:
            q = User.query.filter_by(is_deleted=False, is_suspended=False)
            if target_role != "all":
                q = q.filter_by(role=target_role)
            users = q.all()
            for u in users:
                notify_user(u.id, title, message, category="announcement")
            log_audit("broadcast_notification", "notification", actor_id=current_user.id, details={"role": target_role, "count": len(users)})
            db.session.commit()
            flash(f"Broadcast sent to {len(users)} users.", "success")
        return redirect(url_for("admin.notifications"))

    recent_notifs = Notification.query.order_by(Notification.created_at.desc()).limit(40).all()
    return render_template("admin/notifications.html", notifications=recent_notifs, counts=_admin_sidebar_counts())


@admin_bp.route("/localities", methods=["GET", "POST"])
@login_required
@role_required("admin")
def localities():
    if request.method == "POST":
        action = request.form.get("action", "add")
        if action == "add":
            name = request.form.get("name", "").strip()
            city = request.form.get("city", "Mysuru").strip() or "Mysuru"
            state = request.form.get("state", "Karnataka").strip() or "Karnataka"
            pincode = request.form.get("pincode", "").strip()
            lat = request.form.get("latitude", type=float)
            lng = request.form.get("longitude", type=float)
            if name and lat is not None and lng is not None:
                exists = Locality.query.filter_by(name=name, city=city).first()
                if exists:
                    flash("This locality already exists for the selected city.", "warning")
                else:
                    loc = Locality(name=name, city=city, state=state, pincode=pincode, latitude=lat, longitude=lng, is_active=True)
                    db.session.add(loc)
                    log_audit("locality_added", "locality", actor_id=current_user.id, details={"name": name, "city": city})
                    db.session.commit()
                    flash(f"Added locality '{name}, {city}'.", "success")
            else:
                flash("Name, latitude, and longitude are required.", "warning")
        elif action == "toggle":
            loc = Locality.query.get_or_404(request.form.get("locality_id", type=int))
            loc.is_active = not loc.is_active
            log_audit("locality_toggled", "locality", target_id=loc.id, actor_id=current_user.id)
            db.session.commit()
            flash(f"Locality '{loc.name}' updated.", "info")
        return redirect(url_for("admin.localities"))

    locs = Locality.query.order_by(Locality.city.asc(), Locality.name.asc()).all()
    return render_template("admin/localities.html", localities=locs, counts=_admin_sidebar_counts())


@admin_bp.route("/settings", methods=["GET", "POST"])
@login_required
@role_required("admin")
def settings():
    if request.method == "POST":
        for key in ("default_search_radius_km", "require_food_admin_approval", "platform_support_phone", "platform_support_email"):
            val = request.form.get(key, "").strip()
            if val:
                row = SystemSetting.query.filter_by(setting_key=key).first()
                if not row:
                    row = SystemSetting(setting_key=key, setting_value=val)
                    db.session.add(row)
                else:
                    row.setting_value = val
        log_audit("settings_updated", "system_setting", actor_id=current_user.id)
        db.session.commit()
        flash("Platform settings saved.", "success")
        return redirect(url_for("admin.settings"))

    all_settings = {s.setting_key: s.setting_value for s in SystemSetting.query.all()}
    demo_stats = {
        "donors": Donor.query.filter_by(is_demo=True).count(),
        "orgs": Organization.query.filter_by(is_demo=True, is_deleted=False).count(),
        "donations": Donation.query.filter_by(is_demo=True, is_deleted=False).count(),
        "requests": DonationRequest.query.filter_by(is_demo=True).count(),
    }
    return render_template("admin/settings.html", settings=all_settings, demo_stats=demo_stats, counts=_admin_sidebar_counts())


@admin_bp.route("/audit-logs")
@login_required
@role_required("admin")
def audit_logs():
    logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(200).all()
    return render_template("admin/audit_logs.html", logs=logs, counts=_admin_sidebar_counts())
