from app.extensions import db
from app.models.user import utcnow


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(180), nullable=False)
    message = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(50), nullable=False, default="donation")
    link_url = db.Column(db.String(300), nullable=True)
    channel = db.Column(db.String(30), nullable=False, default="in_app")
    delivery_status = db.Column(db.String(30), nullable=False, default="sent")
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)
    read_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    user = db.relationship("User", foreign_keys=[user_id])


class NotificationPreference(db.Model):
    __tablename__ = "notification_preferences"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    in_app_enabled = db.Column(db.Boolean, nullable=False, default=True)
    email_enabled = db.Column(db.Boolean, nullable=False, default=True)
    sms_enabled = db.Column(db.Boolean, nullable=False, default=False)
    whatsapp_enabled = db.Column(db.Boolean, nullable=False, default=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="notification_pref")


class Complaint(db.Model):
    __tablename__ = "complaints"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    donation_id = db.Column(db.Integer, db.ForeignKey("donations.id", ondelete="SET NULL"), nullable=True, index=True)
    subject = db.Column(db.String(180), nullable=False)
    category = db.Column(db.String(60), nullable=False, default="General")
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(30), nullable=False, default="open", index=True)  # open, in_progress, resolved, closed
    admin_response = db.Column(db.Text, nullable=True)
    responded_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    responded_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", foreign_keys=[user_id])
    responder = db.relationship("User", foreign_keys=[responded_by])
    donation = db.relationship("Donation", foreign_keys=[donation_id])


class Review(db.Model):
    __tablename__ = "reviews"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    donation_id = db.Column(db.Integer, db.ForeignKey("donations.id", ondelete="SET NULL"), nullable=True, index=True)
    rating = db.Column(db.Integer, nullable=False, default=5)
    comment = db.Column(db.Text, nullable=False)
    role_label = db.Column(db.String(40), nullable=False, default="Donor")
    is_approved_testimonial = db.Column(db.Boolean, nullable=False, default=False, index=True)
    approved_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", foreign_keys=[user_id])
    donation = db.relationship("Donation", foreign_keys=[donation_id])
    approver = db.relationship("User", foreign_keys=[approved_by])


class Certificate(db.Model):
    __tablename__ = "certificates"

    id = db.Column(db.Integer, primary_key=True)
    donation_id = db.Column(db.Integer, db.ForeignKey("donations.id", ondelete="CASCADE"), unique=True, nullable=False)
    donor_id = db.Column(db.Integer, db.ForeignKey("donors.id"), nullable=False, index=True)
    receiver_id = db.Column(db.Integer, db.ForeignKey("receivers.id"), nullable=True, index=True)
    certificate_number = db.Column(db.String(64), unique=True, nullable=False, index=True)
    verification_code = db.Column(db.String(64), unique=True, nullable=False, index=True)
    pdf_path = db.Column(db.String(300), nullable=False)
    issued_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    donation = db.relationship("Donation", back_populates="certificate")
    donor = db.relationship("Donor", foreign_keys=[donor_id])
    receiver = db.relationship("Receiver", foreign_keys=[receiver_id])


class QRVerification(db.Model):
    __tablename__ = "qr_verifications"

    id = db.Column(db.Integer, primary_key=True)
    donation_id = db.Column(db.Integer, db.ForeignKey("donations.id", ondelete="CASCADE"), unique=True, nullable=False)
    token_hash = db.Column(db.String(128), unique=True, nullable=False, index=True)
    token_preview = db.Column(db.String(24), nullable=False)
    qr_image_path = db.Column(db.String(300), nullable=False)
    pickup_verified_at = db.Column(db.DateTime, nullable=True)
    pickup_verified_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    delivery_verified_at = db.Column(db.DateTime, nullable=True)
    delivery_verified_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    is_used = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    donation = db.relationship("Donation", back_populates="qr_verification")


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action = db.Column(db.String(100), nullable=False, index=True)
    target_type = db.Column(db.String(60), nullable=False)
    target_id = db.Column(db.String(60), nullable=True)
    details_json = db.Column(db.Text, nullable=True)
    ip_address = db.Column(db.String(64), nullable=True)
    user_agent = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    actor = db.relationship("User", foreign_keys=[actor_id])


class Locality(db.Model):
    __tablename__ = "localities"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, index=True)
    city = db.Column(db.String(80), nullable=False, default="Mysuru", index=True)
    state = db.Column(db.String(80), nullable=False, default="Karnataka")
    country = db.Column(db.String(80), nullable=False, default="India")
    pincode = db.Column(db.String(12), nullable=True)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.UniqueConstraint("name", "city", name="uq_locality_city"),
    )


class SystemSetting(db.Model):
    __tablename__ = "system_settings"

    id = db.Column(db.Integer, primary_key=True)
    setting_key = db.Column(db.String(80), unique=True, nullable=False, index=True)
    setting_value = db.Column(db.String(255), nullable=False)
    description = db.Column(db.String(255), nullable=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class Beneficiary(db.Model):
    __tablename__ = "beneficiaries"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    donation_id = db.Column(db.Integer, db.ForeignKey("donations.id", ondelete="SET NULL"), nullable=True, index=True)
    full_name = db.Column(db.String(160), nullable=False)
    age_group = db.Column(db.String(40), nullable=False, default="Child")
    category = db.Column(db.String(80), nullable=False, default="Orphanage Resident")
    support_received = db.Column(db.String(160), nullable=False, default="Nutritious Meals")
    beneficiary_count = db.Column(db.Integer, nullable=False, default=1)
    locality = db.Column(db.String(120), nullable=False, default="Mysuru")
    city = db.Column(db.String(80), nullable=False, default="Mysuru")
    assistance_date = db.Column(db.DateTime, nullable=False, default=utcnow)
    notes = db.Column(db.String(300), nullable=True)
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    organization = db.relationship("Organization", back_populates="beneficiaries")
    donation = db.relationship("Donation", foreign_keys=[donation_id])


class OrganizationRequirement(db.Model):
    __tablename__ = "organization_requirements"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    receiver_id = db.Column(db.Integer, db.ForeignKey("receivers.id", ondelete="CASCADE"), nullable=True, index=True)
    item_name = db.Column(db.String(160), nullable=False)
    category = db.Column(db.String(40), nullable=False, default="Food")
    quantity_needed = db.Column(db.Float, nullable=False, default=10.0)
    unit = db.Column(db.String(40), nullable=False, default="kg")
    urgency = db.Column(db.String(30), nullable=False, default="Normal")
    notes = db.Column(db.String(300), nullable=True)
    status = db.Column(db.String(30), nullable=False, default="pending_approval", index=True)  # pending_approval, approved, fulfilled, rejected
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)
    approved_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    organization = db.relationship("Organization", foreign_keys=[organization_id])
    receiver = db.relationship("Receiver", foreign_keys=[receiver_id])


class SimulationRun(db.Model):
    __tablename__ = "simulation_runs"

    id = db.Column(db.Integer, primary_key=True)
    session_key = db.Column(db.String(64), unique=True, nullable=False, index=True)
    current_step = db.Column(db.Integer, nullable=False, default=0)
    status = db.Column(db.String(20), nullable=False, default="idle")  # idle, running, paused, completed
    requirement_id = db.Column(db.Integer, nullable=True)
    donation_id = db.Column(db.Integer, nullable=True)
    request_id = db.Column(db.Integer, nullable=True)
    beneficiary_id = db.Column(db.Integer, nullable=True)
    events_json = db.Column(db.Text, nullable=False, default="[]")
    notifications_json = db.Column(db.Text, nullable=False, default="[]")
    metrics_json = db.Column(db.Text, nullable=False, default="{}")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)
