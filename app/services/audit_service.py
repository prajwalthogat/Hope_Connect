import json
from flask import request, has_request_context
from app.extensions import db
from app.models.operations import AuditLog


def log_audit(
    action: str,
    target_type: str,
    target_id=None,
    actor_id: int | None = None,
    details: dict | None = None,
    commit: bool = False,
) -> AuditLog:
    """Record an administrative or security-sensitive action in audit_logs."""
    ip_address = None
    user_agent = None
    if has_request_context():
        forwarded = request.headers.get("X-Forwarded-For", "")
        ip_address = forwarded.split(",")[0].strip() if forwarded else request.remote_addr
        user_agent = (request.headers.get("User-Agent") or "")[:255]

    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        details_json=json.dumps(details or {}, ensure_ascii=False),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.session.add(entry)
    if commit:
        db.session.commit()
    return entry
