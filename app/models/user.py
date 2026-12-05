from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from app.extensions import db, login_manager


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(180), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, index=True)  # donor, receiver, admin, volunteer
    full_name = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(25), nullable=False, index=True)
    language_pref = db.Column(db.String(10), nullable=False, default="en")

    is_active_account = db.Column(db.Boolean, nullable=False, default=True)
    is_email_verified = db.Column(db.Boolean, nullable=False, default=False)
    is_suspended = db.Column(db.Boolean, nullable=False, default=False)
    is_deleted = db.Column(db.Boolean, nullable=False, default=False, index=True)
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)

    last_login_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    deleted_at = db.Column(db.DateTime, nullable=True)

    donor_profile = db.relationship("Donor", back_populates="user", uselist=False, cascade="all, delete-orphan")
    receiver_profile = db.relationship(
        "Receiver",
        back_populates="user",
        foreign_keys="Receiver.user_id",
        uselist=False,
        cascade="all, delete-orphan",
    )
    volunteer_profile = db.relationship("Volunteer", back_populates="user", uselist=False, cascade="all, delete-orphan")
    admin_profile = db.relationship("AdminProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    notification_pref = db.relationship("NotificationPreference", back_populates="user", uselist=False, cascade="all, delete-orphan")

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    @property
    def is_active(self) -> bool:
        return bool(self.is_active_account and not self.is_suspended and not self.is_deleted)

    def has_role(self, *roles: str) -> bool:
        return self.role in roles

    def __repr__(self) -> str:
        return f"<User {self.id} {self.email} ({self.role})>"


@login_manager.user_loader
def load_user(user_id: str):
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    user = db.session.get(User, uid)
    if user and not user.is_deleted:
        return user
    return None


class Donor(db.Model):
    __tablename__ = "donors"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    donor_type = db.Column(db.String(60), nullable=False, default="Individual", index=True)
    business_name = db.Column(db.String(180), nullable=True)
    address = db.Column(db.String(300), nullable=False)
    city = db.Column(db.String(80), nullable=False, default="Mysuru", index=True)
    state = db.Column(db.String(80), nullable=False, default="Karnataka")
    country = db.Column(db.String(80), nullable=False, default="India")
    locality = db.Column(db.String(120), nullable=False, index=True)
    pincode = db.Column(db.String(12), nullable=False)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    is_verified = db.Column(db.Boolean, nullable=False, default=False)
    id_verification_status = db.Column(db.String(30), nullable=False, default="unverified", index=True)
    gov_id_type = db.Column(db.String(50), nullable=True)
    gov_id_masked = db.Column(db.String(40), nullable=True)
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="donor_profile")
    donations = db.relationship("Donation", back_populates="donor", lazy="dynamic")

    @property
    def display_name(self) -> str:
        if self.business_name:
            return f"{self.business_name} ({self.user.full_name})"
        return self.user.full_name if self.user else f"Donor #{self.id}"


class Receiver(db.Model):
    __tablename__ = "receivers"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    organization_name = db.Column(db.String(200), nullable=False, index=True)
    organization_type = db.Column(db.String(80), nullable=False, default="NGO", index=True)
    admin_officer_name = db.Column(db.String(150), nullable=False)
    contact_number = db.Column(db.String(25), nullable=False)
    telephone_number = db.Column(db.String(25), nullable=True)
    full_address = db.Column(db.String(350), nullable=False)
    locality = db.Column(db.String(120), nullable=False, index=True)
    pincode = db.Column(db.String(12), nullable=False)
    city = db.Column(db.String(80), nullable=False, default="Mysuru", index=True)
    state = db.Column(db.String(80), nullable=False, default="Karnataka")
    country = db.Column(db.String(80), nullable=False, default="India")
    people_served = db.Column(db.Integer, nullable=False, default=0)
    description = db.Column(db.Text, nullable=True)
    preferred_categories = db.Column(db.String(200), nullable=True, default="Food,Clothes,Essentials,Celebration")
    registration_doc_path = db.Column(db.String(300), nullable=True)
    logo_path = db.Column(db.String(300), nullable=True)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)

    verification_status = db.Column(db.String(25), nullable=False, default="pending", index=True)  # pending, verified, rejected
    verified_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    verified_at = db.Column(db.DateTime, nullable=True)
    rejection_reason = db.Column(db.String(300), nullable=True)
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="receiver_profile", foreign_keys=[user_id])
    verifier = db.relationship("User", foreign_keys=[verified_by])
    requests = db.relationship("DonationRequest", back_populates="receiver", lazy="dynamic")
    organization = db.relationship("Organization", back_populates="receiver", uselist=False)

    @property
    def is_verified(self) -> bool:
        return self.verification_status == "verified"


class Volunteer(db.Model):
    __tablename__ = "volunteers"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    city = db.Column(db.String(80), nullable=False, default="Mysuru", index=True)
    state = db.Column(db.String(80), nullable=False, default="Karnataka")
    country = db.Column(db.String(80), nullable=False, default="India")
    locality = db.Column(db.String(120), nullable=False, index=True)
    address = db.Column(db.String(300), nullable=True)
    pincode = db.Column(db.String(12), nullable=True)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    availability_status = db.Column(db.String(25), nullable=False, default="available", index=True)  # available, busy, offline
    vehicle_type = db.Column(db.String(60), nullable=True, default="Two-Wheeler")
    service_radius_km = db.Column(db.Float, nullable=False, default=10.0)
    is_verified = db.Column(db.Boolean, nullable=False, default=False)
    total_deliveries = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="volunteer_profile")
    pickups = db.relationship("PickupDetail", back_populates="volunteer", lazy="dynamic")


class PasswordResetToken(db.Model):
    __tablename__ = "password_reset_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = db.Column(db.String(128), unique=True, nullable=False, index=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User")


class EmailVerificationToken(db.Model):
    __tablename__ = "email_verification_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = db.Column(db.String(128), unique=True, nullable=False, index=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User")


class AdminProfile(db.Model):
    __tablename__ = "admins"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    designation = db.Column(db.String(100), nullable=False, default="Platform Administrator")
    department = db.Column(db.String(100), nullable=False, default="Mysuru Operations")
    is_super_admin = db.Column(db.Boolean, nullable=False, default=True)
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)
    notes = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="admin_profile")


class Organization(db.Model):
    __tablename__ = "organizations"

    id = db.Column(db.Integer, primary_key=True)
    receiver_id = db.Column(db.Integer, db.ForeignKey("receivers.id", ondelete="SET NULL"), nullable=True, index=True)
    organization_name = db.Column(db.String(200), nullable=False, index=True)
    organization_type = db.Column(db.String(80), nullable=False, default="Orphanage", index=True)
    contact_person = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(180), nullable=False, index=True)
    phone = db.Column(db.String(30), nullable=False)
    address = db.Column(db.String(350), nullable=False)
    city = db.Column(db.String(80), nullable=False, default="Mysuru", index=True)
    state = db.Column(db.String(80), nullable=False, default="Karnataka")
    locality = db.Column(db.String(120), nullable=False, default="Mysuru", index=True)
    pincode = db.Column(db.String(12), nullable=True)
    beneficiaries_count = db.Column(db.Integer, nullable=False, default=0)
    required_donations = db.Column(db.String(300), nullable=True, default="Food, Clothes, Essentials")
    verification_status = db.Column(db.String(25), nullable=False, default="pending", index=True)  # pending, verified, rejected
    is_demo = db.Column(db.Boolean, nullable=False, default=False, index=True)
    is_deleted = db.Column(db.Boolean, nullable=False, default=False, index=True)
    registration_date = db.Column(db.DateTime, nullable=False, default=utcnow)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    receiver = db.relationship("Receiver", back_populates="organization")
    beneficiaries = db.relationship("Beneficiary", back_populates="organization", cascade="all, delete-orphan")
