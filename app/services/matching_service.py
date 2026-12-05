import math
from app.extensions import db
from app.models.donation import Donation
from app.models.operations import Locality
from app.models.user import Receiver

# Official Mysuru Launch Localities (searchable location suggestions)
MYSURU_SEED_LOCALITIES = [
    {"name": "Vijayanagar", "pincode": "570017", "latitude": 12.3324, "longitude": 76.6152},
    {"name": "Kuvempunagar", "pincode": "570023", "latitude": 12.2869, "longitude": 76.6258},
    {"name": "Saraswathipuram", "pincode": "570009", "latitude": 12.3016, "longitude": 76.6331},
    {"name": "Jayalakshmipuram", "pincode": "570012", "latitude": 12.3189, "longitude": 76.6238},
    {"name": "Hebbal", "pincode": "570016", "latitude": 12.3532, "longitude": 76.6126},
    {"name": "Hootagalli", "pincode": "570018", "latitude": 12.3627, "longitude": 76.5829},
    {"name": "Bogadi", "pincode": "570026", "latitude": 12.3055, "longitude": 76.5974},
    {"name": "Bannimantap", "pincode": "570015", "latitude": 12.3338, "longitude": 76.6548},
    {"name": "Gokulam", "pincode": "570002", "latitude": 12.3264, "longitude": 76.6255},
    {"name": "Siddhartha Layout", "pincode": "570011", "latitude": 12.2994, "longitude": 76.6801},
    {"name": "N.R. Mohalla", "pincode": "570007", "latitude": 12.3257, "longitude": 76.6637},
    {"name": "Rajiv Nagar", "pincode": "570019", "latitude": 12.3371, "longitude": 76.6789},
    {"name": "Udayagiri", "pincode": "570019", "latitude": 12.3262, "longitude": 76.6775},
    {"name": "Dattagalli", "pincode": "570022", "latitude": 12.2751, "longitude": 76.6128},
    {"name": "Chamundipuram", "pincode": "570004", "latitude": 12.2921, "longitude": 76.6478},
    {"name": "Nazarbad", "pincode": "570010", "latitude": 12.3077, "longitude": 76.6648},
    {"name": "Lakshmipuram", "pincode": "570004", "latitude": 12.3033, "longitude": 76.6442},
    {"name": "Yadavagiri", "pincode": "570020", "latitude": 12.3229, "longitude": 76.6401},
]


def seed_mysuru_localities() -> int:
    """Insert Mysuru searchable localities if not already present (idempotent)."""
    added = 0
    for item in MYSURU_SEED_LOCALITIES:
        exists = Locality.query.filter_by(name=item["name"], city="Mysuru").first()
        if not exists:
            db.session.add(
                Locality(
                    name=item["name"],
                    city="Mysuru",
                    state="Karnataka",
                    country="India",
                    pincode=item["pincode"],
                    latitude=item["latitude"],
                    longitude=item["longitude"],
                    is_active=True,
                )
            )
            added += 1
    if added:
        db.session.commit()
    return added


def haversine_km(lat1: float | None, lng1: float | None, lat2: float | None, lng2: float | None) -> float | None:
    """Compute great-circle distance in kilometers between two coordinates."""
    if None in (lat1, lng1, lat2, lng2):
        return None
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return round(2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)), 2)


def resolve_locality_coords(locality_name: str | None, city: str = "Mysuru") -> tuple[float, float]:
    """Return coordinates for a configured locality, falling back to Mysuru center."""
    if locality_name:
        loc = Locality.query.filter(
            Locality.name.ilike(locality_name.strip()),
            Locality.city.ilike(city.strip()),
            Locality.is_active.is_(True),
        ).first()
        if loc:
            return loc.latitude, loc.longitude
    return 12.2958, 76.6394


def find_nearby_donations(
    city: str | None = "Mysuru",
    locality: str | None = None,
    category: str | None = None,
    min_quantity: float | None = None,
    user_lat: float | None = None,
    user_lng: float | None = None,
    radius_km: float | None = None,
    query_text: str | None = None,
    statuses: tuple[str, ...] = ("Available", "Approved", "Requested"),
    include_demo: bool | None = False,
) -> list[dict]:
    """Discover donations filtered by Mysuru locality, category, quantity, and radius."""
    q = Donation.query.filter(
        Donation.is_deleted.is_(False),
        Donation.status.in_(statuses),
    )
    if include_demo is True:
        q = q.filter(Donation.is_demo.is_(True))
    elif include_demo is False:
        q = q.filter(Donation.is_demo.is_(False))
    if city:
        q = q.filter(Donation.city.ilike(city.strip()))
    if locality:
        q = q.filter(Donation.locality.ilike(f"%{locality.strip()}%"))
    if category and category.lower() != "all":
        q = q.filter(Donation.category == category)
    if min_quantity is not None:
        q = q.filter(Donation.quantity_value >= min_quantity)
    if query_text:
        like_term = f"%{query_text.strip()}%"
        q = q.filter(
            db.or_(
                Donation.title.ilike(like_term),
                Donation.description.ilike(like_term),
                Donation.locality.ilike(like_term),
                Donation.reference_code.ilike(like_term),
            )
        )

    donations = q.order_by(Donation.created_at.desc()).all()

    if user_lat is None or user_lng is None:
        if locality:
            user_lat, user_lng = resolve_locality_coords(locality, city or "Mysuru")

    results = []
    for d in donations:
        d_lat = d.latitude
        d_lng = d.longitude
        if d_lat is None or d_lng is None:
            d_lat, d_lng = resolve_locality_coords(d.locality, d.city)
        dist = haversine_km(user_lat, user_lng, d_lat, d_lng) if (user_lat is not None and user_lng is not None) else None
        if radius_km is not None and dist is not None and dist > radius_km:
            continue
        results.append(
            {
                "donation": d,
                "distance_km": dist,
                "latitude": d_lat,
                "longitude": d_lng,
            }
        )

    if user_lat is not None and user_lng is not None:
        results.sort(key=lambda item: (item["distance_km"] if item["distance_km"] is not None else 9999.0))

    return results


def find_matching_receivers(donation: Donation, limit: int = 8) -> list[dict]:
    """
    Score and rank verified organizations for a donation based on:
    1. Proximity (distance in km)
    2. Category alignment
    3. Capacity / people_served vs estimated portions
    4. City/Locality match & active status
    """
    d_lat = donation.latitude
    d_lng = donation.longitude
    if d_lat is None or d_lng is None:
        d_lat, d_lng = resolve_locality_coords(donation.locality, donation.city)

    receivers = Receiver.query.filter(
        Receiver.verification_status == "verified",
        Receiver.city.ilike(donation.city),
    ).all()

    ranked = []
    for r in receivers:
        if not r.user or not r.user.is_active:
            continue
        r_lat = r.latitude
        r_lng = r.longitude
        if r_lat is None or r_lng is None:
            r_lat, r_lng = resolve_locality_coords(r.locality, r.city)
        dist = haversine_km(d_lat, d_lng, r_lat, r_lng) or 0.0

        score = 100.0
        # Distance penalty (4 pts per km, up to 50 pts)
        score -= min(dist * 4.0, 50.0)

        # Category fit (+20)
        prefs = [p.strip().lower() for p in (r.preferred_categories or "").split(",") if p.strip()]
        if not prefs or donation.category.lower() in prefs:
            score += 20.0

        # Same locality bonus (+15)
        if r.locality.strip().lower() == donation.locality.strip().lower():
            score += 15.0

        # Capacity alignment (+15 if organization serves enough people for portions)
        portions = donation.estimated_portions or int(donation.quantity_value or 1)
        if r.people_served >= portions:
            score += 15.0
        elif r.people_served >= max(1, portions // 2):
            score += 8.0

        ranked.append(
            {
                "receiver": r,
                "distance_km": dist,
                "match_score": round(max(0.0, min(100.0, score)), 1),
                "latitude": r_lat,
                "longitude": r_lng,
            }
        )

    ranked.sort(key=lambda x: (-x["match_score"], x["distance_km"]))
    return ranked[:limit]
