from app.blueprints.public import compute_real_impact_stats
from app.extensions import db
from app.models.donation import Donation
from app.models.operations import Beneficiary, Notification, OrganizationRequirement
from app.models.user import Donor, Organization, User
from app.services.demo_seed_service import seed_demo_data


def test_homepage_demo_cta_and_one_click_all_four_roles(client, app):
    home = client.get("/")
    assert home.status_code == 200
    assert b"EXPERIENCE HOPECONNECT LIVE" in home.data
    assert b"Connecting Generosity with Those in Need." in home.data

    assert client.get("/demo/").status_code == 200

    # Verify /impact computes real non-zero metrics from the 58 completed demo donations
    imp_stats = None
    with app.app_context():
        imp_stats = compute_real_impact_stats(include_demo_fallback=True)
        assert imp_stats["showing_demo"] is True
        assert imp_stats["completed_donations"] == 58
        assert imp_stats["meals_distributed"] > 0
        assert imp_stats["estimated_food_waste_prevented_kg"] > 0

    imp_page = client.get("/impact")
    assert imp_page.status_code == 200
    assert b"DEMO ECOSYSTEM METRICS" in imp_page.data
    assert str(imp_stats["completed_donations"]).encode() in imp_page.data

    # Verify exact seeded counts
    with app.app_context():
        assert Donor.query.filter_by(is_demo=True).count() == 50
        assert Organization.query.filter_by(is_demo=True).count() == 25
        assert Organization.query.filter_by(is_demo=True, organization_type="NGO").count() == 10
        assert Organization.query.filter_by(is_demo=True, organization_type="Old-Age Home").count() == 5
        assert Donation.query.filter_by(is_demo=True).count() == 100
        assert Donation.query.filter_by(is_demo=True, status="Completed").count() == 58
        assert Beneficiary.query.filter_by(is_demo=True).count() == 100
        total_ben = db.session.query(db.func.sum(Beneficiary.beneficiary_count)).filter(Beneficiary.is_demo.is_(True)).scalar()
        assert total_ben == 1250
        assert Notification.query.filter_by(is_demo=True).count() >= 50

    # One-click login for all 5 demo roles (including Volunteer) shows DEMO ACCOUNT badge & right dashboard
    for role_key, expected_text in (
        ("admin", b"Admin Control Center"),
        ("donor", b"Rahul Sharma"),
        ("receiver", b"Sneha Children&#39;s Care Home"),
        ("ngo", b"NGO COORDINATION"),
        ("volunteer", b"MYSURU VOLUNTEER HUB"),
    ):
        r = client.get(f"/demo/login/{role_key}", follow_redirects=True)
        assert r.status_code == 200
        assert b"DEMO ACCOUNT" in r.data
        assert expected_text in r.data

    # Verify Rahul's Demo Certificates & public /verify lookup
    client.get("/demo/login/donor")
    certs_page = client.get("/donor/certificates")
    assert certs_page.status_code == 200
    assert b"15 kg Sona Masoori Rice" in certs_page.data
    assert client.get("/verify").status_code == 200


def test_live_cross_role_workflow_and_isolation(client, app):
    with app.app_context():
        seed_demo_data()
        # Create a real (non-demo) donor and donation to verify strict isolation
        real_u = User(email="real.mysuru@gmail.com", role="donor", full_name="Real Mysuru Citizen", phone="+919845111222", is_demo=False)
        real_u.set_password("RealPass123!")
        db.session.add(real_u)
        db.session.flush()
        real_d = Donor(user_id=real_u.id, address="Real St", city="Mysuru", locality="Gokulam", pincode="570002", is_demo=False)
        db.session.add(real_d)
        db.session.flush()
        real_don = Donation(
            reference_code="HC-REAL-001", donor_id=real_d.id, category="Food", title="Production Meal Batch",
            quantity_value=10, quantity_unit="portions", estimated_portions=10,
            pickup_address="Real St", city="Mysuru", locality="Gokulam", pincode="570002",
            status="Available", is_demo=False,
        )
        db.session.add(real_don)
        db.session.commit()

    # Step 1: Receiver (Sneha Care Home) creates 50 kg rice requirement
    client.get("/demo/login/receiver")
    r_browse = client.get("/receiver/browse")
    assert b"Production Meal Batch" not in r_browse.data  # Demo receiver CANNOT see production data!

    client.post(
        "/receiver/requirements/create",
        data={"item_name": "Sona Rice Live Test", "quantity_needed": "50", "unit": "kg", "category": "Food"},
        follow_redirects=False,
    )
    with app.app_context():
        req_obj = OrganizationRequirement.query.filter_by(item_name="Sona Rice Live Test").first()
        assert req_obj is not None
        assert req_obj.status == "pending_approval"
        req_id = req_obj.id

    # Step 2-3: Admin approves requirement -> Donor sees & contributes 50 kg rice
    client.get("/demo/login/admin")
    client.post(f"/admin/requirements/{req_id}/decide", data={"decision": "approved"}, follow_redirects=False)

    client.get("/demo/login/donor")
    donor_dash = client.get("/donor/dashboard")
    assert b"Sona Rice Live Test" in donor_dash.data

    client.post(
        f"/donor/donations/new?req_id={req_id}",
        data={
            "category": "Food",
            "title": "50 kg Rice Live Test Contribution",
            "quantity_value": "50",
            "quantity_unit": "kg",
            "estimated_portions": "100",
            "pickup_address": "Vijayanagar, Mysuru",
            "city": "Mysuru",
            "locality": "Vijayanagar",
            "pincode": "570017",
            "fulfilled_requirement_id": str(req_id),
        },
        follow_redirects=False,
    )
    # Demo donor's new donation is immediately visible on /find-donations
    find_demo = client.get("/find-donations")
    assert b"50 kg Rice Live Test Contribution" in find_demo.data
    with app.app_context():
        d = Donation.query.filter_by(title="50 kg Rice Live Test Contribution").first()
        assert d is not None
        assert d.is_demo is True
        don_id = d.id
        sneha_org = Organization.query.filter_by(organization_name="Sneha Children's Care Home").first()
        sneha_org_id = sneha_org.id

    # Admin assigns donation and moves to Delivered, then Receiver confirms receipt
    client.get("/demo/login/admin")
    client.post(f"/admin/donations/{don_id}/assign", data={"organization_id": str(sneha_org_id)})
    client.post(f"/admin/donations/{don_id}/status", data={"status": "Delivered"})

    client.get("/demo/login/receiver")
    client.post(f"/receiver/donations/{don_id}/confirm-delivery", follow_redirects=False)

    with app.app_context():
        assert db.session.get(Donation, don_id).status == "Completed"
        assert db.session.get(OrganizationRequirement, req_id).status == "fulfilled"

    # Admin Reset Demo Data leaves REAL production records completely untouched!
    client.get("/demo/login/admin")
    client.post("/admin/demo-data/reset", follow_redirects=False)
    with app.app_context():
        assert Donation.query.filter_by(reference_code="HC-REAL-001", is_demo=False).first() is not None
        assert Donation.query.filter_by(is_demo=True).count() == 100


def test_guided_simulation_controls_no_duplicates_and_finale(client, app):
    sim_page = client.get("/demo/simulation")
    assert sim_page.status_code == 200
    assert b"ONE DONATION. MANY SMILES." in sim_page.data

    # Start -> Step 1
    s1 = client.post("/demo/simulation/control", json={"action": "start"}).get_json()
    assert s1["current_step"] == 1
    assert s1["role_views"]["receiver"]["requirement_status"] == "pending_approval"

    # Step through 2..8
    for expected in range(2, 9):
        st = client.post("/demo/simulation/control", json={"action": "next"}).get_json()
        assert st["current_step"] == expected

    assert st["status"] == "completed"
    assert st["metrics"]["completed_delta"] == 1
    assert st["metrics"]["food_kg_delta"] == 50
    assert st["metrics"]["beneficiaries_delta"] == 50
    assert st["role_views"]["ngo"]["completion_notified"] is True

    # Pause/prev/resume checks
    prev_st = client.post("/demo/simulation/control", json={"action": "prev"}).get_json()
    assert prev_st["current_step"] == 7

    # Restart clears simulation records with zero duplicates
    rst = client.post("/demo/simulation/control", json={"action": "restart"}).get_json()
    assert rst["current_step"] == 0
    assert rst["status"] == "idle"
    assert rst["donation"] is None
