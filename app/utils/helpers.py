import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def normalize_indian_phone(phone: str | None) -> str:
    """Normalize phone numbers to +91XXXXXXXXXX format."""
    if not phone:
        return ""
    digits = re.sub(r"\D", "", phone)
    if digits.startswith("91") and len(digits) == 12:
        return f"+{digits}"
    if digits.startswith("0") and len(digits) == 11:
        return f"+91{digits[1:]}"
    if len(digits) == 10:
        return f"+91{digits}"
    return phone.strip()


def format_ist_date(dt: datetime | None, include_time: bool = False) -> str:
    """Format UTC naive/aware datetimes as DD-MM-YYYY (Asia/Kolkata)."""
    if not dt:
        return "-"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local_dt = dt.astimezone(IST)
    return local_dt.strftime("%d-%m-%Y %I:%M %p" if include_time else "%d-%m-%Y")


def parse_local_datetime(value: str | None) -> datetime | None:
    """Parse HTML datetime-local input (Asia/Kolkata) and convert to naive UTC."""
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M", "%d-%m-%Y"):
        try:
            local_dt = datetime.strptime(value.strip(), fmt).replace(tzinfo=IST)
            return local_dt.astimezone(timezone.utc).replace(tzinfo=None)
        except ValueError:
            continue
    return None
