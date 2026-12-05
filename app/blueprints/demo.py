import secrets
from flask import Blueprint, render_template, redirect, url_for, flash, request, session, jsonify
from flask_login import login_user, current_user
from app.models.user import User, utcnow
from app.extensions import db
from app.services.demo_seed_service import seed_demo_data
from app.services.simulation_service import (
    apply_step,
    get_or_create_sim_run,
    restart_simulation,
    serialize_sim_state,
)

demo_bp = Blueprint("demo", __name__, url_prefix="/demo")

DEMO_CREDENTIALS = {
    "admin": ("admin@hopeconnect.in", "admin.dashboard", "Administrator"),
    "donor": ("rahul@demo.hopeconnect.in", "donor.dashboard", "Donor (Rahul Sharma)"),
    "donor_priya": ("priya@demo.hopeconnect.in", "donor.dashboard", "Donor (Priya Ramesh)"),
    "donor_arjun": ("arjun@demo.hopeconnect.in", "donor.dashboard", "Donor (Arjun Kumar)"),
    "donor_sneha": ("sneha@demo.hopeconnect.in", "donor.dashboard", "Donor (Sneha Gowda)"),
    "receiver": ("sneha.orphanage@demo.hopeconnect.in", "receiver.dashboard", "Receiver / Orphanage (Sneha Children's Care Home)"),
    "receiver_karunamayi": ("karunamayi@demo.hopeconnect.in", "receiver.dashboard", "Receiver (Karunamayi Children's Home)"),
    "receiver_jeevitha": ("jeevitha@demo.hopeconnect.in", "receiver.dashboard", "Receiver (Jeevitha Children's Home)"),
    "ngo": ("helpinghands@demo.hopeconnect.in", "receiver.dashboard", "NGO (Helping Hands Foundation)"),
    "ngo_hope": ("hopeforall@demo.hopeconnect.in", "receiver.dashboard", "NGO (Hope for All Foundation)"),
    "volunteer": ("volunteer@demo.hopeconnect.in", "volunteer.dashboard", "Volunteer (Raghavendra M)"),
}


def _sim_session_key() -> str:
    if "sim_key" not in session:
        session["sim_key"] = secrets.token_hex(12)
    return session["sim_key"]


@demo_bp.route("/")
def hub():
    seed_demo_data()
    return render_template("demo/hub.html")


@demo_bp.route("/login/<role_key>", methods=["POST", "GET"])
def demo_login(role_key: str):
    if role_key not in DEMO_CREDENTIALS:
        flash("Unknown demo role selected.", "warning")
        return redirect(url_for("demo.hub"))

    seed_demo_data()
    email, target_ep, label = DEMO_CREDENTIALS[role_key]
    user = User.query.filter_by(email=email, is_deleted=False).first()
    if not user:
        flash("Demo user not available.", "danger")
        return redirect(url_for("demo.hub"))

    user.last_login_at = utcnow()
    db.session.commit()
    login_user(user)
    flash(f"Logged into DEMO ACCOUNT as {label}. All changes are isolated to demo data.", "info")
    return redirect(url_for(target_ep))


@demo_bp.route("/simulation")
def simulation():
    run = get_or_create_sim_run(_sim_session_key())
    state = serialize_sim_state(run)
    return render_template("demo/simulation.html", initial_state=state)


@demo_bp.route("/simulation/state")
def simulation_state():
    run = get_or_create_sim_run(_sim_session_key())
    return jsonify(serialize_sim_state(run))


@demo_bp.route("/simulation/control", methods=["POST"])
def simulation_control():
    run = get_or_create_sim_run(_sim_session_key())
    data = request.get_json(silent=True) or request.form
    action = (data.get("action") or "").strip().lower()

    if action == "start":
        run.status = "running"
        if run.current_step == 0:
            apply_step(run, 1)
        else:
            db.session.commit()
    elif action == "pause":
        run.status = "paused"
        db.session.commit()
    elif action == "resume":
        if run.current_step < 8:
            run.status = "running"
            db.session.commit()
    elif action == "next":
        next_step = min(8, run.current_step + 1)
        apply_step(run, next_step)
    elif action == "prev":
        prev_step = max(0, run.current_step - 1)
        apply_step(run, prev_step)
    elif action == "restart":
        restart_simulation(run)
    else:
        return jsonify({"error": "Invalid simulation action"}), 400

    return jsonify(serialize_sim_state(run))
