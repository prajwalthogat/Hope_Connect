import hashlib
import secrets
from pathlib import Path
import qrcode
from flask import current_app, url_for
from app.extensions import db
from app.models.donation import Donation
from app.models.operations import QRVerification
from app.models.user import utcnow
from app.services.status_service import transition_donation_status


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def ensure_qr_for_donation(donation: Donation) -> tuple[QRVerification, str | None]:
    """
    Create a secure QR verification record and PNG image for an accepted donation.
    Returns (QRVerification, raw_token_if_newly_created).
    """
    if donation.qr_verification:
        return donation.qr_verification, None

    raw_token = secrets.token_urlsafe(32)
    token_digest = hash_token(raw_token)
    token_preview = raw_token[:8] + "..." + raw_token[-4:]

    qr_dir = Path(current_app.config["QR_FOLDER"])
    qr_dir.mkdir(parents=True, exist_ok=True)
    filename = f"qr_{donation.reference_code}_{secrets.token_hex(4)}.png"
    dest = qr_dir / filename

    try:
        verify_payload = url_for("public.verify_qr_landing", token=raw_token, _external=True)
    except RuntimeError:
        verify_payload = f"HOPECONNECT-QR:{raw_token}"

    qr_img = qrcode.QRCode(
        version=2,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=3,
    )
    qr_img.add_data(verify_payload)
    qr_img.make(fit=True)
    img = qr_img.make_image(fill_color="#101C2C", back_color="#FFFFFF")
    img.save(dest)

    qr_record = QRVerification(
        donation_id=donation.id,
        token_hash=token_digest,
        token_preview=token_preview,
        qr_image_path=filename,
    )
    db.session.add(qr_record)
    db.session.flush()
    return qr_record, raw_token


def verify_qr_action(raw_token: str, actor_user_id: int, action_type: str = "auto") -> dict:
    """
    Validate a scanned QR token (full URL containing ?token=..., raw token,
    or donation reference_code like HC-MYS-... / HC-DEMO-... for authorized actors)
    and atomically confirm pickup or delivery without allowing duplicate confirmation.
    """
    from app.models.user import User

    token = (raw_token or "").strip()
    if "token=" in token:
        token = token.split("token=")[-1].split("&")[0].strip()
    elif token.startswith("HOPECONNECT-QR:"):
        token = token.split("HOPECONNECT-QR:", 1)[1].strip()

    if not token:
        return {"ok": False, "error": "Please enter a QR token, QR URL, or Donation Reference Code."}

    digest = hash_token(token)
    qr_record = QRVerification.query.filter_by(token_hash=digest).first()

    # Fallback: allow matching by Donation Reference Code (e.g., HC-MYS-2026-...) or token_preview
    # ONLY if the acting user is authorized (assigned volunteer, accepted receiver, or admin)
    if not qr_record:
        actor = db.session.get(User, actor_user_id)
        donation_match = Donation.query.filter(
            Donation.is_deleted.is_(False),
            db.func.upper(Donation.reference_code) == token.upper(),
        ).first()
        if not donation_match:
            qr_by_preview = QRVerification.query.filter(
                db.func.lower(QRVerification.token_preview) == token.lower()
            ).first()
            donation_match = qr_by_preview.donation if qr_by_preview else None

        if donation_match and actor:
            is_authorized = actor.role == "admin"
            if actor.role == "receiver" and actor.receiver_profile and donation_match.accepted_receiver_id == actor.receiver_profile.id:
                is_authorized = True
            if (
                actor.role == "volunteer"
                and actor.volunteer_profile
                and donation_match.pickup_detail
                and donation_match.pickup_detail.volunteer_id == actor.volunteer_profile.id
            ):
                is_authorized = True

            if not is_authorized:
                return {"ok": False, "error": "You are not assigned to this donation. Accept the pickup task first."}

            qr_record, _ = ensure_qr_for_donation(donation_match)

    if not qr_record:
        return {"ok": False, "error": "Code not recognized. Check the Donation Reference (e.g., HC-DEMO-...) or scan the QR image."}

    donation = qr_record.donation
    if not donation or donation.is_deleted:
        return {"ok": False, "error": "Associated donation record not found."}

    now = utcnow()
    if action_type == "auto":
        if not qr_record.pickup_verified_at:
            action_type = "pickup"
        elif not qr_record.delivery_verified_at:
            action_type = "delivery"
        else:
            return {"ok": False, "error": "Duplicate confirmation blocked: pickup and delivery are already verified."}

    if action_type == "pickup":
        if qr_record.pickup_verified_at is not None:
            return {"ok": False, "error": "Pickup has already been verified for this donation."}
        if donation.status not in ("Accepted", "Assigned", "Pickup Scheduled"):
            return {"ok": False, "error": f"Cannot verify pickup while donation status is '{donation.status}'."}
        qr_record.pickup_verified_at = now
        qr_record.pickup_verified_by = actor_user_id
        if donation.pickup_detail:
            donation.pickup_detail.status = "picked_up"
            donation.pickup_detail.picked_up_at = now
        transition_donation_status(
            donation,
            "Picked Up",
            actor_id=actor_user_id,
            remarks=f"Pickup verified via QR/Reference ({donation.reference_code}).",
            force=True,
        )
        db.session.commit()
        return {"ok": True, "stage": "pickup", "donation": donation, "message": f"Pickup confirmed for {donation.reference_code}."}

    if action_type == "delivery":
        if qr_record.delivery_verified_at is not None or qr_record.is_used:
            return {"ok": False, "error": "Delivery has already been verified for this donation."}
        if donation.status not in ("Picked Up", "In Transit", "Accepted", "Assigned", "Pickup Scheduled"):
            return {"ok": False, "error": f"Cannot verify delivery while donation status is '{donation.status}'."}
        if not qr_record.pickup_verified_at:
            qr_record.pickup_verified_at = now
            qr_record.pickup_verified_by = actor_user_id
            transition_donation_status(
                donation,
                "Picked Up",
                actor_id=actor_user_id,
                remarks="Pickup auto-recorded at QR delivery verification.",
            )
        qr_record.delivery_verified_at = now
        qr_record.delivery_verified_by = actor_user_id
        qr_record.is_used = True
        if donation.pickup_detail:
            donation.pickup_detail.status = "delivered"
            donation.pickup_detail.delivered_at = now
            if donation.pickup_detail.volunteer:
                donation.pickup_detail.volunteer.total_deliveries += 1
        transition_donation_status(
            donation,
            "Delivered",
            actor_id=actor_user_id,
            remarks=f"Delivery verified via QR scan ({qr_record.token_preview}).",
        )
        transition_donation_status(
            donation,
            "Completed",
            actor_id=actor_user_id,
            remarks="Donation verified complete after QR delivery confirmation.",
        )
        db.session.commit()
        return {"ok": True, "stage": "delivery", "donation": donation, "message": "Delivery & completion confirmed via QR."}

    return {"ok": False, "error": "Unsupported verification action."}
