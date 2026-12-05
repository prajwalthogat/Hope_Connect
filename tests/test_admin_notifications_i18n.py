from app.models.operations import AuditLog, Locality, Notification
from app.models.user import User, Receiver
from app.services.notification_service import notify_user
from tests.conftest import login_as


def test_admin_controls_locality_audit_and_notifications(client, app, users_fixture):
    with app.app_context():
        notify_user(users_fixture["donor_user_id"], "Test Alert", "Notification body", commit=True)
        assert Notification.query.filter_by(user_id=users_fixture["donor_user_id"]).count() == 1

    login_as(client, "admin@mysuru.org", "AdminPass123!")

    # Admin adds expansion locality (Nanjangud)
    resp = client.post(
        "/admin/localities",
        data={
            "action": "add",
            "name": "Nanjangud Town",
            "city": "Nanjangud",
            "state": "Karnataka",
            "pincode": "571301",
            "latitude": "12.1200",
            "longitude": "76.6800",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    with app.app_context():
        assert Locality.query.filter_by(name="Nanjangud Town", city="Nanjangud").first() is not None
        assert AuditLog.query.filter_by(action="locality_added").first() is not None

    # Analytics & CSV report endpoints
    assert client.get("/api/analytics/summary").status_code == 200
    csv_resp = client.get("/admin/reports/export-csv")
    assert csv_resp.status_code == 200
    assert b"Ref,Title,Qty" in csv_resp.data


def test_multilingual_kannada_and_hindi_switch(client):
    r_kn = client.get("/set-language/kn", follow_redirects=True)
    assert r_kn.status_code == 200
    assert "ಮೈಸೂರು".encode("utf-8") in r_kn.data

    r_hi = client.get("/set-language/hi", follow_redirects=True)
    assert r_hi.status_code == 200
    assert "मैसूरु".encode("utf-8") in r_hi.data
