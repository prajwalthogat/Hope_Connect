import io
import pytest
from PIL import Image
from app import create_app
from app.extensions import db
from app.models.operations import NotificationPreference
from app.models.user import User, Donor, Receiver, Volunteer
from app.services.matching_service import seed_mysuru_localities


@pytest.fixture()
def app(tmp_path):
    app = create_app("testing")
    app.config.update(
        INSTANCE_PATH=tmp_path,
        PUBLIC_UPLOAD_FOLDER=tmp_path / "public",
        PRIVATE_UPLOAD_FOLDER=tmp_path / "private",
        QR_FOLDER=tmp_path / "qr",
        CERTIFICATE_FOLDER=tmp_path / "certs",
        LOG_FOLDER=tmp_path / "logs",
    )
    for k in ("PUBLIC_UPLOAD_FOLDER", "PRIVATE_UPLOAD_FOLDER", "QR_FOLDER", "CERTIFICATE_FOLDER", "LOG_FOLDER"):
        app.config[k].mkdir(parents=True, exist_ok=True)

    with app.app_context():
        db.create_all()
        seed_mysuru_localities()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def users_fixture(app):
    with app.app_context():
        admin = User(email="admin@mysuru.org", role="admin", full_name="Mysuru Admin", phone="+919900000001", is_email_verified=True)
        admin.set_password("AdminPass123!")
        db.session.add(admin)

        donor_u = User(email="donor@mysuru.org", role="donor", full_name="Kaveri Catering", phone="+919900000002", is_email_verified=True)
        donor_u.set_password("DonorPass123!")
        db.session.add(donor_u)

        rx1_u = User(email="ngo1@mysuru.org", role="receiver", full_name="Ashraya Officer", phone="+919900000003", is_email_verified=True)
        rx1_u.set_password("ReceiverPass123!")
        db.session.add(rx1_u)

        rx2_u = User(email="ngo2@mysuru.org", role="receiver", full_name="Seva Officer", phone="+919900000004", is_email_verified=True)
        rx2_u.set_password("ReceiverPass123!")
        db.session.add(rx2_u)

        vol_u = User(email="vol@mysuru.org", role="volunteer", full_name="Raghav Volunteer", phone="+919900000005", is_email_verified=True)
        vol_u.set_password("VolPass123!")
        db.session.add(vol_u)
        db.session.flush()

        donor = Donor(
            user_id=donor_u.id, donor_type="Restaurant", business_name="Kaveri Kitchen",
            address="12th Main, Vijayanagar", city="Mysuru", locality="Vijayanagar", pincode="570017",
            latitude=12.3324, longitude=76.6152,
        )
        rx1 = Receiver(
            user_id=rx1_u.id, organization_name="Mysuru Care Home", organization_type="Orphanage",
            admin_officer_name="Ashraya Officer", contact_number="+919900000003",
            full_address="4th Cross, Gokulam", city="Mysuru", locality="Gokulam", pincode="570002",
            people_served=60, description="Supporting children in Mysuru.", verification_status="verified",
            latitude=12.3264, longitude=76.6255,
        )
        rx2 = Receiver(
            user_id=rx2_u.id, organization_name="Chamundi Shelter", organization_type="Shelter",
            admin_officer_name="Seva Officer", contact_number="+919900000004",
            full_address="2nd Stage, Kuvempunagar", city="Mysuru", locality="Kuvempunagar", pincode="570023",
            people_served=45, description="Night shelter in Mysuru.", verification_status="verified",
            latitude=12.2869, longitude=76.6258,
        )
        vol = Volunteer(
            user_id=vol_u.id, city="Mysuru", locality="Vijayanagar", vehicle_type="Two-Wheeler",
            service_radius_km=12.0, latitude=12.3324, longitude=76.6152,
        )
        db.session.add_all([donor, rx1, rx2, vol])
        for u in (admin, donor_u, rx1_u, rx2_u, vol_u):
            db.session.add(NotificationPreference(user_id=u.id))
        db.session.commit()

        return {
            "admin_id": admin.id,
            "donor_user_id": donor_u.id,
            "donor_id": donor.id,
            "rx1_user_id": rx1_u.id,
            "rx1_id": rx1.id,
            "rx2_user_id": rx2_u.id,
            "rx2_id": rx2.id,
            "vol_user_id": vol_u.id,
            "vol_id": vol.id,
        }


def make_test_image_bytes(color=(60, 180, 90)):
    buf = io.BytesIO()
    img = Image.new("RGB", (64, 64), color=color)
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def login_as(client, email, password):
    return client.post("/auth/login", data={"email": email, "password": password}, follow_redirects=False)
