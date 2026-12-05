from app.models.user import User, PasswordResetToken
from tests.conftest import login_as


def test_public_pages_and_health(client):
    assert client.get("/").status_code == 200
    assert client.get("/about").status_code == 200
    assert client.get("/how-it-works").status_code == 200
    assert client.get("/find-donations").status_code == 200
    assert client.get("/impact").status_code == 200
    assert client.get("/contact").status_code == 200
    health = client.get("/health")
    assert health.status_code == 200
    assert health.get_json()["status"] == "healthy"


def test_donor_registration_and_login(client, app):
    resp = client.post(
        "/auth/register?role=donor",
        data={
            "account_role": "donor",
            "donor-full_name": "Meera Rao",
            "donor-donor_type": "Individual",
            "donor-email": "meera@mysuru.in",
            "donor-phone": "9845012345",
            "donor-address": "10th Cross, Saraswathipuram",
            "donor-city": "Mysuru",
            "donor-locality": "Saraswathipuram",
            "donor-pincode": "570009",
            "donor-password": "Password123!",
            "donor-confirm_password": "Password123!",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/donor/dashboard" in resp.location

    with app.app_context():
        u = User.query.filter_by(email="meera@mysuru.in").first()
        assert u is not None
        assert u.phone == "+919845012345"
        assert u.role == "donor"


def test_password_reset_flow(client, app, users_fixture):
    resp = client.post("/auth/forgot-password", data={"email": "donor@mysuru.org"}, follow_redirects=True)
    assert resp.status_code == 200
    with app.app_context():
        tok = PasswordResetToken.query.filter_by(user_id=users_fixture["donor_user_id"]).first()
        assert tok is not None


def test_rbac_role_permissions(client, users_fixture):
    # Unauthenticated redirects to login
    assert client.get("/admin/dashboard").status_code == 302

    # Donor cannot access admin, receiver, or volunteer dashboards
    login_as(client, "donor@mysuru.org", "DonorPass123!")
    assert client.get("/donor/dashboard").status_code == 200
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/receiver/dashboard").status_code == 403
    assert client.get("/volunteer/dashboard").status_code == 403

    # Receiver cannot access donor or admin
    client.post("/auth/logout")
    login_as(client, "ngo1@mysuru.org", "ReceiverPass123!")
    assert client.get("/receiver/dashboard").status_code == 200
    assert client.get("/donor/dashboard").status_code == 403
    assert client.get("/admin/dashboard").status_code == 403
