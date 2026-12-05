from datetime import datetime, timedelta
from app.models.donation import Donation
from tests.conftest import login_as, make_test_image_bytes


def test_full_donation_lifecycle_and_duplicate_acceptance_prevention(client, app, users_fixture):
    # 1. Donor creates food donation with image
    login_as(client, "donor@mysuru.org", "DonorPass123!")
    now = datetime.now()
    prep = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    exp = (now + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M")

    resp = client.post(
        "/donor/donations/new",
        data={
            "category": "Food",
            "title": "Mysuru Veg Meals",
            "description": "Freshly prepared rice, sambar and palya.",
            "quantity_value": "40",
            "quantity_unit": "portions",
            "estimated_portions": "40",
            "food_category": "Cooked Meal",
            "dietary_type": "Veg",
            "prepared_at": prep,
            "expires_at": exp,
            "storage_conditions": "Insulated Hot Box",
            "pickup_address": "12th Main, Vijayanagar, Mysuru",
            "city": "Mysuru",
            "locality": "Vijayanagar",
            "pincode": "570017",
            "images": (make_test_image_bytes((215, 145, 65)), "meals.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert resp.status_code == 302

    with app.app_context():
        donation = Donation.query.filter_by(title="Mysuru Veg Meals").first()
        assert donation is not None
        assert donation.status == "Available"
        assert donation.ai_assessment_status == "Appears Fresh"
        donation_id = donation.id

    # Verify newly donated item is IMMEDIATELY visible on /find-donations
    find_resp = client.get("/find-donations")
    assert find_resp.status_code == 200
    assert b"Mysuru Veg Meals" in find_resp.data

    # 2. Admin approves donation -> Available
    client.post("/auth/logout")
    login_as(client, "admin@mysuru.org", "AdminPass123!")
    mod_resp = client.post(
        f"/admin/donations/{donation_id}/moderate",
        data={"action": "approve", "remarks": "Verified prep time and storage."},
        follow_redirects=False,
    )
    assert mod_resp.status_code == 302
    with app.app_context():
        assert Donation.query.get(donation_id).status == "Available"

    # 3. Receiver 1 accepts donation
    client.post("/auth/logout")
    login_as(client, "ngo1@mysuru.org", "ReceiverPass123!")
    acc1 = client.post(f"/receiver/donations/{donation_id}/accept", follow_redirects=False)
    assert acc1.status_code == 302

    with app.app_context():
        d = Donation.query.get(donation_id)
        assert d.status == "Accepted"
        assert d.accepted_receiver_id == users_fixture["rx1_id"]
        assert d.qr_verification is not None

    # 4. Receiver 2 tries to accept the SAME donation -> blocked!
    client.post("/auth/logout")
    login_as(client, "ngo2@mysuru.org", "ReceiverPass123!")
    client.post(f"/receiver/donations/{donation_id}/accept", follow_redirects=True)
    with app.app_context():
        d = Donation.query.get(donation_id)
        assert d.accepted_receiver_id == users_fixture["rx1_id"]

    # 5. Receiver 1 schedules pickup
    client.post("/auth/logout")
    login_as(client, "ngo1@mysuru.org", "ReceiverPass123!")
    sched_time = (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    client.post(
        f"/receiver/donations/{donation_id}/schedule-pickup",
        data={"scheduled_time": sched_time, "volunteer_id": str(users_fixture["vol_id"])},
        follow_redirects=False,
    )
    with app.app_context():
        d = Donation.query.get(donation_id)
        assert d.status == "Pickup Scheduled"
        assert d.pickup_detail is not None

    # 6. Volunteer confirms pickup and delivery -> Completed
    client.post("/auth/logout")
    login_as(client, "vol@mysuru.org", "VolPass123!")
    with app.app_context():
        pickup_id = Donation.query.get(donation_id).pickup_detail.id
    client.post(f"/volunteer/pickups/{pickup_id}/confirm-pickup", follow_redirects=False)
    client.post(f"/volunteer/pickups/{pickup_id}/confirm-delivery", follow_redirects=False)

    with app.app_context():
        d = Donation.query.get(donation_id)
        assert d.status == "Completed"
        assert len(d.tracking_history) >= 5
