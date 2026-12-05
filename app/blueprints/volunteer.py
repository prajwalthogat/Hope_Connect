from flask import Blueprint, render_template, redirect, url_for, flash, request, session, send_file, abort
from flask_login import login_required, current_user
from app.extensions import db
from app.models.donation import Donation, PickupDetail
from app.models.operations import Locality, Notification, Review
from app.models.user import utcnow
from app.services.audit_service import log_audit
from app.services.certificate_service import get_or_generate_volunteer_certificate, CertificateGenerationError
from app.services.matching_service import resolve_locality_coords
from app.services.notification_service import notify_user, get_or_create_preferences
from app.services.qr_service import verify_qr_action
from app.services.status_service import transition_donation_status
from app.utils.decorators import role_required
from app.utils.helpers import normalize_indian_phone

volunteer_bp = Blueprint("volunteer", __name__, url_prefix="/volunteer")


@volunteer_bp.route("/dashboard")
@login_required
@role_required("volunteer")
def dashboard():
    vol = current_user.volunteer_profile
    assigned_pickups = (
        PickupDetail.query.filter_by(volunteer_id=vol.id)
        .filter(PickupDetail.status.in_(["scheduled", "assigned", "picked_up"]))
        .order_by(PickupDetail.scheduled_time.asc())
        .all()
    )
    dismissed_ids = set(session.get("declined_open_pickups", []))
    open_pickups = [
        p for p in (
            PickupDetail.query.join(Donation)
            .filter(
                PickupDetail.volunteer_id.is_(None),
                PickupDetail.status == "scheduled",
                Donation.is_deleted.is_(False),
                Donation.is_demo == bool(current_user.is_demo),
            )
            .order_by(PickupDetail.scheduled_time.asc())
            .all()
        )
        if p.id not in dismissed_ids
    ]
    completed_pickups = (
        PickupDetail.query.filter_by(volunteer_id=vol.id, status="delivered")
        .order_by(PickupDetail.delivered_at.desc())
        .limit(20)
        .all()
    )
    unread_notifs = Notification.query.filter_by(user_id=current_user.id, channel="in_app", is_read=False).count()

    return render_template(
        "volunteer/dashboard.html",
        volunteer=vol,
        assigned_pickups=assigned_pickups,
        open_pickups=open_pickups,
        completed_pickups=completed_pickups,
        stats={
            "active_tasks": len(assigned_pickups),
            "open_tasks": len(open_pickups),
            "total_deliveries": vol.total_deliveries,
            "unread_notifs": unread_notifs,
        },
    )


@volunteer_bp.route("/availability", methods=["POST"])
@login_required
@role_required("volunteer")
def update_availability():
    vol = current_user.volunteer_profile
    status = request.form.get("availability_status", "available")
    if status in ("available", "busy", "offline"):
        vol.availability_status = status
        db.session.commit()
        flash(f"Availability updated to '{status}'.", "success")
    return redirect(url_for("volunteer.dashboard"))


@volunteer_bp.route("/pickups/<int:pickup_id>/accept", methods=["POST"])
@login_required
@role_required("volunteer")
def accept_pickup(pickup_id: int):
    vol = current_user.volunteer_profile
    pickup = PickupDetail.query.filter_by(id=pickup_id).first_or_404()
    if pickup.volunteer_id is not None and pickup.volunteer_id != vol.id:
        flash("This pickup task was already claimed by another volunteer.", "warning")
        return redirect(url_for("volunteer.dashboard"))

    pickup.volunteer_id = vol.id
    pickup.status = "assigned"
    log_audit("volunteer_accepted_pickup", "pickup", target_id=pickup.id, actor_id=current_user.id)
    if pickup.donation and pickup.donation.donor and pickup.donation.donor.user:
        notify_user(
            pickup.donation.donor.user_id,
            "Volunteer Assigned for Pickup",
            f"Volunteer {current_user.full_name} will pick up {pickup.donation.reference_code}.",
            category="pickup",
        )
    db.session.commit()
    flash("Pickup task assigned to you!", "success")
    return redirect(url_for("volunteer.dashboard"))


@volunteer_bp.route("/pickups/<int:pickup_id>/decline", methods=["POST"])
@login_required
@role_required("volunteer")
def decline_pickup(pickup_id: int):
    vol = current_user.volunteer_profile
    pickup = PickupDetail.query.filter_by(id=pickup_id).first_or_404()
    reason = (request.form.get("reason") or "Declined by volunteer.").strip()

    if pickup.volunteer_id == vol.id:
        if pickup.status in ("picked_up", "delivered"):
            flash("Cannot decline a pickup that is already picked up or delivered.", "warning")
            return redirect(url_for("volunteer.dashboard"))
        pickup.volunteer_id = None
        pickup.status = "scheduled"
        if pickup.receiver and pickup.receiver.user_id:
            notify_user(
                pickup.receiver.user_id,
                "Volunteer Declined Pickup",
                f"Volunteer {current_user.full_name} declined pickup for {pickup.donation.reference_code}. Task returned to open pool.",
                category="pickup",
            )
        log_audit("volunteer_declined_assigned_pickup", "pickup", target_id=pickup.id, actor_id=current_user.id, details={"reason": reason})
        db.session.commit()
        flash("Pickup task declined and returned to the open volunteer pool.", "info")
    else:
        declined = session.get("declined_open_pickups", [])
        if pickup.id not in declined:
            declined.append(pickup.id)
            session["declined_open_pickups"] = declined
        log_audit("volunteer_declined_open_pickup", "pickup", target_id=pickup.id, actor_id=current_user.id, details={"reason": reason}, commit=True)
        flash("Open pickup task declined and hidden from your queue.", "info")

    return redirect(url_for("volunteer.dashboard"))


@volunteer_bp.route("/pickups/<int:pickup_id>/confirm-pickup", methods=["POST"])
@login_required
@role_required("volunteer")
def confirm_pickup(pickup_id: int):
    vol = current_user.volunteer_profile
    pickup = PickupDetail.query.filter_by(id=pickup_id, volunteer_id=vol.id).first_or_404()
    donation = pickup.donation
    if donation.status not in ("Accepted", "Pickup Scheduled"):
        flash(f"Pickup cannot be confirmed in status '{donation.status}'.", "warning")
        return redirect(url_for("volunteer.dashboard"))

    pickup.status = "picked_up"
    pickup.picked_up_at = utcnow()
    if donation.qr_verification and not donation.qr_verification.pickup_verified_at:
        donation.qr_verification.pickup_verified_at = utcnow()
        donation.qr_verification.pickup_verified_by = current_user.id
    transition_donation_status(
        donation,
        "Picked Up",
        actor_id=current_user.id,
        remarks=f"Picked up by volunteer {current_user.full_name}.",
    )
    if donation.accepted_receiver and donation.accepted_receiver.user:
        notify_user(
            donation.accepted_receiver.user_id,
            "Donation Picked Up & In Transit",
            f"Volunteer {current_user.full_name} has collected {donation.reference_code}.",
            category="pickup",
        )
    db.session.commit()
    flash("Pickup confirmed! Please deliver to the verified receiver and scan QR.", "success")
    return redirect(url_for("volunteer.dashboard"))


@volunteer_bp.route("/pickups/<int:pickup_id>/confirm-delivery", methods=["POST"])
@login_required
@role_required("volunteer")
def confirm_delivery(pickup_id: int):
    vol = current_user.volunteer_profile
    pickup = PickupDetail.query.filter_by(id=pickup_id, volunteer_id=vol.id).first_or_404()
    donation = pickup.donation
    if donation.status not in ("Picked Up", "Accepted", "Pickup Scheduled"):
        flash(f"Delivery cannot be confirmed in status '{donation.status}'.", "warning")
        return redirect(url_for("volunteer.dashboard"))

    if donation.status in ("Accepted", "Pickup Scheduled"):
        transition_donation_status(donation, "Picked Up", actor_id=current_user.id, remarks="Picked up by volunteer.")
        pickup.picked_up_at = pickup.picked_up_at or utcnow()

    pickup.status = "delivered"
    pickup.delivered_at = utcnow()
    vol.total_deliveries += 1
    if donation.qr_verification:
        donation.qr_verification.delivery_verified_at = utcnow()
        donation.qr_verification.delivery_verified_by = current_user.id
        donation.qr_verification.is_used = True

    transition_donation_status(donation, "Delivered", actor_id=current_user.id, remarks=f"Delivered by volunteer {current_user.full_name}.")
    transition_donation_status(donation, "Completed", actor_id=current_user.id, remarks="Completed via volunteer delivery.")

    if donation.donor and donation.donor.user:
        notify_user(
            donation.donor.user_id,
            "Donation Completed!",
            f"Your donation {donation.reference_code} was delivered. Your PDF impact certificate is ready.",
            category="donation",
            link_url=url_for("donor.track_donation", donation_id=donation.id),
        )
    db.session.commit()
    flash("Delivery confirmed and donation marked Completed! Your Volunteer Service Certificate is ready to download.", "success")
    return redirect(url_for("volunteer.dashboard"))


@volunteer_bp.route("/pickups/<int:pickup_id>/certificate")
@login_required
@role_required("volunteer")
def download_certificate(pickup_id: int):
    vol = current_user.volunteer_profile
    pickup = PickupDetail.query.filter_by(id=pickup_id, volunteer_id=vol.id).first_or_404()
    try:
        pdf_path = get_or_generate_volunteer_certificate(pickup)
    except CertificateGenerationError as exc:
        flash(str(exc), "warning")
        return redirect(url_for("volunteer.dashboard"))
    if not pdf_path.is_file():
        abort(404)
    return send_file(pdf_path, as_attachment=True, download_name=pdf_path.name)


@volunteer_bp.route("/scan-qr", methods=["GET", "POST"])
@login_required
@role_required("volunteer")
def scan_qr():
    vol = current_user.volunteer_profile
    active_pickups = (
        PickupDetail.query.filter_by(volunteer_id=vol.id)
        .filter(PickupDetail.status.in_(["scheduled", "assigned", "picked_up"]))
        .order_by(PickupDetail.scheduled_time.asc())
        .all()
    )
    if request.method == "POST":
        raw_token = request.form.get("qr_token", "").strip()
        action_type = request.form.get("action_type", "auto")
        res = verify_qr_action(raw_token, current_user.id, action_type=action_type)
        if res["ok"]:
            flash(res["message"], "success")
        else:
            flash(res["error"], "danger")
        return redirect(url_for("volunteer.scan_qr"))
    return render_template("volunteer/scan_qr.html", active_pickups=active_pickups)


@volunteer_bp.route("/profile", methods=["GET", "POST"])
@login_required
@role_required("volunteer")
def profile():
    vol = current_user.volunteer_profile
    pref = get_or_create_preferences(current_user.id)
    localities = Locality.query.filter_by(is_active=True).order_by(Locality.name.asc()).all()

    if request.method == "POST":
        action = request.form.get("action", "profile")
        if action == "profile":
            current_user.full_name = request.form.get("full_name", current_user.full_name).strip()
            current_user.phone = normalize_indian_phone(request.form.get("phone", current_user.phone))
            vol.locality = request.form.get("locality", vol.locality).strip()
            vol.vehicle_type = request.form.get("vehicle_type", vol.vehicle_type).strip()
            vol.service_radius_km = request.form.get("service_radius_km", type=float) or vol.service_radius_km
            lat, lng = resolve_locality_coords(vol.locality, vol.city)
            vol.latitude, vol.longitude = lat, lng
            pref.in_app_enabled = bool(request.form.get("in_app_enabled"))
            pref.email_enabled = bool(request.form.get("email_enabled"))
            pref.sms_enabled = bool(request.form.get("sms_enabled"))
            pref.whatsapp_enabled = bool(request.form.get("whatsapp_enabled"))
            db.session.commit()
            flash("Volunteer profile updated.", "success")
            return redirect(url_for("volunteer.profile"))

        if action == "review":
            rating = request.form.get("rating", type=int) or 5
            comment = request.form.get("comment", "").strip()
            if len(comment) >= 8:
                db.session.add(
                    Review(
                        user_id=current_user.id,
                        rating=rating,
                        comment=comment,
                        role_label="Mysuru Volunteer",
                        is_approved_testimonial=False,
                    )
                )
                db.session.commit()
                flash("Thank you for sharing your volunteer feedback!", "success")
            return redirect(url_for("volunteer.profile"))

    notifications = Notification.query.filter_by(user_id=current_user.id, channel="in_app").order_by(Notification.created_at.desc()).limit(20).all()
    return render_template("volunteer/profile.html", volunteer=vol, pref=pref, localities=localities, notifications=notifications)
