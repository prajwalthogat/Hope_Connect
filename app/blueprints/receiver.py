from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from sqlalchemy import update
from app.extensions import db
from app.forms.donation_forms import ComplaintForm, ReviewForm
from app.models.donation import Donation, DonationRequest, PickupDetail
from app.models.operations import Beneficiary, Complaint, Locality, Notification, OrganizationRequirement, Review
from app.models.user import Donor, Organization, User, Volunteer, utcnow
from app.services.audit_service import log_audit
from app.services.matching_service import find_nearby_donations, resolve_locality_coords
from app.services.notification_service import notify_user, get_or_create_preferences
from app.services.qr_service import ensure_qr_for_donation, verify_qr_action
from app.services.status_service import transition_donation_status, expire_overdue_donations, InvalidStatusTransition
from app.utils.decorators import role_required, verified_receiver_required
from app.utils.helpers import parse_local_datetime, normalize_indian_phone

receiver_bp = Blueprint("receiver", __name__, url_prefix="/receiver")


@receiver_bp.route("/dashboard")
@login_required
@role_required("receiver")
def dashboard():
    expire_overdue_donations()
    receiver = current_user.receiver_profile
    is_demo_user = bool(current_user.is_demo)

    # Strict isolation: demo receivers only browse demo donations; real receivers only browse real donations
    available_matches = find_nearby_donations(
        city=None if is_demo_user else receiver.city,
        user_lat=receiver.latitude,
        user_lng=receiver.longitude,
        radius_km=50.0 if is_demo_user else 25.0,
        statuses=("Available", "Approved"),
        include_demo=is_demo_user,
    )
    if is_demo_user and not available_matches:
        demo_open = Donation.query.filter(
            Donation.is_deleted.is_(False),
            Donation.is_demo.is_(True),
            Donation.status.in_(["Available", "Approved", "Pending"]),
        ).order_by(Donation.created_at.desc()).limit(8).all()
        available_matches = [{"donation": d, "distance_km": None, "latitude": d.latitude or 12.2958, "longitude": d.longitude or 76.6394} for d in demo_open]

    my_requests = (
        DonationRequest.query.filter_by(receiver_id=receiver.id)
        .order_by(DonationRequest.created_at.desc())
        .all()
    )
    org_id = receiver.organization.id if receiver.organization else None
    my_requirements = (
        OrganizationRequirement.query.filter(
            db.or_(
                OrganizationRequirement.receiver_id == receiver.id,
                OrganizationRequirement.organization_id == org_id if org_id else False,
            )
        )
        .order_by(OrganizationRequirement.created_at.desc())
        .all()
    )
    accepted_q = Donation.query.filter(
        Donation.is_deleted.is_(False),
        Donation.is_demo == is_demo_user,
        Donation.status.in_(["Assigned", "Accepted", "Pickup Scheduled", "Picked Up", "In Transit", "Delivered"]),
    )
    if org_id:
        accepted_q = accepted_q.filter(
            db.or_(Donation.accepted_receiver_id == receiver.id, Donation.assigned_organization_id == org_id)
        )
    else:
        accepted_q = accepted_q.filter(Donation.accepted_receiver_id == receiver.id)
    accepted_donations = accepted_q.order_by(Donation.updated_at.desc()).all()

    completed_donations = (
        Donation.query.filter_by(accepted_receiver_id=receiver.id, status="Completed", is_deleted=False, is_demo=is_demo_user)
        .order_by(Donation.updated_at.desc())
        .all()
    )
    notifications = Notification.query.filter_by(user_id=current_user.id, channel="in_app").order_by(Notification.created_at.desc()).limit(8).all()
    unread_notifs = Notification.query.filter_by(user_id=current_user.id, channel="in_app", is_read=False).count()
    donors_list = Donor.query.join(User).filter(Donor.is_demo == is_demo_user, User.is_deleted.is_(False)).limit(15).all()

    # Dedicated NGO view when organization_type == "NGO"
    if receiver.organization_type == "NGO":
        community_reqs = OrganizationRequirement.query.filter_by(is_demo=is_demo_user).order_by(OrganizationRequirement.created_at.desc()).limit(12).all()
        beneficiaries = Beneficiary.query.filter_by(is_demo=is_demo_user).order_by(Beneficiary.assistance_date.desc()).limit(15).all()
        volunteers = Volunteer.query.join(User).filter(User.is_deleted.is_(False), User.is_demo == is_demo_user).all()
        return render_template(
            "receiver/ngo_dashboard.html",
            receiver=receiver,
            available_matches=available_matches[:8],
            my_requests=my_requests,
            my_requirements=my_requirements,
            community_reqs=community_reqs,
            accepted_donations=accepted_donations,
            completed_donations=completed_donations,
            beneficiaries=beneficiaries,
            volunteers=volunteers,
            donors_list=donors_list,
            notifications=notifications,
            stats={
                "available": len(available_matches),
                "requested": sum(1 for r in my_requests if r.status == "pending"),
                "accepted": len(accepted_donations),
                "completed": len(completed_donations),
                "unread_notifs": unread_notifs,
            },
        )

    return render_template(
        "receiver/dashboard.html",
        receiver=receiver,
        available_matches=available_matches[:8],
        my_requests=my_requests,
        my_requirements=my_requirements,
        accepted_donations=accepted_donations,
        completed_donations=completed_donations,
        notifications=notifications,
        donors_list=donors_list,
        stats={
            "available": len(available_matches),
            "requested": sum(1 for r in my_requests if r.status == "pending"),
            "accepted": len(accepted_donations),
            "completed": len(completed_donations),
            "unread_notifs": unread_notifs,
        },
    )


@receiver_bp.route("/requirements/create", methods=["POST"])
@login_required
@role_required("receiver")
@verified_receiver_required
def create_requirement():
    receiver = current_user.receiver_profile
    item_name = (request.form.get("item_name") or "").strip()
    category = (request.form.get("category") or "Food").strip()
    qty = request.form.get("quantity_needed", type=float) or 10.0
    unit = (request.form.get("unit") or "kg").strip()
    urgency = (request.form.get("urgency") or "Normal").strip()
    notes = (request.form.get("notes") or "").strip()

    if not item_name:
        flash("Item name is required for a requirement request.", "warning")
        return redirect(url_for("receiver.dashboard"))

    req_obj = OrganizationRequirement(
        organization_id=receiver.organization.id if receiver.organization else None,
        receiver_id=receiver.id,
        item_name=item_name,
        category=category,
        quantity_needed=qty,
        unit=unit,
        urgency=urgency,
        notes=notes or None,
        status="pending_approval",
        is_demo=bool(current_user.is_demo),
    )
    db.session.add(req_obj)

    admins = User.query.filter_by(role="admin", is_deleted=False).all()
    for adm in admins:
        notify_user(
            adm.id,
            "New Organization Requirement Request",
            f"{receiver.organization_name} requested {qty:g} {unit} of {item_name}.",
            category="donation",
            link_url=url_for("admin.donation_requests"),
        )
    log_audit("requirement_created", "organization_requirement", actor_id=current_user.id, details={"item": item_name, "qty": qty})
    db.session.commit()
    flash(f"Requirement for {qty:g} {unit} {item_name} submitted for admin approval.", "success")
    return redirect(url_for("receiver.dashboard"))


@receiver_bp.route("/contact-donor", methods=["POST"])
@login_required
@role_required("receiver")
def contact_donor():
    receiver = current_user.receiver_profile
    donor_id = request.form.get("donor_id", type=int)
    message = (request.form.get("message") or "").strip()
    donor = db.session.get(Donor, donor_id)
    if not donor or donor.is_demo != bool(current_user.is_demo) or not message:
        flash("Please select a valid donor and enter a message.", "warning")
        return redirect(url_for("receiver.dashboard"))

    notify_user(
        donor.user_id,
        f"Message from {receiver.organization_name}",
        message,
        category="message",
        link_url=url_for("donor.dashboard"),
        commit=True,
    )
    flash(f"Message sent to {donor.display_name}.", "success")
    return redirect(url_for("receiver.dashboard"))


@receiver_bp.route("/browse")
@login_required
@role_required("receiver")
def browse():
    expire_overdue_donations()
    receiver = current_user.receiver_profile
    locality = request.args.get("locality", "").strip()
    category = request.args.get("category", "All").strip()
    q_text = request.args.get("q", "").strip()

    def _to_float(v):
        try:
            return float(v) if v not in (None, "") else None
        except ValueError:
            return None

    radius_km = _to_float(request.args.get("radius_km"))
    min_qty = _to_float(request.args.get("min_qty"))

    matches = find_nearby_donations(
        city=None if current_user.is_demo else receiver.city,
        locality=locality or None,
        category=category,
        min_quantity=min_qty,
        user_lat=receiver.latitude,
        user_lng=receiver.longitude,
        radius_km=radius_km,
        query_text=q_text or None,
        include_demo=bool(current_user.is_demo),
    )
    localities = Locality.query.filter_by(is_active=True).order_by(Locality.name.asc()).all()
    return render_template(
        "receiver/browse.html",
        receiver=receiver,
        matches=matches,
        localities=localities,
        filters={
            "locality": locality,
            "category": category,
            "radius_km": radius_km or "",
            "min_qty": min_qty or "",
            "q": q_text,
        },
    )


@receiver_bp.route("/donations/<int:donation_id>/request", methods=["POST"])
@login_required
@role_required("receiver")
@verified_receiver_required
def request_donation(donation_id: int):
    receiver = current_user.receiver_profile
    donation = Donation.query.filter_by(id=donation_id, is_deleted=False).first_or_404()
    if donation.is_demo != bool(current_user.is_demo):
        flash("Access denied across demo/production boundary.", "danger")
        return redirect(url_for("receiver.browse"))
    if donation.status not in ("Approved", "Available", "Requested") or donation.accepted_receiver_id is not None:
        flash("This donation is no longer available for requests.", "warning")
        return redirect(url_for("receiver.browse"))

    existing = DonationRequest.query.filter_by(donation_id=donation.id, receiver_id=receiver.id).first()
    if existing:
        flash("You have already submitted a request for this donation.", "info")
        return redirect(url_for("receiver.dashboard"))

    msg = request.form.get("message", "").strip()
    portions = request.form.get("requested_portions", type=int) or donation.estimated_portions
    req_row = DonationRequest(
        donation_id=donation.id,
        receiver_id=receiver.id,
        status="pending",
        requested_portions=portions,
        message=msg[:400] if msg else None,
    )
    db.session.add(req_row)

    if donation.status in ("Approved", "Available"):
        transition_donation_status(
            donation,
            "Requested",
            actor_id=current_user.id,
            remarks=f"Requested by {receiver.organization_name}.",
        )

    if donation.donor and donation.donor.user:
        notify_user(
            donation.donor.user_id,
            "New Donation Request",
            f"{receiver.organization_name} ({receiver.locality}) requested your donation '{donation.title}'.",
            category="donation",
            link_url=url_for("donor.track_donation", donation_id=donation.id),
        )
    log_audit("donation_requested", "donation", target_id=donation.id, actor_id=current_user.id)
    db.session.commit()
    flash("Request submitted successfully!", "success")
    return redirect(url_for("receiver.dashboard"))


@receiver_bp.route("/donations/<int:donation_id>/accept", methods=["POST"])
@login_required
@role_required("receiver")
@verified_receiver_required
def accept_donation(donation_id: int):
    """
    Atomically accept a donation using conditional UPDATE to prevent duplicate acceptance
    under concurrent requests (works reliably across both MySQL and SQLite).
    """
    receiver = current_user.receiver_profile
    donation = Donation.query.filter_by(id=donation_id, is_deleted=False).first_or_404()
    if donation.is_demo != bool(current_user.is_demo):
        flash("Access denied across demo/production boundary.", "danger")
        return redirect(url_for("receiver.browse"))

    stmt = (
        update(Donation)
        .where(
            Donation.id == donation.id,
            Donation.is_deleted.is_(False),
            Donation.accepted_receiver_id.is_(None),
            Donation.status.in_(["Approved", "Available", "Requested"]),
            Donation.version == donation.version,
        )
        .values(
            accepted_receiver_id=receiver.id,
            version=donation.version + 1,
            updated_at=utcnow(),
        )
    )
    result = db.session.execute(stmt)
    if result.rowcount != 1:
        db.session.rollback()
        flash("Sorry, this donation was already claimed by another verified organization.", "warning")
        return redirect(url_for("receiver.browse"))

    db.session.refresh(donation)
    try:
        transition_donation_status(
            donation,
            "Accepted",
            actor_id=current_user.id,
            remarks=f"Accepted by verified organization: {receiver.organization_name}.",
        )
    except InvalidStatusTransition as exc:
        db.session.rollback()
        flash(str(exc), "danger")
        return redirect(url_for("receiver.browse"))

    # Update or create request record
    req_row = DonationRequest.query.filter_by(donation_id=donation.id, receiver_id=receiver.id).first()
    if req_row:
        req_row.status = "accepted"
        req_row.reviewed_by = current_user.id
        req_row.reviewed_at = utcnow()
    else:
        db.session.add(
            DonationRequest(
                donation_id=donation.id,
                receiver_id=receiver.id,
                status="accepted",
                requested_portions=donation.estimated_portions,
                reviewed_by=current_user.id,
                reviewed_at=utcnow(),
            )
        )

    # Reject other pending requests
    other_reqs = DonationRequest.query.filter(
        DonationRequest.donation_id == donation.id,
        DonationRequest.receiver_id != receiver.id,
        DonationRequest.status == "pending",
    ).all()
    for o in other_reqs:
        o.status = "rejected"
        o.reviewed_by = current_user.id
        o.reviewed_at = utcnow()

    ensure_qr_for_donation(donation)

    if donation.donor and donation.donor.user:
        notify_user(
            donation.donor.user_id,
            "Donation Accepted!",
            f"{receiver.organization_name} accepted your donation '{donation.title}' ({donation.reference_code}).",
            category="donation",
            link_url=url_for("donor.track_donation", donation_id=donation.id),
        )
    notify_user(
        current_user.id,
        "Donation Claimed & QR Ready",
        f"You accepted {donation.reference_code}. Schedule a pickup and use the QR code for verified handover.",
        category="donation",
        link_url=url_for("receiver.dashboard"),
    )
    log_audit("donation_accepted", "donation", target_id=donation.id, actor_id=current_user.id)
    db.session.commit()
    flash("Donation accepted! QR handover code generated. Please schedule pickup.", "success")
    return redirect(url_for("receiver.dashboard"))


@receiver_bp.route("/donations/<int:donation_id>/schedule-pickup", methods=["POST"])
@login_required
@role_required("receiver")
@verified_receiver_required
def schedule_pickup(donation_id: int):
    receiver = current_user.receiver_profile
    donation = Donation.query.filter_by(
        id=donation_id, accepted_receiver_id=receiver.id, is_deleted=False
    ).first_or_404()

    scheduled_dt = parse_local_datetime(request.form.get("scheduled_time"))
    if not scheduled_dt:
        flash("Please provide a valid pickup date and time.", "warning")
        return redirect(url_for("receiver.dashboard"))

    volunteer_id = request.form.get("volunteer_id", type=int)
    contact_name = request.form.get("pickup_contact_name", receiver.admin_officer_name).strip()
    contact_phone = normalize_indian_phone(request.form.get("pickup_contact_phone", receiver.contact_number))
    notes = request.form.get("pickup_notes", "").strip()

    pickup = donation.pickup_detail
    if not pickup:
        pickup = PickupDetail(
            donation_id=donation.id,
            receiver_id=receiver.id,
            scheduled_time=scheduled_dt,
            pickup_contact_name=contact_name,
            pickup_contact_phone=contact_phone,
            pickup_notes=notes or None,
            volunteer_id=volunteer_id,
            status="assigned" if volunteer_id else "scheduled",
        )
        db.session.add(pickup)
    else:
        pickup.scheduled_time = scheduled_dt
        pickup.pickup_contact_name = contact_name
        pickup.pickup_contact_phone = contact_phone
        pickup.pickup_notes = notes or None
        if volunteer_id:
            pickup.volunteer_id = volunteer_id
            pickup.status = "assigned"

    if donation.status == "Accepted":
        transition_donation_status(
            donation,
            "Pickup Scheduled",
            actor_id=current_user.id,
            remarks=f"Pickup scheduled by {receiver.organization_name}.",
        )

    if donation.donor and donation.donor.user:
        notify_user(
            donation.donor.user_id,
            "Pickup Scheduled",
            f"Pickup for {donation.reference_code} is scheduled by {receiver.organization_name}.",
            category="pickup",
            link_url=url_for("donor.track_donation", donation_id=donation.id),
        )
    if volunteer_id:
        vol = db.session.get(Volunteer, volunteer_id)
        if vol and vol.user:
            notify_user(
                vol.user_id,
                "New Pickup Task Assigned",
                f"You have a pickup task for {donation.reference_code} ({donation.locality} -> {receiver.locality}).",
                category="pickup",
                link_url=url_for("volunteer.dashboard"),
            )

    log_audit("pickup_scheduled", "donation", target_id=donation.id, actor_id=current_user.id)
    db.session.commit()
    flash("Pickup scheduled successfully.", "success")
    return redirect(url_for("receiver.dashboard"))


@receiver_bp.route("/donations/<int:donation_id>/confirm-delivery", methods=["POST"])
@login_required
@role_required("receiver")
@verified_receiver_required
def confirm_delivery(donation_id: int):
    receiver = current_user.receiver_profile
    org_id = receiver.organization.id if receiver.organization else None
    donation = Donation.query.filter_by(id=donation_id, is_deleted=False).first_or_404()
    if donation.accepted_receiver_id != receiver.id and (not org_id or donation.assigned_organization_id != org_id):
        flash("You are not authorized to confirm this donation.", "danger")
        return redirect(url_for("receiver.dashboard"))

    qr_token = request.form.get("qr_token", "").strip()
    if qr_token:
        res = verify_qr_action(qr_token, current_user.id, action_type="delivery")
        if not res["ok"]:
            flash(res["error"], "danger")
            return redirect(url_for("receiver.dashboard"))
    else:
        if donation.status in ("Assigned", "Accepted", "Pickup Scheduled"):
            transition_donation_status(
                donation,
                "Picked Up",
                actor_id=current_user.id,
                remarks="Pickup confirmed at delivery handover.",
            )
        if donation.status in ("Picked Up", "In Transit"):
            transition_donation_status(
                donation,
                "Delivered",
                actor_id=current_user.id,
                remarks=f"Delivery confirmed by {receiver.organization_name}.",
            )
        if donation.status == "Delivered":
            transition_donation_status(
                donation,
                "Completed",
                actor_id=current_user.id,
                remarks="Receipt confirmed and donation completed.",
            )
            if donation.pickup_detail:
                donation.pickup_detail.status = "delivered"
                donation.pickup_detail.delivered_at = utcnow()
        if donation.fulfilled_requirement_id:
            req_obj = db.session.get(OrganizationRequirement, donation.fulfilled_requirement_id)
            if req_obj:
                req_obj.status = "fulfilled"
        db.session.commit()

    if donation.donor and donation.donor.user:
        notify_user(
            donation.donor.user_id,
            "Donation Completed & Certificate Ready",
            f"Your donation {donation.reference_code} was delivered to {receiver.organization_name}. Your PDF impact certificate is ready!",
            category="donation",
            link_url=url_for("donor.track_donation", donation_id=donation.id),
            commit=True,
        )
    flash("Delivery confirmed and donation marked Completed!", "success")
    return redirect(url_for("receiver.dashboard"))


@receiver_bp.route("/profile", methods=["GET", "POST"])
@login_required
@role_required("receiver")
def profile():
    receiver = current_user.receiver_profile
    pref = get_or_create_preferences(current_user.id)
    localities = Locality.query.filter_by(is_active=True).order_by(Locality.name.asc()).all()
    complaint_form = ComplaintForm(prefix="complaint")
    review_form = ReviewForm(prefix="review")

    if request.method == "POST":
        action = request.form.get("action", "profile")
        if action == "profile":
            receiver.admin_officer_name = request.form.get("admin_officer_name", receiver.admin_officer_name).strip()
            receiver.contact_number = normalize_indian_phone(request.form.get("contact_number", receiver.contact_number))
            receiver.full_address = request.form.get("full_address", receiver.full_address).strip()
            receiver.locality = request.form.get("locality", receiver.locality).strip()
            receiver.pincode = request.form.get("pincode", receiver.pincode).strip()
            receiver.people_served = request.form.get("people_served", type=int) or receiver.people_served
            receiver.description = request.form.get("description", receiver.description).strip()
            receiver.preferred_categories = request.form.get("preferred_categories", receiver.preferred_categories).strip()
            lat, lng = resolve_locality_coords(receiver.locality, receiver.city)
            receiver.latitude, receiver.longitude = lat, lng

            pref.in_app_enabled = bool(request.form.get("in_app_enabled"))
            pref.email_enabled = bool(request.form.get("email_enabled"))
            pref.sms_enabled = bool(request.form.get("sms_enabled"))
            pref.whatsapp_enabled = bool(request.form.get("whatsapp_enabled"))
            db.session.commit()
            flash("Organization profile updated.", "success")
            return redirect(url_for("receiver.profile"))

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
            flash("Complaint logged for admin review.", "success")
            return redirect(url_for("receiver.profile"))

        if action == "review" and review_form.validate_on_submit():
            db.session.add(
                Review(
                    user_id=current_user.id,
                    donation_id=review_form.donation_id.data,
                    rating=int(review_form.rating.data),
                    comment=review_form.comment.data.strip(),
                    role_label=receiver.organization_type or "Receiver Organization",
                    is_approved_testimonial=False,
                )
            )
            db.session.commit()
            flash("Feedback submitted! Thank you.", "success")
            return redirect(url_for("receiver.profile"))

    notifications = Notification.query.filter_by(user_id=current_user.id, channel="in_app").order_by(Notification.created_at.desc()).limit(25).all()
    complaints = Complaint.query.filter_by(user_id=current_user.id).order_by(Complaint.created_at.desc()).all()
    return render_template(
        "receiver/profile.html",
        receiver=receiver,
        pref=pref,
        localities=localities,
        notifications=notifications,
        complaints=complaints,
        complaint_form=complaint_form,
        review_form=review_form,
    )
