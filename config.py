import os
import tempfile
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

IS_VERCEL = bool(os.getenv("VERCEL") or os.getenv("VERCEL_ENV"))
IS_READONLY_HOST = IS_VERCEL or (not os.access(BASE_DIR, os.W_OK))
WRITABLE_ROOT = (Path(tempfile.gettempdir()) / "hopeconnect") if IS_READONLY_HOST else BASE_DIR


def _normalize_db_url(raw_url: str | None) -> str:
    if not raw_url:
        return ""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    if url.startswith("mysql://"):
        return "mysql+pymysql://" + url[len("mysql://"):]
    return url


class Config:
    """Base configuration for HopeConnect Mysuru."""

    APP_NAME = os.getenv("APP_NAME", "HopeConnect")
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-in-production-hopeconnect-mysuru-2026")

    # Mysuru-First Regional Defaults
    DEFAULT_COUNTRY = os.getenv("DEFAULT_COUNTRY", "India")
    DEFAULT_STATE = os.getenv("DEFAULT_STATE", "Karnataka")
    DEFAULT_CITY = os.getenv("DEFAULT_CITY", "Mysuru")
    CURRENCY_CODE = "INR"
    CURRENCY_SYMBOL = "₹"
    TIMEZONE = os.getenv("TIMEZONE", "Asia/Kolkata")
    DATE_FORMAT = "%d-%m-%Y"
    DATETIME_FORMAT = "%d-%m-%Y %I:%M %p"
    PHONE_COUNTRY_CODE = "+91"
    DEFAULT_LANGUAGE = "en"
    SUPPORTED_LANGUAGES = ("en", "kn", "hi")

    # Map defaults (Mysuru city center)
    MYSURU_CENTER_LAT = 12.2958
    MYSURU_CENTER_LNG = 76.6394
    MYSURU_DEFAULT_RADIUS_KM = 15.0

    # Database
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
    }

    # Security & Sessions
    WTF_CSRF_ENABLED = os.getenv("WTF_CSRF_ENABLED", "True").lower() == "true"
    WTF_CSRF_TIME_LIMIT = 3600
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "False").lower() == "true"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_DURATION = timedelta(days=7)
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)

    # Uploads (uses /tmp on read-only serverless hosts like Vercel)
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH_MB", "10")) * 1024 * 1024
    INSTANCE_PATH = WRITABLE_ROOT / "instance"
    PUBLIC_UPLOAD_FOLDER = INSTANCE_PATH / "uploads" / "public"
    PRIVATE_UPLOAD_FOLDER = INSTANCE_PATH / "uploads" / "private"
    QR_FOLDER = INSTANCE_PATH / "qr_codes"
    CERTIFICATE_FOLDER = INSTANCE_PATH / "certificates"
    LOG_FOLDER = WRITABLE_ROOT / "logs"

    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
    ALLOWED_DOC_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}

    # Rate Limiting
    RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_DEFAULT = "200 per hour"

    # Mail (Flask-Mail)
    MAIL_SERVER = os.getenv("MAIL_SERVER", "smtp.gmail.com")
    MAIL_PORT = int(os.getenv("MAIL_PORT", "587"))
    MAIL_USE_TLS = os.getenv("MAIL_USE_TLS", "True").lower() == "true"
    MAIL_USE_SSL = os.getenv("MAIL_USE_SSL", "False").lower() == "true"
    MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
    MAIL_DEFAULT_SENDER = os.getenv("MAIL_DEFAULT_SENDER", "HopeConnect Mysuru <noreply@hopeconnect.org.in>")

    # Twilio SMS
    TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
    TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
    TWILIO_FROM_NUMBER = os.getenv("TWILIO_FROM_NUMBER", "")

    # Optional WhatsApp Business Cloud API
    WHATSAPP_API_TOKEN = os.getenv("WHATSAPP_API_TOKEN", "")
    WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")

    # AI Food Assessment
    AI_FOOD_MODEL_PATH = os.getenv("AI_FOOD_MODEL_PATH", "")
    AI_MODEL_INPUT_SIZE = int(os.getenv("AI_MODEL_INPUT_SIZE", "224"))


class DevelopmentConfig(Config):
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = _normalize_db_url(os.getenv("DATABASE_URL")) or (
        f"sqlite:///{(BASE_DIR / 'instance' / 'hopeconnect_dev.db').as_posix()}"
    )


class TestingConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
    SQLALCHEMY_DATABASE_URI = os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")
    SQLALCHEMY_ENGINE_OPTIONS = {}


class ProductionConfig(Config):
    DEBUG = False
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "False").lower() == "true"
    REMEMBER_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "False").lower() == "true"
    AUTO_SEED_DEMO = os.getenv("AUTO_SEED_DEMO", "True").lower() == "true"

    SQLALCHEMY_DATABASE_URI = _normalize_db_url(os.getenv("DATABASE_URL")) or (
        f"sqlite:///{(WRITABLE_ROOT / 'instance' / 'hopeconnect.db').as_posix()}"
    )

    @classmethod
    def init_app(cls, app):
        if not os.getenv("DATABASE_URL"):
            app.logger.warning("DATABASE_URL not set; using local SQLite at instance/hopeconnect.db.")
        if os.getenv("SECRET_KEY", "").startswith("dev-only") or len(app.config["SECRET_KEY"]) < 32:
            app.logger.warning("Using fallback SECRET_KEY; set a strong >=32-char SECRET_KEY in production .env.")


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
