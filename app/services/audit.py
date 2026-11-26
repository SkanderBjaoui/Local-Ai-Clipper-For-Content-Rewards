from __future__ import annotations

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import AuditLog


def log_action(db: Session, user_id: int | None, action: str, target_type: str | None = None,
               target_id: int | str | None = None, request: Request | None = None, ip: str | None = None) -> None:
    if ip is None and request is not None and request.client:
        ip = request.client.host
    db.add(AuditLog(user_id=user_id, action=action, target_type=target_type,
                    target_id=None if target_id is None else str(target_id), ip_address=ip))
    db.commit()
