import io
import secrets
from app.extensions import db
from app.models.donation import Donation
from app.services.ai_assessment import food_assessment_engine
from app.services.certificate_service import get_or_generate_certificate, CertificateGenerationError
from app.services.qr_service import ensure_qr_for_donation, verify_qr_action
from app.services.upload_service import save_validated_image, UploadValidationError
from werkzeug.datastructures import FileStorage
from tests.conftest import make_test_image_bytes, login_as


def test_qr_verification_prevents_duplicates_and_cert_requires_completion(app, users_fixture):
    with app.app_context():
        d = Donation(
            reference_code="HC-MYS-QR-001",
            donor_id=users_fixture["donor_id"],
            category="Food",
            title="QR Test Pack",
            quantity_value=20,
            quantity_unit="portions",
            estimated_portions=20,
            pickup_address="Gokulam, Mysuru",
            city="Mysuru",
            locality="Gokulam",
            pincode="570002",
            status="Accepted",
            accepted_receiver_id=users_fixture["rx1_id"],
        )
        db.session.add(d)
        db.session.commit()

        # Cannot issue certificate before Completed
        try:
            get_or_generate_certificate(d)
            assert False, "Should not issue certificate before Completed"
        except CertificateGenerationError:
            pass

        qr, raw_token = ensure_qr_for_donation(d)
        db.session.commit()
        assert raw_token is not None

        # Pickup confirm
        res1 = verify_qr_action(raw_token, users_fixture["vol_user_id"], action_type="pickup")
        assert res1["ok"] is True
        # Duplicate pickup blocked
        res_dup = verify_qr_action(raw_token, users_fixture["vol_user_id"], action_type="pickup")
        assert res_dup["ok"] is False

        # Delivery confirm -> Completed
        res2 = verify_qr_action(raw_token, users_fixture["rx1_user_id"], action_type="delivery")
        assert res2["ok"] is True
        assert d.status == "Completed"

        # Certificate generated cleanly
        cert = get_or_generate_certificate(d)
        assert cert.verification_code.startswith("MYS-")


def test_volunteer_accept_decline_and_easy_reference_qr_verify(client, app, users_fixture):
    from datetime import timedelta
    from app.models.donation import PickupDetail
    from app.models.user import utcnow

    with app.app_context():
        d = Donation(
            reference_code="HC-MYS-VOL-999",
            donor_id=users_fixture["donor_id"],
            category="Food",
            title="Volunteer Accept/Decline Test",
            quantity_value=15,
            quantity_unit="portions",
            estimated_portions=15,
            pickup_address="Vijayanagar, Mysuru",
            city="Mysuru",
            locality="Vijayanagar",
            pincode="570017",
            status="Pickup Scheduled",
            accepted_receiver_id=users_fixture["rx1_id"],
        )
        db.session.add(d)
        db.session.flush()
        p = PickupDetail(
            donation_id=d.id,
            receiver_id=users_fixture["rx1_id"],
            scheduled_time=utcnow() + timedelta(hours=1),
            status="scheduled",
        )
        db.session.add(p)
        db.session.commit()
        pickup_id = p.id

    login_as(client, "vol@mysuru.org", "VolPass123!")

    # Volunteer declines open pickup -> hidden from queue
    r_dec_open = client.post(f"/volunteer/pickups/{pickup_id}/decline", follow_redirects=True)
    assert r_dec_open.status_code == 200
    assert b"Volunteer Accept/Decline Test" not in r_dec_open.data

    # Volunteer accepts pickup -> assigned
    r_acc = client.post(f"/volunteer/pickups/{pickup_id}/accept", follow_redirects=False)
    assert r_acc.status_code == 302
    with app.app_context():
        assert db.session.get(PickupDetail, pickup_id).volunteer_id == users_fixture["vol_id"]

    # Volunteer declines assigned pickup -> returned to open pool
    r_dec_assigned = client.post(f"/volunteer/pickups/{pickup_id}/decline", follow_redirects=False)
    assert r_dec_assigned.status_code == 302
    with app.app_context():
        p_obj = db.session.get(PickupDetail, pickup_id)
        assert p_obj.volunteer_id is None
        assert p_obj.status == "scheduled"

    # Re-accept and verify effortlessly using Donation Reference Code HC-MYS-VOL-999!
    client.post(f"/volunteer/pickups/{pickup_id}/accept")
    r_qr = client.post(
        "/volunteer/scan-qr",
        data={"qr_token": "HC-MYS-VOL-999", "action_type": "auto"},
        follow_redirects=True,
    )
    assert r_qr.status_code == 200
    assert b"Pickup confirmed for HC-MYS-VOL-999" in r_qr.data

    # Confirm delivery -> Volunteer Service Certificate PDF unlocked!
    r_del = client.post(f"/volunteer/pickups/{pickup_id}/confirm-delivery", follow_redirects=True)
    assert r_del.status_code == 200
    assert b"Volunteer Service Certificate is ready" in r_del.data

    vol_cert = client.get(f"/volunteer/pickups/{pickup_id}/certificate")
    assert vol_cert.status_code == 200
    assert vol_cert.data.startswith(b"%PDF-")


def test_image_validation_and_ai_honest_baseline(app, tmp_path):
    with app.app_context():
        # Spoofed text file with .png extension must fail validation
        fake = FileStorage(stream=io.BytesIO(b"not an image"), filename="evil.png")
        try:
            save_validated_image(fake)
            assert False, "Spoofed image should be rejected"
        except UploadValidationError:
            pass

        # Real PNG succeeds and runs AI baseline transparently
        real = FileStorage(stream=make_test_image_bytes((40, 170, 75)), filename="salad.png")
        saved = save_validated_image(real, subfolder="donations", public=True)
        ai_res = food_assessment_engine.assess_food_image(saved["abs_path"])
        assert ai_res["classification"] in ("Appears Fresh", "Uncertain", "Visible Spoilage Indicators")
        assert ai_res["analysis_mode"] == "heuristic_untrained"
