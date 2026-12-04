"""Audit log repository for recording system and operator events."""

from __future__ import annotations

from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import AuditLog


class AuditRepository:
    """Data access methods for the audit_logs table."""

    @staticmethod
    def log_action(
        session: Session,
        *,
        action: str,
        detail: Optional[str] = None,
        user_id: Optional[int] = None,
        station_id: Optional[int] = None,
    ) -> AuditLog:
        """Insert a new audit log entry."""
        entry = AuditLog(
            user_id=user_id,
            station_id=station_id,
            action=action.strip(),
            detail=detail,
        )
        session.add(entry)
        session.flush()
        return entry

    @staticmethod
    def list_recent(session: Session, limit: int = 50) -> List[AuditLog]:
        """Return the most recent audit log entries."""
        stmt = select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit)
        return list(session.scalars(stmt).all())
