import os
from app import create_app
from app.extensions import db
from app.services.matching_service import seed_mysuru_localities

app = create_app(os.getenv("FLASK_ENV", "development"))


def bootstrap_local_db():
    """Ensure tables, Mysuru localities, and demo admin exist on local dev startup."""
    with app.app_context():
        db.create_all()
        seed_mysuru_localities()
        if app.config.get("DEBUG"):
            from app.services.demo_seed_service import ensure_demo_admin
            ensure_demo_admin()


if __name__ == "__main__":
    bootstrap_local_db()
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=app.config.get("DEBUG", True))
