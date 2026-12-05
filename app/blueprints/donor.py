import secrets
from pathlib import Path
from flask import Blueprint, render_template, redirect, url_for, flash, request, send_file, abort
from flask_login import login_required, current_user
from sqlalchemy import func
from app.extensions import db
from app.forms.donation_forms import DonationForm, ComplaintForm, ReviewForm
from app.models.donation import Donation, DonationImage, DonationTracking, FoodAssessment
from app.models.operations import Complaint, Locality, Notification, OrganizationRequirement, Review
from app.models.user import Organization, User, utcnow
from app.services.ai_assessment import food_assessment_engine
from app.services.audit_service import log_audit
from app.services.certificate_service import get_or_generate_certificate, CertificateGenerationError
from app.services.matching_service import find_matching_receivers, resolve_locality_coords
from app.services.notification_service import notify_user, get_or_create_preferences
from app.services.status_service import transition_donation_status, InvalidStatusTransition
from app.services.upload_service import save_validated_image, UploadValidationError
from app.utils.decorators import role_required
from app.utils.helpers import parse_local_datetime, normalize_indian_phone

donor_bp = Blueprint("donor", __name__, url_prefix="/donor")


def _generate_ref_code() -> str:
    year = utcnow().strftime("%Y")
    rand = secrets.token_hex(3).upper()
    return f"HC-MYS-{year}-{rand}"


@donor_bp.route("/dashboard")
@login_required
@role_required("donor")
def dashboard():
    donor = current_user.donor_profile
    donations = (
        Donation.query.filter_by(donor_id=donor.id, is_deleted=False)
        .order_by(Donation.created_at.desc())
        .all()
    )
    total_count = len(donations)
    pending_count = sum(1 for d in donations if d.status in ("Submitted", "Under Review"))
    approved_count = sum(
        1 for d in donations if d.status in ("Approved", "Available", "Requested", "Accepted", "Pickup Scheduled", "Picked Up", "Delivered")
    )
    completed_count = sum(1 for d in donations if d.status == "Completed")
    meals_impact = sum(d.estimated_portions or 0 for d in donations if d.status == "Completed" and d.category in ("Food", "Celebration"))

    recent_activities = (
        DonationTracking.query.join(Donation)
        .filter(Donation.donor_id == donor.id, Donation.is_deleted.is_(False))
        .order_by(DonationTracking.created_at.desc())
        .limit(10)
        .all()
    )
    unread_notifs = Notification.query.filter_by(user_id=current_user.id, channel="in_app", is_read=False).count()
    notifications = Notification.query.filter_by(user_id=current_user.id, channel="in_app").order_by(Notification.created_at.desc()).limit(6).all()

    # Isolation: demo donors see demo requirements/orgs; real donors see real requirements/orgs
    is_demo_user = bool(current_user.is_demo)
    approved_requirements = (
        OrganizationRequirement.query.filter_by(status="approved", is_demo=is_demo_user)
        .order_by(OrganizationRequirement.created_at.desc())
        .limit(8)
        .all()
    )
    available_orgs = (
        Organization.query.filter_by(is_deleted=False, is_demo=is_demo_user)
        .order_by(Organization.beneficiaries_count.desc())
        .limit(8)
        .all()
    )

    return render_template(
        "donor/dashboard.html",
        donor=donor,
        donations=donations,
        approved_requirements=approved_requirements,
        available_orgs=available_orgs,
        notifications=notifications,
        stats={
            "total": total_count,
            "pending": pending_count,
            "approved": approved_count,
            "completed": completed_count,
            "meals_impact": meals_impact,
            "unread_notifs": unread_notifs,
        },
        recent_activities=recent_activities,
    )


@donor_bp.route("/donations/new", methods=["GET", "POST"])
@login_required
@role_required("donor")
def create_donation():
    donor = current_user.donor_profile
    form = DonationForm()
    localities = Locality.query.filter_by(is_active=True).order_by(Locality.name.asc()).all()

    if request.method == "GET":
        form.pickup_address.data = donor.address
        form.city.data = donor.city
        form.locality.data = donor.locality
        form.pincode.data = donor.pincode
        form.latitude.data = donor.latitude
        form.longitude.data = donor.longitude
        req_id = request.args.get("req_id", type=int)
        cat_arg = request.args.get("category")
        if cat_arg in ("Food", "Clothes", "Essentials", "Celebration"):
            form.category.data = cat_arg
        if req_id:
            req_obj = db.session.get(OrganizationRequirement, req_id)
            if req_obj and req_obj.is_demo == bool(current_user.is_demo):
                form.category.data = req_obj.category if req_obj.category in ("Food", "Clothes", "Essentials", "Celebration") else "Food"
                form.title.data = f"{req_obj.quantity_needed:g} {req_obj.unit} {req_obj.item_name} for {req_obj.organization.organization_name if req_obj.organization else 'Care Home'}"
                form.quantity_value.data = req_obj.quantity_needed
                form.quantity_unit.data = req_obj.unit
                form.estimated_portions.data = int(req_obj.quantity_needed * 2) if req_obj.unit == "kg" else int(req_obj.quantity_needed)

    if form.validate_on_submit():
        lat = form.latitude.data
        lng = form.longitude.data
        if lat is None or lng is None:
            lat, lng = resolve_locality_coords(form.locality.data, form.city.data)

        prepared_dt = parse_local_datetime(form.prepared_at.data)
        expires_dt = parse_local_datetime(form.expires_at.data)

        if form.category.data == "Food" and not expires_dt and not current_user.is_demo:
            flash("Please provide Expiry / Recommended Consumption Time for food donations.", "warning")
            return render_template("donor/create_donation.html", form=form, localities=localities)

        req_id = request.form.get("fulfilled_requirement_id", type=int) or request.args.get("req_id", type=int)
        if req_id:
            req_check = db.session.get(OrganizationRequirement, req_id)
            if not req_check or req_check.is_demo != bool(current_user.is_demo):
                req_id = None

        donation = Donation(
            reference_code=_generate_ref_code(),
            donor_id=donor.id,
            category=form.category.data,
            title=form.title.data.strip(),
            description=(form.description.data or "").strip() or None,
            quantity_value=form.quantity_value.data,
            quantity_unit=form.quantity_unit.data.strip(),
            estimated_portions=form.estimated_portions.data or int(form.quantity_value.data),
            food_category=(form.food_category.data or "").strip() or None,
            dietary_type=form.dietary_type.data if form.category.data in ("Food", "Celebration") else None,
            prepared_at=prepared_dt,
            expires_at=expires_dt,
            storage_conditions=(form.storage_conditions.data or "").strip() or None,
            storage_temperature=(form.storage_temperature.data or "").strip() or None,
            clothing_type=(form.clothing_type.data or "").strip() or None,
            clothing_size=(form.clothing_size.data or "").strip() or None,
            item_condition=(form.item_condition.data or "").strip() or None,
            event_name=(form.event_name.data or "").strip() or None,
            event_type=(form.event_type.data or "").strip() or None,
            pickup_address=form.pickup_address.data.strip(),
            city=form.city.data.strip() or "Mysuru",
            locality=form.locality.data.strip(),
            pincode=form.pincode.data.strip(),
            latitude=lat,
            longitude=lng,
            status="Submitted",
            fulfilled_requirement_id=req_id,
            is_demo=bool(current_user.is_demo),
            ai_assessment_status="Pending Review" if form.category.data == "Food" else "Not Applicable",
        )
        db.session.add(donation)
        db.session.flush()

        # Handle uploaded images + AI assessment for food
        uploaded_files = request.files.getlist("images")
        saved_images = []
        for idx, file_storage in enumerate(uploaded_files):
            if not file_storage or not file_storage.filename:
                continue
            try:
                res = save_validated_image(file_storage, subfolder="donations", public=True)
            except UploadValidationError as exc:
                db.session.rollback()
                flash(f"Image error: {exc}", "danger")
                return render_template("donor/create_donation.html", form=form, localities=localities)

            img_row = DonationImage(
                donation_id=donation.id,
                file_path=res["rel_path"],
                original_filename=res["original_filename"],
                mime_type=res["mime_type"],
                file_size=res["file_size"],
                is_primary=(idx == 0),
            )
            db.session.add(img_row)
            saved_images.append(res)

        if donation.category == "Food" and saved_images:
            ai_result = food_assessment_engine.assess_food_image(saved_images[0]["abs_path"])
            donation.ai_assessment_status = ai_result["classification"]
            db.session.add(
                FoodAssessment(
                    donation_id=donation.id,
                    image_path=saved_images[0]["rel_path"],
                    classification=ai_result["classification"],
                    confidence=ai_result["confidence"],
                    model_version=ai_result["model_version"],
                    analysis_mode=ai_result["analysis_mode"],
                    notes=ai_result["notes"],
                )
            )
            if ai_result["classification"] == "Visible Spoilage Indicators":
                transition_donation_status(
                    donation,
                    "Under Review",
                    actor_id=current_user.id,
                    remarks="Auto-routed to Under Review: AI visual screening flagged spoilage indicators.",
                )
            else:
                db.session.add(
                    DonationTracking(
                        donation_id=donation.id,
                        previous_status=None,
                        new_status="Submitted",
                        updated_by=current_user.id,
                        remarks="Donation submitted with food safety metadata and visual screening.",
                    )
                )
                transition_donation_status(
                    donation,
                    "Available",
                    actor_id=current_user.id,
                    remarks="Published immediately as Available for instant discovery in Mysuru.",
                )
        else:
            db.session.add(
                DonationTracking(
                    donation_id=donation.id,
                    previous_status=None,
                    new_status="Submitted",
                    updated_by=current_user.id,
                    remarks="Donation submitted for verification.",
                )
            )
            transition_donation_status(
                donation,
                "Available",
                actor_id=current_user.id,
                remarks="Published immediately as Available for instant discovery in Mysuru.",
            )

        notify_user(
            current_user.id,
            "Donation Submitted",
            f"Your donation '{donation.title}' ({donation.reference_code}) has been submitted for review.",
            category="donation",
            link_url=url_for("donor.track_donation", donation_id=donation.id),
        )
        admins = User.query.filter_by(role="admin", is_deleted=False).all()
        for adm in admins:
            notify_user(
                adm.id,
                "New Donation Pending Approval",
                f"{donation.category} donation '{donation.title}' in {donation.locality}, {donation.city} awaits verification.",
                category="admin",
                link_url=url_for("admin.donations"),
            )

        log_audit("donation_created", "donation", target_id=donation.id, actor_id=current_user.id)
        db.session.commit()

        flash(f"Donation {donation.reference_code} created successfully!", "success")
        return redirect(url_for("donor.track_donation", donation_id=donation.id))

    return render_template("donor/create_donation.html", form=form, localities=localities)


@donor_bp.route("/donations/<int:donation_id>/edit", methods=["GET", "POST"])
@login_required
@role_required("donor")
def edit_donation(donation_id: int):
    donor = current_user.donor_profile
    donation = Donation.query.filter_by(id=donation_id, donor_id=donor.id, is_deleted=False).first_or_404()
    if donation.status not in ("Submitted", "Under Review", "Approved", "Available"):
        flash("Donations cannot be edited once accepted or picked up.", "warning")
        return redirect(url_for("donor.track_donation", donation_id=donation.id))

    form = DonationForm(obj=donation)
    localities = Locality.query.filter_by(is_active=True).order_by(Locality.name.asc()).all()

    if form.validate_on_submit():
        donation.category = form.category.data
        donation.title = form.title.data.strip()
        donation.description = (form.description.data or "").strip() or None
        donation.quantity_value = form.quantity_value.data
        donation.quantity_unit = form.quantity_unit.data.strip()
        donation.estimated_portions = form.estimated_portions.data or int(form.quantity_value.data)
        donation.food_category = (form.food_category.data or "").strip() or None
        donation.dietary_type = form.dietary_type.data
        donation.storage_conditions = (form.storage_conditions.data or "").strip() or None
        donation.storage_temperature = (form.storage_temperature.data or "").strip() or None
        donation.clothing_type = (form.clothing_type.data or "").strip() or None
        donation.clothing_size = (form.clothing_size.data or "").strip() or None
        donation.item_condition = (form.item_condition.data or "").strip() or None
        donation.event_name = (form.event_name.data or "").strip() or None
        donation.event_type = (form.event_type.data or "").strip() or None
        donation.pickup_address = form.pickup_address.data.strip()
        donation.city = form.city.data.strip() or "Mysuru"
        donation.locality = form.locality.data.strip()
        donation.pincode = form.pincode.data.strip()

        if form.prepared_at.data:
            donation.prepared_at = parse_local_datetime(form.prepared_at.data) or donation.prepared_at
        if form.expires_at.data:
            donation.expires_at = parse_local_datetime(form.expires_at.data) or donation.expires_at

        lat, lng = form.latitude.data, form.longitude.data
        if lat is None or lng is None:
            lat, lng = resolve_locality_coords(donation.locality, donation.city)
        donation.latitude = lat
        donation.longitude = lng

        log_audit("donation_updated", "donation", target_id=donation.id, actor_id=current_user.id)
        db.session.commit()
        flash("Donation updated successfully.", "success")
        return redirect(url_for("donor.track_donation", donation_id=donation.id))

    return render_template("donor/edit_donation.html", form=form, donation=donation, localities=localities)


@donor_bp.route("/donations/<int:donation_id>/cancel", methods=["POST"])
@login_required
@role_required("donor")
def cancel_donation(donation_id: int):
    donor = current_user.donor_profile
    donation = Donation.query.filter_by(id=donation_id, donor_id=donor.id, is_deleted=False).first_or_404()
    reason = request.form.get("reason", "Cancelled by donor.").strip()
    try:
        transition_donation_status(donation, "Cancelled", actor_id=current_user.id, remarks=reason)
        if donation.accepted_receiver and donation.accepted_receiver.user:
            notify_user(
                donation.accepted_receiver.user_id,
                "Donation Cancelled",
                f"Donation {donation.reference_code} was cancelled by the donor. Reason: {reason}",
                category="donation",
            )
        log_audit("donation_cancelled", "donation", target_id=donation.id, actor_id=current_user.id, details={"reason": reason})
        db.session.commit()
        flash("Donation cancelled.", "info")
    except InvalidStatusTransition as exc:
        flash(str(exc), "danger")
    return redirect(url_for("donor.dashboard"))


@donor_bp.route("/donations/<int:donation_id>/track")
@login_required
@role_required("donor")
def track_donation(donation_id: int):
    donor = current_user.donor_profile
    donation = Donation.query.filter_by(id=donation_id, donor_id=donor.id, is_deleted=False).first_or_404()
    suggested_receivers = find_matching_receivers(donation, limit=5) if donation.status in ("Approved", "Available", "Requested") else []
    return render_template("donor/track.html", donation=donation, suggested_receivers=suggested_receivers)


@donor_bp.route("/donations/<int:donation_id>/certificate")
@login_required
@role_required("donor")
def download_certificate(donation_id: int):
    donor = current_user.donor_profile
    donation = Donation.query.filter_by(id=donation_id, donor_id=donor.id, is_deleted=False).first_or_404()
    try:
        cert = get_or_generate_certificate(donation)
    except CertificateGenerationError as exc:
        flash(str(exc), "warning")
        return redirect(url_for("donor.track_donation", donation_id=donation.id))

    pdf_path = Path(cert.pdf_path)
    if not pdf_path.is_file():
        abort(404)
    return send_file(pdf_path, as_attachment=True, download_name=f"{cert.certificate_number}.pdf")


@donor_bp.route("/certificates")
@login_required
@role_required("donor")
def certificates():
    donor = current_user.donor_profile
    completed_donations = (
        Donation.query.filter_by(donor_id=donor.id, status="Completed", is_deleted=False)
        .order_by(Donation.updated_at.desc())
        .all()
    )
    return render_template("donor/certificates.html", donor=donor, completed_donations=completed_donations)


@donor_bp.route("/profile", methods=["GET", "POST"])
@login_required
@role_required("donor")
def profile():
    donor = current_user.donor_profile
    pref = get_or_create_preferences(current_user.id)
    localities = Locality.query.filter_by(is_active=True).order_by(Locality.name.asc()).all()
    complaint_form = ComplaintForm(prefix="complaint")
    review_form = ReviewForm(prefix="review")

    if request.method == "POST":
        action = request.form.get("action", "profile")
        if action == "profile":
            current_user.full_name = request.form.get("full_name", current_user.full_name).strip()
            current_user.phone = normalize_indian_phone(request.form.get("phone", current_user.phone))
            donor.business_name = request.form.get("business_name", "").strip() or None
            donor.address = request.form.get("address", donor.address).strip()
            donor.locality = request.form.get("locality", donor.locality).strip()
            donor.pincode = request.form.get("pincode", donor.pincode).strip()
            lat, lng = resolve_locality_coords(donor.locality, donor.city)
            donor.latitude, donor.longitude = lat, lng

            pref.in_app_enabled = bool(request.form.get("in_app_enabled"))
            pref.email_enabled = bool(request.form.get("email_enabled"))
            pref.sms_enabled = bool(request.form.get("sms_enabled"))
            pref.whatsapp_enabled = bool(request.form.get("whatsapp_enabled"))
            db.session.commit()
            flash("Donor profile and notification preferences updated.", "success")
            return redirect(url_for("donor.profile"))

        if action == "complaint" and complaint_form.validate_on_submit():
            db.session.add(
                Complaint(
                    user_id=current_user.id,
                    donation_id=complaint_form.donation_id.data,
                    subject=complaint_form.subject.data.strip(),
                    category=complaint_form.category.data,
                    description=complaint_form.description.data.strip(),
                )
            )
            db.session.commit()
            flash("Complaint submitted. Our Mysuru team will review it shortly.", "success")
            return redirect(url_for("donor.profile"))

        if action == "review" and review_form.validate_on_submit():
            db.session.add(
                Review(
                    user_id=current_user.id,
                    donation_id=review_form.donation_id.data,
                    rating=int(review_form.rating.data),
                    comment=review_form.comment.data.strip(),
                    role_label=donor.donor_type or "Donor",
                    is_approved_testimonial=False,
                )
            )
            db.session.commit()
            flash("Thank you for your feedback! Testimonials appear publicly after admin approval.", "success")
            return redirect(url_for("donor.profile"))

    notifications = Notification.query.filter_by(user_id=current_user.id, channel="in_app").order_by(Notification.created_at.desc()).limit(25).all()
    complaints = Complaint.query.filter_by(user_id=current_user.id).order_by(Complaint.created_at.desc()).all()
    return render_template(
        "donor/profile.html",
        donor=donor,
        pref=pref,
        localities=localities,
        notifications=notifications,
        complaints=complaints,
        complaint_form=complaint_form,
        review_form=review_form,
    )
