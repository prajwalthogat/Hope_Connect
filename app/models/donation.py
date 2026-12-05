from app.extensions import db
from app.models.user import utcnow


class Donation(db.Model):
    __tablename__ = "donations"

    id = db.Column(db.Integer, primary_key=True)
    reference_code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    donor_id = db.Column(db.Integer, db.ForeignKey("donors.id", ondelete="CASCADE"), nullable=False, index=True)

    # Food, Clothes, Essentials, Celebration
    category = db.Column(db.String(30), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)

    quantity_value = db.Column(db.Float, nullable=False, default=1.0)
    quantity_unit = db.Column(db.String(40), nullable=False, default="portions")
    estimated_portions = db.Column(db.Integer, nullable=False, default=0)

    # Food-specific fields
    food_category = db.Column(db.String(80), nullable=True)
    dietary_type = db.Column(db.String(30), nullable=True)  # Veg, Non-Veg, Vegan, Mixed
    prepared_at = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True, index=True)
    storage_conditions = db.Column(db.String(160), nullable=True)
    storage_temperature = db.Column(db.String(60), nullable=True)

    # Clothes & Essentials fields
    clothing_type = db.Column(db.String(80), nullable=True)
    clothing_size = db.Column(db.String(50), nullable=True)
    item_condition = db.Column(db.String(60), nullable=True)

    # Celebration fields
    event_name = db.Column(db.String(160), nullable=True)
    event_type = db.Column(db.String(80), nullable=True)

    # Location fields (private full address is never shown publicly)
    pickup_address = db.Column(db.String(350), nullable=False)
    city = db.Column(db.String(80), nullable=False, default="Mysuru", index=True)
    state = db.Column(db.String(80), nullable=False, default="Karnataka")
    country = db.Column(db.String(80), nullable=False, default="India")
    locality = db.Column(db.String(120), nullable=False, index=True)
    pincode = db.Column(db.String(12), nullable=False)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)

    # Lifecycle status
    status = db.Column(db.String(30), nullable=False, default="Submitted", index=True)
    ai_assessment_status = db.Column(db.String(40), nullable=True, default="Not Applicable")
    admin_remarks = db.Column(db.String(300), nullable=True)

    accepted_receiver_id = db.Column(db.Integer, db.ForeignKey("receivers.id"), nullable=True, index=True)
    assigned_organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id"), nullable=True, index=True)
    fulfilled_requirement_id = db.Column(db.Integer, db.ForeignKey("organization_requirements.id"), nullable=True, index=True)
    version = db.Column(db.Integer, nullable=False, default=1)

    is_deleted = db.Column(db.Boolean, nullable=False, default=False, index=True)
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)
    deleted_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    donor = db.relationship("Donor", back_populates="donations")
    accepted_receiver = db.relationship("Receiver", foreign_keys=[accepted_receiver_id])
    assigned_organization = db.relationship("Organization", foreign_keys=[assigned_organization_id])
    images = db.relationship("DonationImage", back_populates="donation", cascade="all, delete-orphan")
    requests = db.relationship("DonationRequest", back_populates="donation", cascade="all, delete-orphan")
    tracking_history = db.relationship(
        "DonationTracking",
        back_populates="donation",
        order_by="DonationTracking.created_at.asc()",
        cascade="all, delete-orphan",
    )
    food_assessments = db.relationship("FoodAssessment", back_populates="donation", cascade="all, delete-orphan")
    pickup_detail = db.relationship("PickupDetail", back_populates="donation", uselist=False, cascade="all, delete-orphan")
    qr_verification = db.relationship("QRVerification", back_populates="donation", uselist=False, cascade="all, delete-orphan")
    certificate = db.relationship("Certificate", back_populates="donation", uselist=False, cascade="all, delete-orphan")

    @property
    def primary_image_url(self) -> str | None:
        for img in self.images:
            if img.is_primary:
                return img.file_path
        return self.images[0].file_path if self.images else None


class DonationImage(db.Model):
    __tablename__ = "donation_images"

    id = db.Column(db.Integer, primary_key=True)
    donation_id = db.Column(db.Integer, db.ForeignKey("donations.id", ondelete="CASCADE"), nullable=False, index=True)
    file_path = db.Column(db.String(300), nullable=False)
    original_filename = db.Column(db.String(200), nullable=True)
    mime_type = db.Column(db.String(80), nullable=True)
    file_size = db.Column(db.Integer, nullable=True)
    is_primary = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    donation = db.relationship("Donation", back_populates="images")


class DonationRequest(db.Model):
    __tablename__ = "donation_requests"

    id = db.Column(db.Integer, primary_key=True)
    donation_id = db.Column(db.Integer, db.ForeignKey("donations.id", ondelete="CASCADE"), nullable=False, index=True)
    receiver_id = db.Column(db.Integer, db.ForeignKey("receivers.id", ondelete="CASCADE"), nullable=True, index=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    status = db.Column(db.String(30), nullable=False, default="pending", index=True)  # pending, accepted, rejected, cancelled
    requested_portions = db.Column(db.Integer, nullable=True)
    message = db.Column(db.String(400), nullable=True)
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)
    reviewed_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint("donation_id", "receiver_id", name="uq_donation_receiver_request"),
    )

    donation = db.relationship("Donation", back_populates="requests")
    receiver = db.relationship("Receiver", back_populates="requests")
    organization = db.relationship("Organization", foreign_keys=[organization_id])
    reviewer = db.relationship("User", foreign_keys=[reviewed_by])


class DonationTracking(db.Model):
    __tablename__ = "donation_tracking"

    id = db.Column(db.Integer, primary_key=True)
    donation_id = db.Column(db.Integer, db.ForeignKey("donations.id", ondelete="CASCADE"), nullable=False, index=True)
    previous_status = db.Column(db.String(30), nullable=True)
    new_status = db.Column(db.String(30), nullable=False)
    updated_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    remarks = db.Column(db.String(400), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    donation = db.relationship("Donation", back_populates="tracking_history")
    actor = db.relationship("User", foreign_keys=[updated_by])


class FoodAssessment(db.Model):
    __tablename__ = "food_assessments"

    id = db.Column(db.Integer, primary_key=True)
    donation_id = db.Column(db.Integer, db.ForeignKey("donations.id", ondelete="CASCADE"), nullable=False, index=True)
    image_path = db.Column(db.String(300), nullable=False)
    classification = db.Column(db.String(60), nullable=False)  # Appears Fresh, Uncertain, Visible Spoilage Indicators
    confidence = db.Column(db.Float, nullable=True)
    model_version = db.Column(db.String(80), nullable=False, default="untrained-cv-baseline")
    analysis_mode = db.Column(db.String(50), nullable=False, default="heuristic_untrained")
    notes = db.Column(db.Text, nullable=True)

    admin_reviewed = db.Column(db.Boolean, nullable=False, default=False)
    admin_decision = db.Column(db.String(30), nullable=False, default="pending")  # pending, approved, flagged, rejected
    reviewed_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    donation = db.relationship("Donation", back_populates="food_assessments")
    reviewer = db.relationship("User", foreign_keys=[reviewed_by])


class PickupDetail(db.Model):
    __tablename__ = "pickup_details"

    id = db.Column(db.Integer, primary_key=True)
    donation_id = db.Column(db.Integer, db.ForeignKey("donations.id", ondelete="CASCADE"), unique=True, nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey("receivers.id"), nullable=False, index=True)
    volunteer_id = db.Column(db.Integer, db.ForeignKey("volunteers.id"), nullable=True, index=True)
    scheduled_time = db.Column(db.DateTime, nullable=False)
    pickup_window_end = db.Column(db.DateTime, nullable=True)
    pickup_contact_name = db.Column(db.String(150), nullable=True)
    pickup_contact_phone = db.Column(db.String(25), nullable=True)
    pickup_notes = db.Column(db.String(400), nullable=True)
    status = db.Column(db.String(30), nullable=False, default="scheduled", index=True)  # scheduled, assigned, picked_up, delivered, cancelled
    picked_up_at = db.Column(db.DateTime, nullable=True)
    delivered_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    donation = db.relationship("Donation", back_populates="pickup_detail")
    receiver = db.relationship("Receiver", foreign_keys=[receiver_id])
    volunteer = db.relationship("Volunteer", back_populates="pickups")
