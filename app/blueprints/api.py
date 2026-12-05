from flask import Blueprint, jsonify, request
from flask_login import login_required, current_user
from sqlalchemy import func
from app.extensions import db
from app.models.donation import Donation
from app.models.operations import Locality, Notification
from app.models.user import User, utcnow
from app.services.matching_service import find_nearby_donations
from app.services.qr_service import verify_qr_action

api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.route("/localities")
def list_localities():
    city = request.args.get("city", "").strip()
    q = Locality.query.filter_by(is_active=True)
    if city:
        q = q.filter(Locality.city.ilike(city))
    locs = q.order_by(Locality.city.asc(), Locality.name.asc()).all()
    return jsonify([
        {
            "id": loc.id,
            "name": loc.name,
            "city": loc.city,
            "state": loc.state,
            "pincode": loc.pincode,
            "latitude": loc.latitude,
            "longitude": loc.longitude,
        }
        for loc in locs
    ])


@api_bp.route("/donations/map")
def map_donations():
    """Return privacy-safe locality-level markers for Leaflet Mysuru map."""
    city = request.args.get("city", "Mysuru")
    locality = request.args.get("locality")
    category = request.args.get("category", "All")
    lat = request.args.get("lat", type=float)
    lng = request.args.get("lng", type=float)
    radius_km = request.args.get("radius_km", type=float)

    if current_user.is_authenticated and getattr(current_user, "is_demo", False):
        include_demo_flag = True
    elif Donation.query.filter(Donation.is_deleted.is_(False), Donation.is_demo.is_(False)).count() > 0:
        include_demo_flag = False
    else:
        include_demo_flag = True

    matches = find_nearby_donations(
        city=city,
        locality=locality or None,
        category=category,
        user_lat=lat,
        user_lng=lng,
        radius_km=radius_km,
        statuses=("Available", "Approved", "Requested", "Submitted"),
        include_demo=include_demo_flag,
    )
    return jsonify([
        {
            "id": m["donation"].id,
            "reference_code": m["donation"].reference_code,
            "title": m["donation"].title,
            "category": m["donation"].category,
            "quantity": f"{m['donation'].quantity_value:g} {m['donation'].quantity_unit}",
            "locality": m["donation"].locality,
            "city": m["donation"].city,
            "status": m["donation"].status,
            "distance_km": m["distance_km"],
            "latitude": m["latitude"],
            "longitude": m["longitude"],
        }
        for m in matches
    ])


@api_bp.route("/notifications/<int:notif_id>/read", methods=["POST"])
@login_required
def mark_notification_read(notif_id: int):
    notif = Notification.query.filter_by(id=notif_id, user_id=current_user.id).first_or_404()
    notif.is_read = True
    notif.read_at = utcnow()
    db.session.commit()
    return jsonify({"ok": True})


@api_bp.route("/qr/verify", methods=["POST"])
@login_required
def api_verify_qr():
    if current_user.role not in ("volunteer", "receiver", "admin"):
        return jsonify({"ok": False, "error": "Unauthorized role for QR verification."}), 403
    data = request.get_json(silent=True) or {}
    token = (data.get("token") or "").strip()
    action_type = data.get("action_type", "auto")
    res = verify_qr_action(token, current_user.id, action_type=action_type)
    if not res["ok"]:
        return jsonify(res), 400
    d = res["donation"]
    return jsonify({"ok": True, "stage": res["stage"], "status": d.status, "reference_code": d.reference_code, "message": res["message"]})


@api_bp.route("/analytics/summary")
@login_required
def analytics_summary():
    if current_user.role != "admin":
        return jsonify({"error": "Admin access required."}), 403

    cat_rows = (
        db.session.query(Donation.category, func.count(Donation.id))
        .filter(Donation.is_deleted.is_(False))
        .group_by(Donation.category)
        .all()
    )
    loc_rows = (
        db.session.query(Donation.locality, func.count(Donation.id))
        .filter(Donation.is_deleted.is_(False))
        .group_by(Donation.locality)
        .order_by(func.count(Donation.id).desc())
        .limit(10)
        .all()
    )
    status_rows = (
        db.session.query(Donation.status, func.count(Donation.id))
        .filter(Donation.is_deleted.is_(False))
        .group_by(Donation.status)
        .all()
    )
    # Monthly counts (last 6 months computed in Python for DB portability across MySQL & SQLite)
    donations = Donation.query.filter(Donation.is_deleted.is_(False)).all()
    monthly_counts = {}
    for d in donations:
        key = d.created_at.strftime("%b %Y")
        monthly_counts[key] = monthly_counts.get(key, 0) + 1

    users = User.query.filter(User.is_deleted.is_(False)).all()
    monthly_users = {}
    for u in users:
        key = u.created_at.strftime("%b %Y")
        monthly_users[key] = monthly_users.get(key, 0) + 1

    return jsonify({
        "categories": {"labels": [r[0] for r in cat_rows], "values": [int(r[1]) for r in cat_rows]},
        "localities": {"labels": [r[0] for r in loc_rows], "values": [int(r[1]) for r in loc_rows]},
        "statuses": {"labels": [r[0] for r in status_rows], "values": [int(r[1]) for r in status_rows]},
        "monthly_donations": {"labels": list(monthly_counts.keys()), "values": list(monthly_counts.values())},
        "monthly_registrations": {"labels": list(monthly_users.keys()), "values": list(monthly_users.values())},
    })


@api_bp.route("/admin/live-feed")
@login_required
def admin_live_feed():
    if current_user.role != "admin":
        return jsonify({"error": "Admin access required."}), 403
    latest = Donation.query.filter_by(is_deleted=False).order_by(Donation.updated_at.desc()).limit(8).all()
    return jsonify([
        {
            "id": d.id,
            "reference_code": d.reference_code,
            "title": d.title,
            "category": d.category,
            "locality": d.locality,
            "status": d.status,
            "is_demo": d.is_demo,
            "updated_at": d.updated_at.strftime("%d-%m-%Y %I:%M %p"),
        }
        for d in latest
    ])
