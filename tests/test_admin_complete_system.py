from app.blueprints.public import compute_real_impact_stats
from app.models.donation import Donation, DonationRequest
from app.models.operations import Beneficiary
from app.models.user import Donor, Organization, Receiver, User
from app.services.demo_seed_service import clear_demo_data, ensure_demo_admin, seed_demo_data


def test_dedicated_admin_login_and_rbac(client, app, users_fixture):
    with app.app_context():
        ensure_demo_admin()

    # Admin login page renders
    assert client.get("/admin/login").status_code == 200

    # Non-admin user blocked at /admin/login
    bad = client.post("/admin/login", data={"email": "donor@mysuru.org", "password": "DonorPass123!"}, follow_redirects=True)
    assert bad.status_code == 200
    assert b"Invalid administrator credentials" in bad.data

    # Demo admin login succeeds
    ok = client.post("/admin/login", data={"email": "admin@hopeconnect.in", "password": "Admin@123"}, follow_redirects=False)
    assert ok.status_code == 302
    assert "/admin/dashboard" in ok.location
    assert client.get("/admin/dashboard").status_code == 200


def test_demo_data_seed_counts_public_isolation_and_purge(client, app):
    with app.app_context():
        res = seed_demo_data()
        assert res["donors"] == 50
        assert Donor.query.filter_by(is_demo=True).count() == 50
        assert Organization.query.filter_by(is_demo=True).count() == 25
        assert Organization.query.filter_by(is_demo=True, organization_type="Old-Age Home").count() == 5
        assert Organization.query.filter_by(is_demo=True, organization_type="NGO").count() == 10
        assert Receiver.query.filter_by(is_demo=True).count() == 5
        assert Donation.query.filter_by(is_demo=True).count() == 100
        assert Donation.query.filter_by(is_demo=True, status="Completed").count() == 58
        assert DonationRequest.query.filter_by(is_demo=True, status="pending").count() == 12

        # Demo records must NEVER inflate public verified real partner stats
        pub_stats = compute_real_impact_stats()
        assert pub_stats["verified_organizations"] == 0
        assert pub_stats["total_donations"] == 0

    # Log in as demo admin and verify all 15 sidebar endpoints render cleanly
    client.post("/admin/login", data={"email": "admin@hopeconnect.in", "password": "Admin@123"})
    for route in (
        "/admin/dashboard",
        "/admin/donors",
        "/admin/organizations",
        "/admin/receivers",
        "/admin/donations",
        "/admin/donations/food",
        "/admin/donations/clothes",
        "/admin/donations/celebration",
        "/admin/requests",
        "/admin/beneficiaries",
        "/admin/reports",
        "/admin/notifications",
        "/admin/profile",
        "/admin/settings",
        "/api/admin/live-feed",
    ):
        assert client.get(route).status_code == 200, f"Route failed: {route}"

    # Verify purge removes all demo rows cleanly
    with app.app_context():
        clear_demo_data(keep_demo_admin=True)
        assert Donor.query.filter_by(is_demo=True).count() == 0
        assert Organization.query.filter_by(is_demo=True).count() == 0
        assert Donation.query.filter_by(is_demo=True).count() == 0
        assert User.query.filter_by(email="admin@hopeconnect.in").first() is not None


def test_admin_crud_donors_orgs_beneficiaries_assign_and_reports(client, app):
    with app.app_context():
        seed_demo_data()

    client.post("/admin/login", data={"email": "admin@hopeconnect.in", "password": "Admin@123"})

    # 1. Create donor via Admin
    r_don = client.post(
        "/admin/donors/create",
        data={
            "full_name": "Siddharth Hegde",
            "donor_type": "Hotel",
            "email": "siddharth@mysuru.org",
            "phone": "9880011223",
            "address": "KR Circle, Mysuru",
            "city": "Mysuru",
            "locality": "Lakshmipuram",
            "pincode": "570004",
            "id_verification_status": "verified",
        },
        follow_redirects=False,
    )
    assert r_don.status_code == 302
    with app.app_context():
        new_donor = Donor.query.join(User).filter(User.email == "siddharth@mysuru.org").first()
        assert new_donor is not None
        assert new_donor.id_verification_status == "verified"

    # 2. Create organization via Admin
    r_org = client.post(
        "/admin/organizations/create",
        data={
            "organization_name": "Mysuru Seva Ashram",
            "organization_type": "Orphanage",
            "contact_person": "Geetha Rao",
            "email": "seva@mysuru.org",
            "phone": "9880044556",
            "address": "Bogadi 2nd Stage",
            "city": "Mysuru",
            "locality": "Bogadi",
            "beneficiaries_count": "40",
            "required_donations": "Food, Clothes",
        },
        follow_redirects=False,
    )
    assert r_org.status_code == 302
    with app.app_context():
        org = Organization.query.filter_by(organization_name="Mysuru Seva Ashram").first()
        assert org is not None
        donation = Donation.query.filter_by(status="Pending").first()
        org_id = org.id
        don_id = donation.id

    # 3. Assign donation to organization & update status
    r_assign = client.post(f"/admin/donations/{don_id}/assign", data={"organization_id": str(org_id)}, follow_redirects=False)
    assert r_assign.status_code == 302
    with app.app_context():
        d = app.extensions["sqlalchemy"].session.get(Donation, don_id)
        assert d.assigned_organization_id == org_id
        assert d.status == "Assigned"

    # 4. Beneficiary CRUD
    r_ben = client.post(
        "/admin/beneficiaries",
        data={
            "action": "create",
            "full_name": "Bogadi Children Group",
            "category": "Orphanage Resident",
            "age_group": "Child",
            "beneficiary_count": "25",
            "support_received": "Daily Lunch",
            "organization_id": str(org_id),
            "locality": "Bogadi",
            "city": "Mysuru",
        },
        follow_redirects=False,
    )
    assert r_ben.status_code == 302
    with app.app_context():
        assert Beneficiary.query.filter_by(full_name="Bogadi Children Group").first() is not None

    # 5. CSV and PDF report downloads for all 6 report types
    for rtype in ("donors", "organizations", "monthly_donations", "food_distribution", "beneficiaries", "pending_donations"):
        csv_r = client.get(f"/admin/reports/download/{rtype}/csv")
        assert csv_r.status_code == 200
        assert len(csv_r.data) > 10

        pdf_r = client.get(f"/admin/reports/download/{rtype}/pdf")
        assert pdf_r.status_code == 200
        assert pdf_r.data.startswith(b"%PDF-")
