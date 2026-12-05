from app.extensions import db
from app.models.donation import Donation, DonationTracking
from app.models.user import utcnow

DONATION_STATUSES = [
    "Submitted",
    "Pending",
    "Under Review",
    "Approved",
    "Available",
    "Requested",
    "Assigned",
    "Accepted",
    "Pickup Scheduled",
    "Picked Up",
    "In Transit",
    "Delivered",
    "Completed",
    "Rejected",
    "Cancelled",
    "Expired",
]

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "Submitted": {"Pending", "Under Review", "Approved", "Available", "Assigned", "Rejected", "Cancelled", "Expired"},
    "Pending": {"Under Review", "Approved", "Available", "Assigned", "Rejected", "Cancelled", "Expired"},
    "Under Review": {"Approved", "Available", "Assigned", "Rejected", "Cancelled", "Expired"},
    "Approved": {"Available", "Requested", "Assigned", "Accepted", "Pickup Scheduled", "Rejected", "Cancelled", "Expired"},
    "Available": {"Requested", "Assigned", "Accepted", "Cancelled", "Expired"},
    "Requested": {"Assigned", "Accepted", "Available", "Rejected", "Cancelled", "Expired"},
    "Assigned": {"Pickup Scheduled", "In Transit", "Picked Up", "Delivered", "Completed", "Cancelled", "Rejected"},
    "Accepted": {"Assigned", "Pickup Scheduled", "In Transit", "Picked Up", "Cancelled"},
    "Pickup Scheduled": {"In Transit", "Picked Up", "Accepted", "Assigned", "Delivered", "Cancelled"},
    "Picked Up": {"In Transit", "Delivered", "Completed"},
    "In Transit": {"Delivered", "Completed"},
    "Delivered": {"Completed"},
    "Completed": set(),
    "Rejected": set(),
    "Cancelled": set(),
    "Expired": set(),
}

TERMINAL_STATUSES = {"Completed", "Rejected", "Cancelled", "Expired"}


class InvalidStatusTransition(ValueError):
    """Raised when an invalid donation lifecycle transition is attempted."""


def transition_donation_status(
    donation: Donation,
    new_status: str,
    actor_id: int | None = None,
    remarks: str | None = None,
    force: bool = False,
) -> DonationTracking:
    """Enforce valid status transitions and record immutable tracking history."""
    if new_status not in DONATION_STATUSES:
        raise InvalidStatusTransition(f"Unknown status '{new_status}'.")

    current = donation.status
    if current == new_status:
        entry = DonationTracking(
            donation_id=donation.id,
            previous_status=current,
            new_status=new_status,
            updated_by=actor_id,
            remarks=remarks or f"Status confirmed as {new_status}.",
        )
        db.session.add(entry)
        return entry

    if not force and new_status not in ALLOWED_TRANSITIONS.get(current, set()):
        raise InvalidStatusTransition(
            f"Cannot transition donation {donation.reference_code} from '{current}' to '{new_status}'."
        )

    donation.status = new_status
    donation.updated_at = utcnow()
    entry = DonationTracking(
        donation_id=donation.id,
        previous_status=current,
        new_status=new_status,
        updated_by=actor_id,
        remarks=remarks or f"Transitioned from {current} to {new_status}.",
    )
    db.session.add(entry)
    return entry


def expire_overdue_donations() -> int:
    """Mark open donations whose expiry time has passed as Expired."""
    now = utcnow()
    open_statuses = ["Submitted", "Under Review", "Approved", "Available", "Requested"]
    overdue = Donation.query.filter(
        Donation.is_deleted.is_(False),
        Donation.status.in_(open_statuses),
        Donation.expires_at.isnot(None),
        Donation.expires_at < now,
    ).all()
    count = 0
    for donation in overdue:
        transition_donation_status(
            donation,
            "Expired",
            actor_id=None,
            remarks="Automatically marked expired past recommended consumption/collection deadline.",
        )
        count += 1
    if count:
        db.session.commit()
    return count
