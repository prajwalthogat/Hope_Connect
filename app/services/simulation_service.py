import json
import secrets
from app.extensions import db
from app.models.donation import Donation, DonationTracking
from app.models.operations import Beneficiary, Notification, OrganizationRequirement, SimulationRun
from app.models.user import Donor, Organization, Receiver, User, utcnow
from app.services.demo_seed_service import seed_demo_data
from app.services.status_service import transition_donation_status

TIMELINE_STAGES = [
    "Donation Submitted",
    "Admin Approved",
    "Donation Assigned",
    "Pickup Scheduled",
    "In Transit",
    "Delivered",
    "Receipt Confirmed",
]

STEP_METADATA = {
    0: {"title": "Ready to Launch Simulation", "desc": "Watch Sneha Children's Care Home, Admin, Rahul Sharma, and Helping Hands NGO collaborate in real time."},
    1: {"title": "Step 1 – Receiver Request", "desc": "Sneha Children's Care Home submits a requirement for 50 kg rice, 20 kg wheat & 10 litres cooking oil (Pending Approval)."},
    2: {"title": "Step 2 – Admin Approval", "desc": "Admin reviews the orphanage requirement and approves it, notifying Mysuru donors."},
    3: {"title": "Step 3 – Donor Participation", "desc": "Rahul Sharma sees the approved requirement and contributes 50 kg of Sona Masoori rice."},
    4: {"title": "Step 4 – Admin Assignment", "desc": "Admin assigns Rahul's 50 kg rice donation to Sneha Children's Care Home and schedules pickup."},
    5: {"title": "Step 5 – Donation Tracking", "desc": "Mysuru volunteer collects and delivers the shipment (In Transit -> Delivered)."},
    6: {"title": "Step 6 – Receiver Confirmation", "desc": "Sneha Children's Care Home confirms receipt. Status updates to Completed and 50 children are supported."},
    7: {"title": "Step 7 – Donor Appreciation", "desc": "Rahul Sharma receives a thank-you alert and updated personal impact metrics."},
    8: {"title": "Step 8 – Admin & NGO Analytics", "desc": "Platform analytics update (+1 Completed Donation, +50 kg Food, +50 Beneficiaries, +1 Connection)."},
}


def _get_sim_actors():
    seed_demo_data()
    admin = User.query.filter_by(email="admin@hopeconnect.in").first()
    rahul_u = User.query.filter_by(email="rahul@demo.hopeconnect.in").first()
    sneha_u = User.query.filter_by(email="sneha.orphanage@demo.hopeconnect.in").first()
    ngo_u = User.query.filter_by(email="helpinghands@demo.hopeconnect.in").first()
    return {
        "admin": admin,
        "rahul": rahul_u,
        "donor": rahul_u.donor_profile if rahul_u else None,
        "sneha_user": sneha_u,
        "sneha_rx": sneha_u.receiver_profile if sneha_u else None,
        "sneha_org": sneha_u.receiver_profile.organization if (sneha_u and sneha_u.receiver_profile) else Organization.query.filter_by(is_demo=True).first(),
        "ngo_user": ngo_u,
        "ngo_rx": ngo_u.receiver_profile if ngo_u else None,
    }


def get_or_create_sim_run(session_key: str) -> SimulationRun:
    run = SimulationRun.query.filter_by(session_key=session_key).first()
    if not run:
        _get_sim_actors()
        run = SimulationRun(session_key=session_key, current_step=0, status="idle")
        db.session.add(run)
        db.session.commit()
    return run


def _append_log(run: SimulationRun, step: int, role: str, message: str):
    events = json.loads(run.events_json or "[]")
    events.append({"step": step, "role": role, "message": message, "time": utcnow().strftime("%I:%M:%S %p")})
    run.events_json = json.dumps(events)


def _append_notif(run: SimulationRun, role: str, message: str):
    notifs = json.loads(run.notifications_json or "[]")
    notifs.insert(0, {"role": role, "message": message, "time": utcnow().strftime("%I:%M:%S %p")})
    run.notifications_json = json.dumps(notifs[:20])


def _cleanup_sim_records(run: SimulationRun):
    if run.beneficiary_id:
        b = db.session.get(Beneficiary, run.beneficiary_id)
        if b and b.is_demo:
            db.session.delete(b)
        run.beneficiary_id = None
    if run.donation_id:
        d = db.session.get(Donation, run.donation_id)
        if d and d.is_demo:
            db.session.delete(d)
        run.donation_id = None
    if run.requirement_id:
        r = db.session.get(OrganizationRequirement, run.requirement_id)
        if r and r.is_demo:
            db.session.delete(r)
        run.requirement_id = None
    db.session.flush()


def restart_simulation(run: SimulationRun) -> SimulationRun:
    _cleanup_sim_records(run)
    run.current_step = 0
    run.status = "idle"
    run.events_json = "[]"
    run.notifications_json = "[]"
    run.metrics_json = json.dumps({"completed_delta": 0, "food_kg_delta": 0, "beneficiaries_delta": 0, "connections_delta": 0})
    db.session.commit()
    return run


def apply_step(run: SimulationRun, step: int) -> SimulationRun:
    actors = _get_sim_actors()
    step = max(0, min(8, step))

    if step == 0:
        return restart_simulation(run)

    # Stepping backward cleanly rebuilds state from 0..step without duplicating records!
    if step < run.current_step:
        _cleanup_sim_records(run)
        run.current_step = 0
        run.events_json = "[]"
        run.notifications_json = "[]"
        run.metrics_json = json.dumps({"completed_delta": 0, "food_kg_delta": 0, "beneficiaries_delta": 0, "connections_delta": 0})
        db.session.flush()
        for s in range(1, step + 1):
            _execute_single_step(run, s, actors)
        run.current_step = step
        if run.status == "completed" and step < 8:
            run.status = "paused"
        db.session.commit()
        return run

    # Stepping forward from current_step + 1 .. step
    for s in range(run.current_step + 1, step + 1):
        _execute_single_step(run, s, actors)
    run.current_step = step
    if step == 8:
        run.status = "completed"
    db.session.commit()
    return run


def _execute_single_step(run: SimulationRun, step: int, actors: dict):
    sneha_org = actors["sneha_org"]
    sneha_rx = actors["sneha_rx"]
    admin = actors["admin"]
    donor = actors["donor"]

    if step == 1:
        if not run.requirement_id:
            req_obj = OrganizationRequirement(
                organization_id=sneha_org.id if sneha_org else None,
                receiver_id=sneha_rx.id if sneha_rx else None,
                item_name="50 kg Rice, 20 kg Wheat & 10 litres Cooking Oil",
                category="Food",
                quantity_needed=50.0,
                unit="kg",
                urgency="High",
                notes="SIMULATION: Food supplies needed for 50 children.",
                status="pending_approval",
                is_demo=True,
            )
            db.session.add(req_obj)
            db.session.flush()
            run.requirement_id = req_obj.id
        _append_notif(run, "Admin", "New donation request received from Sneha Children's Care Home.")
        _append_log(run, 1, "Receiver", "Sneha Children's Care Home submitted request for 50 kg rice, 20 kg wheat & 10 L oil.")

    elif step == 2:
        req_obj = db.session.get(OrganizationRequirement, run.requirement_id) if run.requirement_id else None
        if req_obj:
            req_obj.status = "approved"
            req_obj.approved_by = admin.id if admin else None
        _append_notif(run, "Donor", "New approved requirement: Sneha Children's Care Home needs 50 kg rice.")
        _append_notif(run, "Receiver", "Admin approved your food supply request.")
        _append_log(run, 2, "Admin", "Administrator reviewed and approved Sneha Children's Care Home request.")

    elif step == 3:
        if not run.donation_id:
            d = Donation(
                reference_code=f"HC-SIM-{secrets.token_hex(3).upper()}",
                donor_id=donor.id,
                category="Food",
                title="50 kg Sona Masoori Rice (Simulation)",
                description="Contributed by Rahul Sharma in response to Sneha Children's Care Home requirement.",
                quantity_value=50.0,
                quantity_unit="kg",
                estimated_portions=50,
                dietary_type="Veg",
                storage_conditions="Sealed Food-Grade Sacks",
                pickup_address=donor.address,
                city=donor.city,
                locality=donor.locality,
                pincode=donor.pincode,
                status="Submitted",
                fulfilled_requirement_id=run.requirement_id,
                ai_assessment_status="Appears Fresh",
                is_demo=True,
            )
            db.session.add(d)
            db.session.flush()
            db.session.add(
                DonationTracking(
                    donation_id=d.id,
                    previous_status=None,
                    new_status="Submitted",
                    updated_by=donor.user_id,
                    remarks="Donation Submitted by Rahul Sharma.",
                )
            )
            run.donation_id = d.id
        _append_notif(run, "Receiver", "Rahul Sharma is contributing 50 kg of rice.")
        _append_notif(run, "Admin", "New donation (50 kg Rice) submitted by Rahul Sharma.")
        _append_log(run, 3, "Donor", "Rahul Sharma contributed 50 kg rice for Sneha Children's Care Home.")

    elif step == 4:
        d = db.session.get(Donation, run.donation_id) if run.donation_id else None
        if d:
            d.assigned_organization_id = sneha_org.id if sneha_org else None
            d.accepted_receiver_id = sneha_rx.id if sneha_rx else None
            transition_donation_status(d, "Approved", actor_id=admin.id if admin else None, remarks="Admin Approved.", force=True)
            transition_donation_status(d, "Assigned", actor_id=admin.id if admin else None, remarks="Donation Assigned to Sneha Children's Care Home.", force=True)
            transition_donation_status(d, "Pickup Scheduled", actor_id=admin.id if admin else None, remarks="Pickup Scheduled in Vijayanagar, Mysuru.", force=True)
        _append_notif(run, "Donor", "Your donation has been successfully assigned!")
        _append_log(run, 4, "Admin", "Admin assigned 50 kg rice to Sneha Children's Care Home and scheduled pickup.")

    elif step == 5:
        d = db.session.get(Donation, run.donation_id) if run.donation_id else None
        if d:
            transition_donation_status(d, "In Transit", actor_id=admin.id if admin else None, remarks="Volunteer picked up rice in Mysuru (In Transit).", force=True)
            transition_donation_status(d, "Delivered", actor_id=admin.id if admin else None, remarks="Delivered to Sneha Children's Care Home gate.", force=True)
        _append_notif(run, "Receiver", "Rahul Sharma's 50 kg rice donation has arrived (Delivered).")
        _append_log(run, 5, "Tracking", "Shipment moved from Pickup Scheduled -> In Transit -> Delivered.")

    elif step == 6:
        d = db.session.get(Donation, run.donation_id) if run.donation_id else None
        if d:
            transition_donation_status(d, "Completed", actor_id=actors["sneha_user"].id if actors["sneha_user"] else None, remarks="Receipt Confirmed by Sneha Children's Care Home.", force=True)
        req_obj = db.session.get(OrganizationRequirement, run.requirement_id) if run.requirement_id else None
        if req_obj:
            req_obj.status = "fulfilled"
        if not run.beneficiary_id:
            b = Beneficiary(
                organization_id=sneha_org.id if sneha_org else None,
                donation_id=d.id if d else None,
                full_name="Sneha Children's Care Home (50 Children)",
                age_group="Child",
                category="Orphanage Resident",
                support_received="50 kg Rice Nutrition Support",
                beneficiary_count=50,
                locality="Vijayanagar",
                city="Mysuru",
                notes="SIMULATION RECORD",
                is_demo=True,
            )
            db.session.add(b)
            db.session.flush()
            run.beneficiary_id = b.id
        _append_log(run, 6, "Receiver", "Sneha Children's Care Home confirmed receipt. Status set to Completed.")

    elif step == 7:
        _append_notif(run, "Donor", "Thank you Rahul Sharma! Your 50 kg rice helped 50 children at Sneha Children's Care Home.")
        _append_log(run, 7, "Donor", "Digital appreciation card and impact update delivered to Rahul Sharma.")

    elif step == 8:
        run.metrics_json = json.dumps({
            "completed_delta": 1,
            "food_kg_delta": 50,
            "beneficiaries_delta": 50,
            "connections_delta": 1,
        })
        _append_notif(run, "NGO", "A new food distribution activity has been completed.")
        _append_log(run, 8, "Admin & NGO", "Analytics updated: +1 Completed Donation, +50 kg Food, +50 Beneficiaries.")


def serialize_sim_state(run: SimulationRun) -> dict:
    actors = _get_sim_actors()
    req_obj = db.session.get(OrganizationRequirement, run.requirement_id) if run.requirement_id else None
    donation = db.session.get(Donation, run.donation_id) if run.donation_id else None

    completed_timeline = []
    if donation:
        status_map = {
            "Submitted": 1,
            "Approved": 2,
            "Assigned": 3,
            "Pickup Scheduled": 4,
            "In Transit": 5,
            "Delivered": 6,
            "Completed": 7,
        }
        stage_num = status_map.get(donation.status, 1)
        completed_timeline = [
            {"label": label, "done": (idx + 1) <= stage_num}
            for idx, label in enumerate(TIMELINE_STAGES)
        ]
    else:
        completed_timeline = [{"label": label, "done": False} for label in TIMELINE_STAGES]

    # Live DB totals for simulation context
    total_completed = Donation.query.filter_by(is_demo=True, status="Completed", is_deleted=False).count()
    total_donors = Donor.query.filter_by(is_demo=True).count()
    total_orgs = Organization.query.filter_by(is_demo=True, is_deleted=False).count()
    total_bens = db.session.query(db.func.coalesce(db.func.sum(Beneficiary.beneficiary_count), 0)).filter(Beneficiary.is_demo.is_(True)).scalar() or 0

    return {
        "current_step": run.current_step,
        "total_steps": 8,
        "status": run.status,
        "step_info": STEP_METADATA.get(run.current_step, STEP_METADATA[0]),
        "timeline": completed_timeline,
        "events": json.loads(run.events_json or "[]"),
        "notifications": json.loads(run.notifications_json or "[]"),
        "metrics": json.loads(run.metrics_json or "{}"),
        "requirement": {
            "id": req_obj.id,
            "item_name": req_obj.item_name,
            "status": req_obj.status,
        } if req_obj else None,
        "donation": {
            "id": donation.id,
            "reference_code": donation.reference_code,
            "title": donation.title,
            "quantity": f"{donation.quantity_value:g} {donation.quantity_unit}",
            "status": donation.status,
            "assigned_to": actors["sneha_org"].organization_name if (donation.assigned_organization_id and actors["sneha_org"]) else "Unassigned",
        } if donation else None,
        "live_db_totals": {
            "completed_donations": total_completed,
            "donors": total_donors,
            "organizations": total_orgs,
            "beneficiaries": int(total_bens),
        },
        "role_views": {
            "admin": {
                "pending_reqs": 1 if (req_obj and req_obj.status == "pending_approval") else 0,
                "latest_donation": donation.title if donation else "Awaiting Donor Contribution",
                "donation_status": donation.status if donation else "Not Created",
                "total_completed": total_completed,
            },
            "donor": {
                "name": "Rahul Sharma",
                "sees_approved_req": bool(req_obj and req_obj.status in ("approved", "fulfilled")),
                "contribution": donation.title if donation else "Not Yet Contributed",
                "status": donation.status if donation else "Waiting for Step 3",
                "appreciation_received": run.current_step >= 7,
            },
            "receiver": {
                "name": "Sneha Children's Care Home",
                "requirement_status": req_obj.status if req_obj else "Not Submitted",
                "incoming_donation": donation.title if (donation and run.current_step >= 4) else "Awaiting Assignment",
                "receipt_confirmed": run.current_step >= 6,
            },
            "ngo": {
                "name": "Helping Hands Foundation",
                "coordinating_activity": "50 kg Rice Drive – Vijayanagar, Mysuru" if run.current_step >= 4 else "Monitoring Mysuru Needs",
                "completion_notified": run.current_step >= 8,
            },
        },
    }
