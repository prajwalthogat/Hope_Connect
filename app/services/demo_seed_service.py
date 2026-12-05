from datetime import timedelta
from app.extensions import db
from app.models.user import AdminProfile, Donor, Organization, Receiver, User, Volunteer, utcnow
from app.models.donation import Donation, DonationRequest, DonationTracking, PickupDetail
from app.models.operations import (
    AuditLog,
    Beneficiary,
    Certificate,
    Locality,
    Notification,
    NotificationPreference,
    OrganizationRequirement,
    SimulationRun,
)
from app.services.certificate_service import get_or_generate_certificate
from app.services.matching_service import seed_mysuru_localities
from app.services.qr_service import ensure_qr_for_donation

MYSURU_REGION_CITIES = [
    ("Vijayanagar", "Mysuru", "570017", 12.3324, 76.6152),
    ("Kuvempunagar", "Mysuru", "570023", 12.2869, 76.6258),
    ("Saraswathipuram", "Mysuru", "570009", 12.3016, 76.6331),
    ("Gokulam", "Mysuru", "570002", 12.3264, 76.6255),
    ("Hebbal", "Mysuru", "570016", 12.3532, 76.6126),
    ("Mandya Town", "Mandya", "571401", 12.5218, 76.8951),
    ("Srirangapatna", "Srirangapatna", "571438", 12.4237, 76.6829),
    ("Nanjangud Town", "Nanjangud", "571301", 12.1200, 76.6800),
    ("Hunsur Town", "Hunsur", "571105", 12.3059, 76.2886),
    ("T. Narasipura", "T. Narasipura", "571124", 12.2124, 76.9016),
    ("Bannur", "Bannur", "571101", 12.3333, 76.8588),
]

PRIMARY_DEMO_DONORS = [
    ("Rahul Sharma", "rahul@demo.hopeconnect.in", "Individual", "Vijayanagar", "Mysuru", "570017"),
    ("Priya Ramesh", "priya@demo.hopeconnect.in", "Restaurant", "Saraswathipuram", "Mysuru", "570009"),
    ("Arjun Kumar", "arjun@demo.hopeconnect.in", "Hotel", "Gokulam", "Mysuru", "570002"),
    ("Sneha Gowda", "sneha@demo.hopeconnect.in", "Individual", "Kuvempunagar", "Mysuru", "570023"),
    ("Kiran Raj", "kiran@demo.hopeconnect.in", "Marriage Hall", "Bannimantap", "Mysuru", "570015"),
    ("Ananya Shetty", "ananya@demo.hopeconnect.in", "Supermarket", "Jayalakshmipuram", "Mysuru", "570012"),
    ("Manjunath S", "manjunath@demo.hopeconnect.in", "Event Organizer", "Nazarbad", "Mysuru", "570010"),
    ("Kavya Rao", "kavya@demo.hopeconnect.in", "Individual", "Siddhartha Layout", "Mysuru", "570011"),
    ("Rakesh Kumar", "rakesh@demo.hopeconnect.in", "Grocery Store", "Mandya Town", "Mandya", "571401"),
    ("Deepika H", "deepika@demo.hopeconnect.in", "Individual", "Nanjangud Town", "Nanjangud", "571301"),
]

EXTRA_INDIAN_FIRST = [
    "Vikram", "Nandini", "Suresh", "Divya", "Harish", "Pooja", "Karthik", "Aishwarya", "Rohan", "Meghana",
    "Praveen", "Shruti", "Nikhil", "Lakshmi", "Darshan", "Swathi", "Aditya", "Bhavana", "Chetan", "Ramya",
    "Ganesh", "Pallavi", "Mahesh", "Tejaswini", "Santhosh", "Varsha", "Pavan", "Sindhu", "Raghu", "Keerthi",
    "Vinay", "Anusha", "Srinivas", "Chaitra", "Uday", "Sahana", "Ashwin", "Bhoomika", "Naveen", "Hamsa",
]
EXTRA_INDIAN_LAST = ["Urs", "Hegde", "Babu", "Nayak", "Murthy", "Gowda", "Kulkarni", "Joshi", "Bhat", "Desai"]
DONOR_TYPES = ["Individual", "Restaurant", "Hotel", "Supermarket", "Grocery Store", "Marriage Hall", "Event Organizer", "Corporate Organization"]

# 25 Demo Organizations: 10 Orphanages/Care Homes, 10 NGOs, 5 Old-Age Homes
DEMO_ORGANIZATIONS_SPEC = [
    # Featured Receiver / Orphanage Demo Login Accounts
    ("Sneha Children's Care Home", "Orphanage", "sneha.orphanage@demo.hopeconnect.in", "Lakshmi Devi (Demo)", "Mysuru", "Vijayanagar", "570017", 50, "Rice, Wheat, Cooking Oil, Clothes, Grocery Kits", True),
    ("Karunamayi Children's Home", "Orphanage", "karunamayi@demo.hopeconnect.in", "Savitha Rao (Demo)", "Mysuru", "Kuvempunagar", "570023", 45, "Rice, Vegetables, School Supplies, Clothing", True),
    ("Jeevitha Children's Home", "Orphanage", "jeevitha@demo.hopeconnect.in", "Mahesh Gowda (Demo)", "Mandya", "Mandya Town", "571401", 40, "Food, Clothes, Essentials", True),
    # Featured NGO Demo Login Accounts (2 of the 10 NGOs)
    ("Helping Hands Foundation", "NGO", "helpinghands@demo.hopeconnect.in", "Srinivas P (Demo)", "Mysuru", "Saraswathipuram", "570009", 120, "Food, Essentials, Volunteers", True),
    ("Hope for All Foundation", "NGO", "hopeforall@demo.hopeconnect.in", "Rekha S (Demo)", "Mysuru", "Gokulam", "570002", 95, "Food, Clothes, Celebration", True),
    # Remaining 7 Orphanages / Care Homes (total 10 Orphanages)
    ("Shishu Mandir Demo Home", "Orphanage", "demo.org6@demo.hopeconnect.in", "Padma Kumari (Demo)", "Mysuru", "Hebbal", "570016", 55, "Food, Clothes", False),
    ("Spoorthi Special Children Home", "Orphanage", "demo.org7@demo.hopeconnect.in", "Naveen Raj (Demo)", "Mysuru", "Bogadi", "570026", 36, "Food, Essentials", False),
    ("Vatsalya Balashrama", "Orphanage", "demo.org8@demo.hopeconnect.in", "Geetha M (Demo)", "Mysuru", "Siddhartha Layout", "570011", 50, "Food, Books", False),
    ("Nanjundeshwara Bala Mandir", "Orphanage", "demo.org9@demo.hopeconnect.in", "Raghavendra N (Demo)", "Nanjangud", "Nanjangud Town", "571301", 38, "Food, Clothes", False),
    ("Cauvery Children's Shelter", "Orphanage", "demo.org10@demo.hopeconnect.in", "Anitha K (Demo)", "Srirangapatna", "Srirangapatna", "571438", 42, "Food, Essentials", False),
    ("Hunsur Balakuteera Demo", "Orphanage", "demo.org11@demo.hopeconnect.in", "Prakash H (Demo)", "Hunsur", "Hunsur Town", "571105", 34, "Food, Clothes", False),
    ("Bannur Vidya Nilaya Demo", "Orphanage", "demo.org12@demo.hopeconnect.in", "Meenakshi B (Demo)", "Bannur", "Bannur", "571101", 30, "Food, School Kits", False),
    # Remaining 8 NGOs (total 10 NGOs)
    ("Sri Ramakrishna Seva Samiti (Demo)", "NGO", "demo.org13@demo.hopeconnect.in", "Swami Anand (Demo)", "Mysuru", "Yadavagiri", "570020", 85, "Food, Essentials", False),
    ("Asha Kirana Charitable NGO (Demo)", "NGO", "demo.org14@demo.hopeconnect.in", "Kiran Mai (Demo)", "Mysuru", "Hebbal", "570016", 65, "Food, Clothes", False),
    ("Mysuru Anna Daana Trust (Demo)", "NGO", "demo.org15@demo.hopeconnect.in", "Subramanya S (Demo)", "Mysuru", "Nazarbad", "570010", 90, "Cooked Meals, Dry Rations", False),
    ("Chamundi Seva Foundation (Demo)", "NGO", "demo.org16@demo.hopeconnect.in", "Nirmala Devi (Demo)", "Mysuru", "Chamundipuram", "570004", 60, "Food, Clothes", False),
    ("Mandya Grama Vikas NGO (Demo)", "NGO", "demo.org17@demo.hopeconnect.in", "Yogesh Gowda (Demo)", "Mandya", "Mandya Town", "571401", 75, "Food, Essentials", False),
    ("T. Narasipura Care Collective (Demo)", "NGO", "demo.org18@demo.hopeconnect.in", "Shivanna T (Demo)", "T. Narasipura", "T. Narasipura", "571124", 55, "Food, Clothes", False),
    ("Srirangapatna Relief Network (Demo)", "NGO", "demo.org19@demo.hopeconnect.in", "Ramesh Babu (Demo)", "Srirangapatna", "Srirangapatna", "571438", 50, "Food, Celebration", False),
    ("Hunsur Community Aid NGO (Demo)", "NGO", "demo.org20@demo.hopeconnect.in", "Shobha Rani (Demo)", "Hunsur", "Hunsur Town", "571105", 45, "Food, Essentials", False),
    # 5 Old-Age Homes
    ("JSS Senior Care Home (Demo)", "Old-Age Home", "demo.org21@demo.hopeconnect.in", "Basavaraj K (Demo)", "Mysuru", "Saraswathipuram", "570009", 60, "Food, Medical Essentials", False),
    ("Sandhya Kirana Old Age Home (Demo)", "Old-Age Home", "demo.org22@demo.hopeconnect.in", "Ramesh Kulkarni (Demo)", "Mysuru", "Chamundipuram", "570004", 35, "Food, Warm Clothes", False),
    ("Mathru Chaya Senior Home (Demo)", "Old-Age Home", "demo.org23@demo.hopeconnect.in", "Vimala Bai (Demo)", "Srirangapatna", "Srirangapatna", "571438", 28, "Food, Essentials", False),
    ("Nanjundeshwara Elder Care (Demo)", "Old-Age Home", "demo.org24@demo.hopeconnect.in", "Shankarappa N (Demo)", "Nanjangud", "Nanjangud Town", "571301", 32, "Food, Clothes", False),
    ("Cauvery Vruddhashrama (Demo)", "Old-Age Home", "demo.org25@demo.hopeconnect.in", "Sumathi R (Demo)", "Mandya", "Mandya Town", "571401", 30, "Food, Essentials", False),
]


def ensure_demo_admin() -> User:
    """Ensure the default demo administrator account exists."""
    admin = User.query.filter_by(email="admin@hopeconnect.in").first()
    if not admin:
        admin = User(
            email="admin@hopeconnect.in",
            role="admin",
            full_name="HopeConnect Demo Admin",
            phone="+919000000000",
            is_email_verified=True,
            is_demo=True,
        )
        admin.set_password("Admin@123")
        db.session.add(admin)
        db.session.flush()
        db.session.add(AdminProfile(user_id=admin.id, designation="Platform Administrator (DEMO)", is_demo=True))
        db.session.add(NotificationPreference(user_id=admin.id))
        db.session.commit()
    return admin


def seed_demo_data() -> dict:
    """
    Populate full realistic Mysuru-region DEMO dataset:
    - 1 Demo Admin (admin@hopeconnect.in / Admin@123)
    - 50 Demo Donors (including rahul@, priya@, arjun@, sneha@demo.hopeconnect.in)
    - 25 Demo Organizations (10 NGOs, 5 Old-Age Homes, 10 Orphanages/Care Homes)
    - 100 Demo Donations (58 Completed, 15 In Progress, 27 Pending/Approved)
    - 30 Demo Donation Requests (including 12 pending requests)
    - 100 Demo Beneficiary records summing to 1,250 beneficiaries helped
    - 50+ Demo Notifications across all roles
    """
    seed_mysuru_localities()
    for name, city, pin, lat, lng in MYSURU_REGION_CITIES:
        if not Locality.query.filter_by(name=name, city=city).first():
            db.session.add(
                Locality(name=name, city=city, state="Karnataka", country="India", pincode=pin, latitude=lat, longitude=lng, is_active=True)
            )
    db.session.flush()

    admin = ensure_demo_admin()

    if (
        Donor.query.filter_by(is_demo=True).count() >= 50
        and Donation.query.filter_by(is_demo=True).count() >= 100
        and User.query.filter_by(email="volunteer@demo.hopeconnect.in").first() is not None
    ):
        return {"status": "already_seeded", "donors": 50, "organizations": 25, "donations": 100}

    now = utcnow()
    created_donors: list[Donor] = []

    # 1. Seed 50 Demo Donors
    for idx in range(1, 51):
        if idx <= len(PRIMARY_DEMO_DONORS):
            full_name, email, dtype, loc, city, pin = PRIMARY_DEMO_DONORS[idx - 1]
        else:
            f_name = EXTRA_INDIAN_FIRST[(idx - 11) % len(EXTRA_INDIAN_FIRST)]
            l_name = EXTRA_INDIAN_LAST[(idx - 11) % len(EXTRA_INDIAN_LAST)]
            full_name = f"{f_name} {l_name}"
            email = f"demo.donor{idx}@demo.hopeconnect.in"
            dtype = DONOR_TYPES[idx % len(DONOR_TYPES)]
            loc, city, pin, _, _ = MYSURU_REGION_CITIES[idx % len(MYSURU_REGION_CITIES)]

        u = User.query.filter_by(email=email).first()
        if not u:
            u = User(
                email=email,
                role="donor",
                full_name=full_name,
                phone=f"+9190001{idx:05d}",
                is_email_verified=True,
                is_demo=True,
                created_at=now - timedelta(days=max(1, 60 - idx)),
            )
            u.set_password("Demo@123")
            db.session.add(u)
            db.session.flush()
            db.session.add(NotificationPreference(user_id=u.id))

        donor = Donor.query.filter_by(user_id=u.id).first()
        if not donor:
            donor = Donor(
                user_id=u.id,
                donor_type=dtype,
                business_name=f"{full_name} {dtype} (Demo)" if dtype != "Individual" else None,
                address=f"Demo Cross #{idx}, {loc}, {city}",
                city=city,
                locality=loc,
                pincode=pin,
                is_verified=(idx <= 35),
                id_verification_status="verified" if idx <= 35 else "pending",
                gov_id_type="Demo ID",
                gov_id_masked=f"DEMO-XXXX-{2000 + idx}",
                is_demo=True,
                created_at=now - timedelta(days=max(1, 60 - idx)),
            )
            db.session.add(donor)
            db.session.flush()
        created_donors.append(donor)

    # 2. Seed 25 Demo Organizations (10 NGOs, 5 Old-Age Homes, 10 Orphanages)
    created_orgs: list[Organization] = []
    created_receivers: list[Receiver] = []
    for idx, (org_name, org_type, email, contact, city, loc, pin, ben_count, req_cats, has_login) in enumerate(DEMO_ORGANIZATIONS_SPEC, start=1):
        phone = f"+9190002{idx:05d}"
        rx = None
        if has_login:
            ru = User.query.filter_by(email=email).first()
            if not ru:
                ru = User(
                    email=email,
                    role="receiver",
                    full_name=contact,
                    phone=phone,
                    is_email_verified=True,
                    is_demo=True,
                    created_at=now - timedelta(days=45 - idx),
                )
                ru.set_password("Demo@123")
                db.session.add(ru)
                db.session.flush()
                db.session.add(NotificationPreference(user_id=ru.id))
            rx = Receiver.query.filter_by(user_id=ru.id).first()
            if not rx:
                rx = Receiver(
                    user_id=ru.id,
                    organization_name=org_name,
                    organization_type=org_type,
                    admin_officer_name=contact,
                    contact_number=phone,
                    full_address=f"Demo Avenue #{idx}, {loc}, {city}",
                    locality=loc,
                    pincode=pin,
                    city=city,
                    people_served=ben_count,
                    description=f"DEMO ACCOUNT: Fictional demonstration profile for {org_name}.",
                    preferred_categories=req_cats,
                    verification_status="verified",
                    is_demo=True,
                )
                db.session.add(rx)
                db.session.flush()
            created_receivers.append(rx)

        org = Organization.query.filter_by(organization_name=org_name).first()
        if not org:
            org = Organization(
                receiver_id=rx.id if rx else None,
                organization_name=org_name,
                organization_type=org_type,
                contact_person=contact,
                email=email,
                phone=phone,
                address=f"Demo Road #{idx}, {loc}, {city}",
                city=city,
                locality=loc,
                pincode=pin,
                beneficiaries_count=ben_count,
                required_donations=req_cats,
                verification_status="verified" if has_login or idx % 2 == 0 else "pending",
                is_demo=True,
                registration_date=now - timedelta(days=50 - idx),
            )
            db.session.add(org)
            db.session.flush()
        created_orgs.append(org)

    # Seed realistic Organization Requirements for Sneha & Karunamayi
    if OrganizationRequirement.query.filter_by(is_demo=True).count() == 0:
        sneha_org = created_orgs[0]
        karuna_org = created_orgs[1]
        reqs = [
            (sneha_org, "Rice", "Food", 50, "kg", "High", "approved"),
            (sneha_org, "Wheat", "Food", 25, "kg", "Normal", "approved"),
            (sneha_org, "Cooking Oil", "Food", 10, "litres", "High", "approved"),
            (sneha_org, "Clothes", "Clothes", 30, "sets", "Normal", "approved"),
            (sneha_org, "Grocery Kits", "Essentials", 15, "kits", "Normal", "pending_approval"),
            (karuna_org, "Rice", "Food", 30, "kg", "High", "approved"),
            (karuna_org, "Vegetables", "Food", 20, "kg", "Normal", "approved"),
            (karuna_org, "School Supplies", "Essentials", 40, "sets", "Normal", "approved"),
            (karuna_org, "Clothing", "Clothes", 25, "sets", "Normal", "pending_approval"),
        ]
        for org_obj, item, cat, qty, unit, urg, st in reqs:
            db.session.add(
                OrganizationRequirement(
                    organization_id=org_obj.id,
                    receiver_id=org_obj.receiver_id,
                    item_name=item,
                    category=cat,
                    quantity_needed=float(qty),
                    unit=unit,
                    urgency=urg,
                    status=st,
                    is_demo=True,
                )
            )

    # 3. Seed 100 Demo Donations (58 Completed, 15 In Progress, 27 Pending/Approved)
    # First 5 belong to Rahul Sharma matching exact prompt examples!
    rahul_donor = created_donors[0]
    sneha_rx = created_receivers[0]
    explicit_rahul_donations = [
        ("Food", "25 Food Packets (Veg Pulao & Raita)", 25, "packets", 25, "Delivered"),
        ("Food", "15 kg Sona Masoori Rice", 15, "kg", 40, "Completed"),
        ("Clothes", "20 Clean Winter Clothing Items", 20, "items", 20, "In Transit"),
        ("Celebration", "Birthday Celebration Food Surplus", 45, "portions", 45, "Pending"),
        ("Essentials", "10 Family Grocery Kits", 10, "kits", 30, "Completed"),
    ]

    status_pool = (
        ["Completed"] * 56
        + ["Assigned", "Pickup Scheduled", "In Transit", "Delivered"] * 3
        + ["In Transit", "Delivered"]
        + ["Pending"] * 12
        + ["Approved"] * 10
        + ["Available"] * 3
    )
    # Ensure exact 58 Completed including Rahul's 2 Completed
    cat_titles = [
        ("Food", "Fresh Cooked Rice & Sambar"),
        ("Food", "Surplus Bakery Bread & Buns"),
        ("Clothes", "Clean Cotton Shirts & Sarees"),
        ("Celebration", "Wedding Reception Meal Surplus"),
        ("Food", "Fresh Vegetables & Fruits Crate"),
        ("Clothes", "Warm Blankets & Sweaters"),
        ("Food", "Dry Rations & Lentils Pack"),
        ("Celebration", "Festival Feast Community Pack"),
    ]

    created_donations: list[Donation] = []
    for idx in range(1, 101):
        ref = f"HC-DEMO-2026-{idx:03d}"
        existing = Donation.query.filter_by(reference_code=ref).first()
        if existing:
            created_donations.append(existing)
            continue

        if idx <= len(explicit_rahul_donations):
            cat, title, qty, unit, portions, status = explicit_rahul_donations[idx - 1]
            donor = rahul_donor
        else:
            cat, base_title = cat_titles[(idx - 6) % len(cat_titles)]
            title = f"{base_title} #{idx}"
            qty = 20 + (idx % 45)
            unit = "portions" if cat in ("Food", "Celebration") else "sets"
            portions = qty
            status = status_pool[(idx - 6) % len(status_pool)]
            donor = created_donors[(idx - 1) % len(created_donors)]

        org = created_orgs[(idx - 1) % len(created_orgs)]
        rx_id = sneha_rx.id if status in ("Completed", "Delivered", "In Transit", "Pickup Scheduled", "Assigned") else None
        org_id = org.id if status in ("Completed", "Delivered", "In Transit", "Pickup Scheduled", "Assigned") else None

        d = Donation(
            reference_code=ref,
            donor_id=donor.id,
            category=cat,
            title=title,
            description=f"DEMO DATA: Sample {cat.lower()} contribution from {donor.locality}, {donor.city}.",
            quantity_value=float(qty),
            quantity_unit=unit,
            estimated_portions=int(portions),
            dietary_type="Veg" if cat in ("Food", "Celebration") else "N/A",
            storage_conditions="Insulated Food Containers" if cat in ("Food", "Celebration") else None,
            pickup_address=donor.address,
            city=donor.city,
            locality=donor.locality,
            pincode=donor.pincode or "570001",
            status=status,
            assigned_organization_id=org_id,
            accepted_receiver_id=rx_id,
            ai_assessment_status="Appears Fresh" if cat == "Food" else "Not Applicable",
            is_demo=True,
            created_at=now - timedelta(days=(idx % 45)),
        )
        db.session.add(d)
        db.session.flush()
        db.session.add(
            DonationTracking(
                donation_id=d.id,
                previous_status=None,
                new_status=status,
                updated_by=admin.id,
                remarks=f"Demo record initialized as {status}.",
            )
        )
        created_donations.append(d)

    # 4. Seed 30 Demo Donation Requests (12 Pending, 18 Accepted/Reviewed)
    if DonationRequest.query.filter_by(is_demo=True).count() < 30:
        for idx in range(30):
            d = created_donations[(idx * 3) % len(created_donations)]
            rx = created_receivers[idx % len(created_receivers)]
            org = created_orgs[idx % len(created_orgs)]
            exists = DonationRequest.query.filter_by(donation_id=d.id, receiver_id=rx.id).first()
            if not exists:
                db.session.add(
                    DonationRequest(
                        donation_id=d.id,
                        receiver_id=rx.id,
                        organization_id=org.id,
                        status="pending" if idx < 12 else "accepted",
                        requested_portions=d.estimated_portions,
                        message=f"DEMO REQUEST #{idx + 1}: Support needed for {org.organization_name}.",
                        is_demo=True,
                    )
                )

    # 5. Seed 100 Demo Beneficiaries summing to 1,250 beneficiaries helped
    if Beneficiary.query.filter_by(is_demo=True).count() < 100:
        completed_list = [d for d in created_donations if d.status == "Completed"]
        age_groups = ["Child", "Youth", "Adult", "Senior Citizen"]
        ben_cats = ["Orphanage Resident", "Elderly Care", "Community Family", "Special Needs"]
        supports = ["Nutritious Meals", "Dry Rations & Rice", "Winter Clothing", "Celebration Meal Pack", "School & Hygiene Kit"]
        # 50 rows x 10 + 50 rows x 15 = 500 + 750 = 1,250 exact!
        for idx in range(100):
            org = created_orgs[idx % len(created_orgs)]
            d = completed_list[idx % len(completed_list)] if completed_list else None
            count_val = 10 if idx < 50 else 15
            db.session.add(
                Beneficiary(
                    organization_id=org.id,
                    donation_id=d.id if d else None,
                    full_name=f"Mysuru Care Cohort #{idx + 1} (Demo)",
                    age_group=age_groups[idx % len(age_groups)],
                    category=ben_cats[idx % len(ben_cats)],
                    support_received=supports[idx % len(supports)],
                    beneficiary_count=count_val,
                    locality=org.locality,
                    city=org.city,
                    assistance_date=now - timedelta(days=idx % 40),
                    notes="DEMO RECORD: Sample beneficiary impact entry.",
                    is_demo=True,
                )
            )

    # 6. Seed Demo Volunteer Account + Sample Pickups & Certificates for Rahul's Completed Donations
    vol_u = User.query.filter_by(email="volunteer@demo.hopeconnect.in").first()
    if not vol_u:
        vol_u = User(
            email="volunteer@demo.hopeconnect.in",
            role="volunteer",
            full_name="Raghavendra M (Demo Volunteer)",
            phone="+919000300001",
            is_email_verified=True,
            is_demo=True,
        )
        vol_u.set_password("Demo@123")
        db.session.add(vol_u)
        db.session.flush()
        db.session.add(NotificationPreference(user_id=vol_u.id))

    vol_prof = Volunteer.query.filter_by(user_id=vol_u.id).first()
    if not vol_prof:
        vol_prof = Volunteer(
            user_id=vol_u.id,
            city="Mysuru",
            locality="Vijayanagar",
            address="3rd Stage, Vijayanagar, Mysuru",
            pincode="570017",
            latitude=12.3324,
            longitude=76.6152,
            availability_status="available",
            vehicle_type="Two-Wheeler",
            service_radius_km=15.0,
            is_verified=True,
            total_deliveries=12,
        )
        db.session.add(vol_prof)
        db.session.flush()

    # Create rich sample pickups for volunteer dashboard:
    # 5 assigned active pickups, 6 open unassigned pickups, and 4 delivered pickups with certificates
    in_progress_demo = [
        d for d in created_donations
        if d.status in ("Assigned", "Pickup Scheduled", "In Transit", "Accepted") and d.accepted_receiver_id
    ]
    for p_idx, d in enumerate(in_progress_demo[:11]):
        if not d.pickup_detail:
            is_assigned = p_idx < 5
            db.session.add(
                PickupDetail(
                    donation_id=d.id,
                    receiver_id=d.accepted_receiver_id,
                    volunteer_id=vol_prof.id if is_assigned else None,
                    scheduled_time=now + timedelta(hours=1 + p_idx),
                    pickup_contact_name=d.donor.display_name if d.donor else "Demo Donor",
                    pickup_contact_phone=d.donor.user.phone if (d.donor and d.donor.user) else "+919000100001",
                    pickup_notes=f"DEMO PICKUP #{p_idx + 1}: Collect from {d.locality}, {d.city}.",
                    status="assigned" if is_assigned else "scheduled",
                )
            )
            ensure_qr_for_donation(d)

    completed_demo_for_vol = [
        d for d in created_donations if d.status == "Completed" and d.accepted_receiver_id
    ]
    for c_idx, d in enumerate(completed_demo_for_vol[:4]):
        if not d.pickup_detail:
            p_done = PickupDetail(
                donation_id=d.id,
                receiver_id=d.accepted_receiver_id,
                volunteer_id=vol_prof.id,
                scheduled_time=now - timedelta(days=c_idx + 1, hours=3),
                picked_up_at=now - timedelta(days=c_idx + 1, hours=2),
                delivered_at=now - timedelta(days=c_idx + 1, hours=1),
                pickup_contact_name=d.donor.display_name if d.donor else "Demo Donor",
                pickup_contact_phone=d.donor.user.phone if (d.donor and d.donor.user) else "+919000100001",
                status="delivered",
            )
            db.session.add(p_done)

    # Generate PDF Certificates for Rahul Sharma's completed demo donations
    rahul_completed = Donation.query.filter_by(donor_id=rahul_donor.id, status="Completed", is_demo=True).all()
    for rc_don in rahul_completed:
        if not rc_don.certificate:
            try:
                get_or_generate_certificate(rc_don)
            except Exception:
                pass

    # 7. Seed 50+ Demo Notifications across Admin, Donors, Receivers, NGOs, and Volunteers
    if Notification.query.filter_by(is_demo=True).count() < 50:
        notif_templates = [
            (admin.id, "New Donor Registration", "Demo donor Rahul Sharma joined from Vijayanagar, Mysuru.", "admin"),
            (admin.id, "New Organization Registration", "Sneha Children's Care Home registered in demo mode.", "verification"),
            (admin.id, "New Donation Request", "Sneha Children's Care Home requested 50 kg rice.", "donation"),
            (admin.id, "New Donation Submitted", "Birthday celebration food submitted by Rahul Sharma.", "donation"),
            (admin.id, "Donation Completed", "15 kg Sona Masoori Rice delivery confirmed.", "donation"),
            (rahul_donor.user_id, "Donation Approved", "Your 15 kg Sona Masoori Rice donation was approved.", "donation"),
            (rahul_donor.user_id, "Organization Assigned", "Sneha Children's Care Home assigned for your food packets.", "donation"),
            (rahul_donor.user_id, "Pickup Scheduled", "Mysuru volunteer pickup scheduled for today.", "pickup"),
            (rahul_donor.user_id, "Donation Delivered", "Your Grocery Kits reached Sneha Children's Care Home!", "donation"),
            (sneha_rx.user_id, "Request Approved", "Admin approved your 50 kg rice requirement.", "verification"),
            (sneha_rx.user_id, "Donor Assigned", "Rahul Sharma contributed 25 food packets.", "donation"),
            (sneha_rx.user_id, "Donation On The Way", "Volunteer is in transit from Vijayanagar.", "pickup"),
            (sneha_rx.user_id, "Donation Received", "15 kg rice marked completed in your history.", "donation"),
        ]
        # Helping Hands NGO user & Demo Volunteer notifications
        hh_user = User.query.filter_by(email="helpinghands@demo.hopeconnect.in").first()
        if hh_user:
            notif_templates.append((hh_user.id, "Distribution Completed", "Community food drive in Saraswathipuram completed.", "donation"))
        notif_templates.append((vol_u.id, "Pickup Task Assigned", "Collect 20 Clean Winter Clothing Items from Vijayanagar.", "pickup"))

        for i in range(52):
            uid, title, msg, cat = notif_templates[i % len(notif_templates)]
            db.session.add(
                Notification(
                    user_id=uid,
                    title=title,
                    message=msg,
                    category=cat,
                    is_read=(i >= 20),
                    is_demo=True,
                    created_at=now - timedelta(hours=i * 2),
                )
            )

    db.session.add(
        AuditLog(
            actor_id=admin.id,
            action="full_demo_dataset_seeded",
            target_type="system",
            details_json='{"donors": 50, "organizations": 25, "donations": 100, "requests": 30, "beneficiaries": 100}',
        )
    )
    db.session.commit()
    return {"status": "seeded", "donors": 50, "organizations": 25, "donations": 100, "requests": 30, "beneficiaries": 100}


def clear_demo_data(keep_demo_admin: bool = True) -> dict:
    """Safely remove all demonstration records (is_demo=True) without touching production data."""
    counts = {}
    SimulationRun.query.delete(synchronize_session=False)
    counts["requirements"] = OrganizationRequirement.query.filter_by(is_demo=True).delete(synchronize_session=False)
    counts["beneficiaries"] = Beneficiary.query.filter_by(is_demo=True).delete(synchronize_session=False)
    counts["requests"] = DonationRequest.query.filter_by(is_demo=True).delete(synchronize_session=False)
    counts["notifications"] = Notification.query.filter_by(is_demo=True).delete(synchronize_session=False)

    demo_donations = Donation.query.filter_by(is_demo=True).all()
    counts["donations"] = len(demo_donations)
    for d in demo_donations:
        db.session.delete(d)
    db.session.flush()

    counts["organizations"] = Organization.query.filter_by(is_demo=True).delete(synchronize_session=False)
    counts["donors"] = Donor.query.filter_by(is_demo=True).delete(synchronize_session=False)
    counts["receivers"] = Receiver.query.filter_by(is_demo=True).delete(synchronize_session=False)
    demo_vol_user_ids = [u.id for u in User.query.filter_by(is_demo=True, role="volunteer").all()]
    if demo_vol_user_ids:
        Volunteer.query.filter(Volunteer.user_id.in_(demo_vol_user_ids)).delete(synchronize_session=False)

    q_users = User.query.filter_by(is_demo=True)
    if keep_demo_admin:
        q_users = q_users.filter(User.email != "admin@hopeconnect.in")
    demo_users = q_users.all()
    counts["users"] = len(demo_users)
    for u in demo_users:
        db.session.delete(u)

    db.session.commit()
    return counts


def reset_demo_data() -> dict:
    """Reset all demonstration data cleanly back to the initial rich demo dataset without affecting real data."""
    clear_demo_data(keep_demo_admin=True)
    return seed_demo_data()
