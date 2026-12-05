from app.extensions import db
from app.models.donation import Donation
from app.models.operations import Locality
from app.services.matching_service import find_nearby_donations, find_matching_receivers, haversine_km


def test_mysuru_localities_seeded(app):
    with app.app_context():
        names = {l.name for l in Locality.query.filter_by(city="Mysuru").all()}
        for expected in ("Vijayanagar", "Kuvempunagar", "Saraswathipuram", "Gokulam", "Hebbal", "Bogadi", "Yadavagiri"):
            assert expected in names


def test_distance_and_receiver_matching(app, users_fixture):
    with app.app_context():
        dist = haversine_km(12.3324, 76.6152, 12.3264, 76.6255)
        assert dist is not None and 0.5 < dist < 3.0

        d = Donation(
            reference_code="HC-MYS-TEST-001",
            donor_id=users_fixture["donor_id"],
            category="Food",
            title="Test Catering Surplus",
            quantity_value=50,
            quantity_unit="portions",
            estimated_portions=50,
            pickup_address="Vijayanagar, Mysuru",
            city="Mysuru",
            locality="Vijayanagar",
            pincode="570017",
            latitude=12.3324,
            longitude=76.6152,
            status="Available",
        )
        db.session.add(d)
        db.session.commit()

        nearby = find_nearby_donations(city="Mysuru", user_lat=12.3324, user_lng=76.6152, radius_km=3.0)
        assert len(nearby) == 1
        assert nearby[0]["donation"].id == d.id

        ranked = find_matching_receivers(d)
        assert len(ranked) == 2
        # Gokulam (rx1) is much closer to Vijayanagar than Kuvempunagar (rx2)
        assert ranked[0]["receiver"].id == users_fixture["rx1_id"]
