"""Mission repository for missions, mission_files, and mission_messages."""

from __future__ import annotations

from decimal import Decimal
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Mission, MissionFile, MissionMessage


class MissionRepository:
    """Data access methods for missions and their child files/messages."""

    @staticmethod
    def create_mission(
        session: Session,
        *,
        mission_code: str,
        station_id: int,
        user_id: int,
        title: str,
        category: str,
        location: Optional[str] = None,
        latitude: Optional[Decimal] = None,
        longitude: Optional[Decimal] = None,
        priority: str = "NORMAL",
        status: str = "RECEIVING",
        description: Optional[str] = None,
    ) -> Mission:
        """Create a new mission record."""
        mission = Mission(
            mission_code=mission_code.strip(),
            station_id=station_id,
            user_id=user_id,
            title=title.strip(),
            category=category.strip(),
            location=location,
            latitude=latitude,
            longitude=longitude,
            priority=priority,
            status=status,
            description=description,
        )
        session.add(mission)
        session.flush()
        return mission

    @staticmethod
    def get_by_code(session: Session, mission_code: str) -> Optional[Mission]:
        """Fetch a mission by its unique mission_code."""
        stmt = select(Mission).where(Mission.mission_code == mission_code.strip())
        return session.scalar(stmt)

    @staticmethod
    def list_missions(
        session: Session,
        *,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        limit: int = 100,
    ) -> List[Mission]:
        """List missions with optional status/priority filters, newest first."""
        stmt = select(Mission)
        if status is not None:
            stmt = stmt.where(Mission.status == status)
        if priority is not None:
            stmt = stmt.where(Mission.priority == priority)
        stmt = stmt.order_by(Mission.created_at.desc()).limit(limit)
        return list(session.scalars(stmt).all())

    @staticmethod
    def update_status(
        session: Session,
        mission_code: str,
        status: str,
        command_note: Optional[str] = None,
    ) -> Optional[Mission]:
        """Update mission status and optional commander note."""
        mission = MissionRepository.get_by_code(session, mission_code)
        if mission is None:
            return None
        mission.status = status
        if command_note is not None:
            mission.command_note = command_note
        session.flush()
        return mission

    @staticmethod
    def add_file(
        session: Session,
        *,
        mission_id: int,
        original_name: str,
        stored_path: str,
        file_size: int,
        sha256_expected: str,
        file_role: str = "ORIGINAL",
        mime_type: str = "application/octet-stream",
        total_chunks: int = 0,
    ) -> MissionFile:
        """Attach a file metadata record to an existing mission."""
        mission_file = MissionFile(
            mission_id=mission_id,
            file_role=file_role,
            original_name=original_name,
            stored_path=stored_path,
            file_size=file_size,
            mime_type=mime_type,
            sha256_expected=sha256_expected,
            total_chunks=total_chunks,
        )
        session.add(mission_file)
        session.flush()
        return mission_file

    @staticmethod
    def add_message(
        session: Session,
        *,
        mission_id: int,
        sender_user_id: int,
        sender_role: str,
        content: str,
    ) -> MissionMessage:
        """Append a two-way dispatch message to a mission."""
        msg = MissionMessage(
            mission_id=mission_id,
            sender_user_id=sender_user_id,
            sender_role=sender_role,
            content=content,
        )
        session.add(msg)
        session.flush()
        return msg
