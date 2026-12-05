# HopeConnect – Mysuru
**AI-Powered Food & Essential Donation Ecosystem**

> *"Connecting Kindness. Reducing Waste. Changing Lives."*  
> *"ಒಳ್ಳೆಯತನವನ್ನು ಸಂಪರ್ಕಿಸಿ, ಆಹಾರ ವ್ಯರ್ಥವನ್ನು ತಡೆದು, ಬದುಕಿನಲ್ಲಿ ಬದಲಾವಣೆ ತರೋಣ."*

HopeConnect is a location-aware social-impact web platform built specifically for **Mysuru, Karnataka, India** (IST / `Asia/Kolkata`, INR `₹`, `+91` phone normalization, `DD-MM-YYYY` dates, English/Kannada/Hindi multilingual UI) with a modular architecture ready to expand across Mandya, Nanjangud, Srirangapatna, Hunsur, and Karnataka.

---

## Core Features Implemented

- **4-Role RBAC Architecture**: Separate dashboards & strict role guards for **Donor**, **Receiver (NGO/Trust/Orphanage/Old-Age Home/Shelter)**, **Volunteer**, and **Admin**.
- **Mandatory Organization Verification**: Receiver organizations upload registration documents (stored in private non-public storage) and must be verified by an Admin before claiming donations.
- **Mysuru Geolocation & Proximity Matching**: 18 seeded Mysuru localities (`Vijayanagar`, `Kuvempunagar`, `Saraswathipuram`, `Jayalakshmipuram`, `Hebbal`, `Hootagalli`, `Bogadi`, `Bannimantap`, `Gokulam`, `Siddhartha Layout`, `N.R. Mohalla`, `Rajiv Nagar`, `Udayagiri`, `Dattagalli`, `Chamundipuram`, `Nazarbad`, `Lakshmipuram`, `Yadavagiri`) with Leaflet + OpenStreetMap discovery, Haversine distance sorting, and Admin locality expansion.
- **Atomic Duplicate-Acceptance Prevention**: Conditional versioned DB updates prevent two organizations from claiming the same donation concurrently.
- **AI-Assisted Food Assessment (`app/services/ai_assessment.py`)**:
  - Integration-ready for a trained TensorFlow/Keras `.keras`/`.h5` model + OpenCV preprocessing via `AI_FOOD_MODEL_PATH`.
  - When no trained model is configured, uses an honest, clearly labeled CV visual-indicator baseline (`heuristic_untrained`) and **never** certifies food as safe based solely on an image—preparation time, expiry, storage conditions, and admin verification remain mandatory.
- **QR Handover Verification**: Generates unique SHA-256 hashed QR tokens and PNGs for accepted donations, verifying pickup and delivery without duplicate confirmations.
- **Digital PDF Impact Certificates**: Generated via `fpdf2` exclusively for `Completed` donations with embedded QR verification links (`/verify/certificate/<code>`).
- **Notifications**: In-app notifications, Flask-Mail email, Twilio SMS, and optional WhatsApp Business Cloud API with per-user preferences.
- **Security**: CSRF protection, Werkzeug password hashing, Pillow image magic-byte & EXIF-stripping validation, private document isolation, security response headers, rate limiting, and immutable `audit_logs`.

---

## Quick Local Setup (Windows / Linux)

1. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```
2. **Configure environment**:
   Copy `.env.example` to `.env` and set `SECRET_KEY`, `DATABASE_URL`, and optional Mail/Twilio/AI credentials.
   - For **MySQL**: `DATABASE_URL=mysql+pymysql://user:password@localhost:3306/hopeconnect?charset=utf8mb4`
   - In `development`, if `DATABASE_URL` is omitted, HopeConnect uses local SQLite at `instance/hopeconnect_dev.db`.
3. **Initialize database & seed Mysuru localities**:
   ```bash
   flask --app run.py init-db
   flask --app run.py create-admin
   ```
4. **Run locally**:
   ```bash
   python run.py
   ```
   Open `http://127.0.0.1:5000` (health check at `/health`).

---

## Production Deployment (Docker + Gunicorn + MySQL)

1. Copy `.env.example` to `.env` and configure strong `SECRET_KEY`, `MYSQL_PASSWORD`, `MYSQL_ROOT_PASSWORD`, and SMTP/Twilio keys.
2. Launch the stack:
   ```bash
   docker compose up -d --build
   ```
3. Initialize schema and admin inside the web container:
   ```bash
   docker compose exec web flask --app wsgi.py init-db
   docker compose exec web flask --app wsgi.py create-admin
   ```
4. Place a TLS reverse proxy (Nginx / Caddy / Cloudflare) in front of port `8000` for HTTPS enforcement.
5. Schedule MySQL backups using `scripts/backup_db.sh`.

---

## Training & Enabling the Keras Food Model (Optional)

To upgrade from the `heuristic_untrained` baseline to a neural classifier:
1. Prepare a labeled food freshness dataset with 3 classes: `Appears Fresh`, `Uncertain`, `Visible Spoilage Indicators`.
2. Fine-tune a `MobileNetV2` / `EfficientNetB0` classifier (`224x224x3`, normalized `[0, 1]`) and export `food_freshness.keras`.
3. Install `tensorflow` & `opencv-python-headless` (recommended Python 3.11/3.12 in Docker) and set `AI_FOOD_MODEL_PATH=/path/to/food_freshness.keras`.

---

## Running Tests

```bash
pytest -v
```
