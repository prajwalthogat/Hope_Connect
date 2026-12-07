import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
from flask import Flask, render_template, session, g
from flask_login import current_user
from sqlalchemy import inspect
from werkzeug.middleware.proxy_fix import ProxyFix
from config import CONFIG_MAP
from app.extensions import db, migrate, login_manager, csrf, mail, limiter
from app.services.i18n_service import translate
from app.services.matching_service import seed_mysuru_localities
from app.utils.helpers import format_ist_date


def create_app(config_name: str | None = None) -> Flask:
    flask_app = Flask(__name__, instance_relative_config=True)

    env = config_name or os.getenv("FLASK_ENV", "development")
    cfg_cls = CONFIG_MAP.get(env, CONFIG_MAP["default"])
    flask_app.config.from_object(cfg_cls)
    if hasattr(cfg_cls, "init_app"):
        cfg_cls.init_app(flask_app)

    # Respect reverse proxy headers (Render, Railway, Nginx, Cloudflare)
    flask_app.wsgi_app = ProxyFix(flask_app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    # Ensure required directories exist (gracefully handle read-only filesystems)
    for key in ("INSTANCE_PATH", "PUBLIC_UPLOAD_FOLDER", "PRIVATE_UPLOAD_FOLDER", "QR_FOLDER", "CERTIFICATE_FOLDER", "LOG_FOLDER"):
        try:
            Path(flask_app.config[key]).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    # Initialize extensions
    db.init_app(flask_app)
    migrate.init_app(flask_app, db)
    login_manager.init_app(flask_app)
    csrf.init_app(flask_app)
    mail.init_app(flask_app)
    limiter.init_app(flask_app)

    # Import models so SQLAlchemy & Flask-Migrate discover all tables
    import app.models  # noqa: F401

    # Register blueprints
    from app.blueprints.public import public_bp
    from app.blueprints.auth import auth_bp
    from app.blueprints.donor import donor_bp
    from app.blueprints.receiver import receiver_bp
    from app.blueprints.volunteer import volunteer_bp
    from app.blueprints.admin import admin_bp
    from app.blueprints.api import api_bp
    from app.blueprints.demo import demo_bp

    flask_app.register_blueprint(public_bp)
    flask_app.register_blueprint(auth_bp)
    flask_app.register_blueprint(donor_bp)
    flask_app.register_blueprint(receiver_bp)
    flask_app.register_blueprint(volunteer_bp)
    flask_app.register_blueprint(admin_bp)
    flask_app.register_blueprint(api_bp)
    flask_app.register_blueprint(demo_bp)

    # Security headers
    @flask_app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(self), camera=(self)")
        if flask_app.config.get("SESSION_COOKIE_SECURE"):
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @flask_app.before_request
    def set_active_language():
        lang = session.get("lang")
        if not lang and current_user.is_authenticated:
            lang = current_user.language_pref
        if lang not in flask_app.config["SUPPORTED_LANGUAGES"]:
            lang = flask_app.config["DEFAULT_LANGUAGE"]
        g.lang = lang

    @flask_app.context_processor
    def inject_globals():
        lang = getattr(g, "lang", "en")
        unread_count = 0
        try:
            if current_user.is_authenticated:
                from app.models.operations import Notification
                unread_count = Notification.query.filter_by(
                    user_id=current_user.id, channel="in_app", is_read=False
                ).count()
        except Exception:
            unread_count = 0

        def t(key: str, default: str | None = None) -> str:
            return translate(key, lang=lang, default=default)

        return {
            "t": t,
            "current_lang": lang,
            "format_ist_date": format_ist_date,
            "unread_notifications_count": unread_count,
        }

    # Error handlers
    @flask_app.errorhandler(403)
    def forbidden(_e):
        return render_template("errors/403.html"), 403

    @flask_app.errorhandler(404)
    def not_found(_e):
        return render_template("errors/404.html"), 404

    @flask_app.errorhandler(429)
    def rate_limited(_e):
        return render_template("errors/429.html"), 429

    @flask_app.errorhandler(500)
    def server_error(err):
        flask_app.logger.exception("Unhandled 500 error: %s", err)
        try:
            db.session.rollback()
        except Exception:
            pass
        raw_msg = str(err)
        # Never leak DB connection strings or passwords in error display
        if "://" in raw_msg:
            raw_msg = "Database connection or schema error. Check DATABASE_URL and Vercel logs."
        error_hint = f"{type(err).__name__}: {raw_msg[:180]}"
        return render_template("errors/500.html", error_hint=error_hint), 500

    # Logging (stdout on serverless/read-only hosts, rotating file locally)
    if not flask_app.testing:
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        try:
            log_file = Path(flask_app.config["LOG_FOLDER"]) / "hopeconnect.log"
            handler = RotatingFileHandler(log_file, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8")
        except OSError:
            handler = logging.StreamHandler()
        handler.setFormatter(formatter)
        handler.setLevel(logging.INFO)
        if not flask_app.logger.handlers:
            flask_app.logger.addHandler(handler)
        flask_app.logger.setLevel(logging.INFO)

    flask_app._db_ready = False

    def _ensure_db_ready():
        if flask_app.testing or flask_app._db_ready:
            return
        for key in ("INSTANCE_PATH", "PUBLIC_UPLOAD_FOLDER", "PRIVATE_UPLOAD_FOLDER", "QR_FOLDER", "CERTIFICATE_FOLDER", "LOG_FOLDER"):
            Path(flask_app.config[key]).mkdir(parents=True, exist_ok=True)
        inspector = inspect(db.engine)
        if not inspector.has_table("users"):
            db.create_all()
            seed_mysuru_localities()
            from app.services.demo_seed_service import ensure_demo_admin
            ensure_demo_admin()
            if not (os.getenv("VERCEL") or os.getenv("VERCEL_ENV")) and os.getenv("AUTO_SEED_DEMO", "True").lower() == "true":
                from app.services.demo_seed_service import seed_demo_data
                seed_demo_data()
        flask_app._db_ready = True

    @flask_app.before_request
    def ensure_db_on_request():
        if not flask_app.testing and not flask_app._db_ready:
            try:
                _ensure_db_ready()
            except Exception as exc:
                try:
                    db.session.rollback()
                except Exception:
                    pass
                flask_app.logger.exception("DB init on request failed: %s", exc)

    if not flask_app.testing:
        with flask_app.app_context():
            try:
                _ensure_db_ready()
            except Exception as exc:
                try:
                    db.session.rollback()
                except Exception:
                    pass
                flask_app.logger.warning("Startup DB auto-init skipped or deferred: %s", exc)

    # CLI commands
    @flask_app.cli.command("init-db")
    def init_db_command():
        """Create database tables and seed official Mysuru localities."""
        db.create_all()
        added = seed_mysuru_localities()
        print(f"Database initialized. Added {added} Mysuru localities.")

    @flask_app.cli.command("create-admin")
    def create_admin_command():
        """Create an initial HopeConnect Mysuru Administrator via interactive prompt or env."""
        from app.models.user import User
        from app.models.operations import NotificationPreference
        from app.utils.helpers import normalize_indian_phone

        email = os.getenv("ADMIN_EMAIL") or input("Admin Email: ").strip().lower()
        name = os.getenv("ADMIN_NAME") or input("Full Name: ").strip()
        phone = os.getenv("ADMIN_PHONE") or input("Phone (+91): ").strip()
        password = os.getenv("ADMIN_PASSWORD") or input("Password (min 8 chars): ").strip()

        if User.query.filter_by(email=email).first():
            print(f"Admin with email {email} already exists.")
            return
        admin_user = User(
            email=email,
            role="admin",
            full_name=name,
            phone=normalize_indian_phone(phone),
            is_email_verified=True,
        )
        admin_user.set_password(password)
        db.session.add(admin_user)
        db.session.flush()
        db.session.add(NotificationPreference(user_id=admin_user.id))
        db.session.commit()
        print(f"Administrator {email} created successfully.")

    @flask_app.cli.command("seed-demo")
    def seed_demo_command():
        """Seed demo admin, 15 donors, 15 organizations, 20 donations, 10 requests."""
        from app.services.demo_seed_service import seed_demo_data
        db.create_all()
        res = seed_demo_data()
        print(f"Demo data seeded: {res}")

    @flask_app.cli.command("clear-demo")
    def clear_demo_command():
        """Purge all demonstration records (is_demo=True) before production."""
        from app.services.demo_seed_service import clear_demo_data
        res = clear_demo_data(keep_demo_admin=False)
        print(f"Demo records purged: {res}")

    @flask_app.cli.command("reset-demo")
    def reset_demo_command():
        """Reset all demonstration records cleanly without touching real records."""
        from app.services.demo_seed_service import reset_demo_data
        res = reset_demo_data()
        print(f"Demo records reset: {res}")

    return flask_app
