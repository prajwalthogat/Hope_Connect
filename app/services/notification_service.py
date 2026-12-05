import requests
from flask import current_app
from flask_mail import Message
from app.extensions import db, mail
from app.models.operations import Notification, NotificationPreference
from app.models.user import User, utcnow

try:
    from twilio.rest import Client as TwilioClient
    HAS_TWILIO = True
except ImportError:
    HAS_TWILIO = False


def get_or_create_preferences(user_id: int) -> NotificationPreference:
    pref = NotificationPreference.query.filter_by(user_id=user_id).first()
    if not pref:
        pref = NotificationPreference(user_id=user_id)
        db.session.add(pref)
        db.session.flush()
    return pref


def send_email_notification(to_email: str, subject: str, body: str) -> str:
    username = current_app.config.get("MAIL_USERNAME", "")
    password = current_app.config.get("MAIL_PASSWORD", "")
    if not username or not password:
        return "skipped_unconfigured"
    try:
        msg = Message(subject=subject, recipients=[to_email], body=body)
        mail.send(msg)
        return "sent"
    except Exception as exc:
        current_app.logger.warning("Email delivery failed for %s: %s", to_email, exc)
        return "failed"


def send_sms_notification(to_phone: str, body: str) -> str:
    sid = current_app.config.get("TWILIO_ACCOUNT_SID", "")
    token = current_app.config.get("TWILIO_AUTH_TOKEN", "")
    from_num = current_app.config.get("TWILIO_FROM_NUMBER", "")
    if not (HAS_TWILIO and sid and token and from_num and to_phone):
        return "skipped_unconfigured"
    try:
        client = TwilioClient(sid, token)
        client.messages.create(body=body, from_=from_num, to=to_phone)
        return "sent"
    except Exception as exc:
        current_app.logger.warning("Twilio SMS delivery failed for %s: %s", to_phone, exc)
        return "failed"


def send_whatsapp_notification(to_phone: str, body: str) -> str:
    token = current_app.config.get("WHATSAPP_API_TOKEN", "")
    phone_id = current_app.config.get("WHATSAPP_PHONE_NUMBER_ID", "")
    if not (token and phone_id and to_phone):
        return "skipped_unconfigured"
    clean_phone = to_phone.replace("+", "").replace(" ", "")
    url = f"https://graph.facebook.com/v19.0/{phone_id}/messages"
    try:
        resp = requests.post(
            url,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={
                "messaging_product": "whatsapp",
                "to": clean_phone,
                "type": "text",
                "text": {"body": body},
            },
            timeout=6,
        )
        return "sent" if resp.ok else "failed"
    except Exception as exc:
        current_app.logger.warning("WhatsApp API delivery failed for %s: %s", to_phone, exc)
        return "failed"


def notify_user(
    user_id: int,
    title: str,
    message: str,
    category: str = "donation",
    link_url: str | None = None,
    commit: bool = False,
) -> Notification | None:
    """Create in-app notification and dispatch enabled Email/SMS/WhatsApp channels."""
    user = db.session.get(User, user_id)
    if not user or user.is_deleted:
        return None

    pref = get_or_create_preferences(user.id)

    notif = None
    if pref.in_app_enabled:
        notif = Notification(
            user_id=user.id,
            title=title[:180],
            message=message,
            category=category,
            link_url=link_url,
            channel="in_app",
            delivery_status="sent",
        )
        db.session.add(notif)

    if pref.email_enabled and user.email:
        status = send_email_notification(user.email, f"[HopeConnect Mysuru] {title}", message)
        if status != "skipped_unconfigured":
            db.session.add(
                Notification(
                    user_id=user.id,
                    title=title[:180],
                    message=message,
                    category=category,
                    link_url=link_url,
                    channel="email",
                    delivery_status=status,
                    is_read=True,
                    read_at=utcnow(),
                )
            )

    if pref.sms_enabled and user.phone:
        status = send_sms_notification(user.phone, f"HopeConnect: {title} - {message[:120]}")
        if status != "skipped_unconfigured":
            db.session.add(
                Notification(
                    user_id=user.id,
                    title=title[:180],
                    message=message,
                    category=category,
                    link_url=link_url,
                    channel="sms",
                    delivery_status=status,
                    is_read=True,
                    read_at=utcnow(),
                )
            )

    if pref.whatsapp_enabled and user.phone:
        status = send_whatsapp_notification(user.phone, f"HopeConnect Mysuru\n{title}\n{message}")
        if status != "skipped_unconfigured":
            db.session.add(
                Notification(
                    user_id=user.id,
                    title=title[:180],
                    message=message,
                    category=category,
                    link_url=link_url,
                    channel="whatsapp",
                    delivery_status=status,
                    is_read=True,
                    read_at=utcnow(),
                )
            )

    if commit:
        db.session.commit()
    return notif
