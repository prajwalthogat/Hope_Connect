import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

os.environ.setdefault("FLASK_ENV", "production")

from app import create_app  # noqa: E402

app = create_app(os.getenv("FLASK_ENV", "production"))
