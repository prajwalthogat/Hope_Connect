import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

os.environ.setdefault("FLASK_ENV", "production")

from app import create_app  # noqa: E402

flask_app = create_app(os.getenv("FLASK_ENV", "production"))


class VercelPathFixMiddleware:
    """Normalize PATH_INFO when Vercel rewrites '/' to '/api/index'."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "/")
        if path in ("/api/index", "/api/index.py", ""):
            orig = (
                environ.get("HTTP_X_ORIGINAL_URL")
                or environ.get("HTTP_X_FORWARDED_URI")
                or environ.get("REQUEST_URI")
                or "/"
            )
            orig_path = orig.split("?", 1)[0]
            if orig_path in ("/api/index", "/api/index.py", ""):
                orig_path = "/"
            environ["PATH_INFO"] = orig_path
        return self.wsgi_app(environ, start_response)


flask_app.wsgi_app = VercelPathFixMiddleware(flask_app.wsgi_app)
app = flask_app
