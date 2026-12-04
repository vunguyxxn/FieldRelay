"""Station repository for Field Station registration and heartbeat status."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Station


class StationRepository:
    """Data access methods for the stations table."""

    @staticmethod
    def upsert_station(
        session: Session,
        *,
        station_code: str,
        station_name: str,
        os_platform: str,
        last_ip: Optional[str] = None,
        status: str = "ONLINE",
    ) -> Station:
        """Insert a new station or update an existing station's metadata and status."""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        stmt = select(Station).where(Station.station_code == station_code.strip())
        station = session.scalar(stmt)
        if station is None:
            station = Station(
                station_code=station_code.strip(),
                station_name=station_name.strip(),
                os_platform=os_platform.strip(),
                last_ip=last_ip,
                status=status,
                last_seen_at=now,
            )
            session.add(station)
        else:
            station.station_name = station_name.strip()
            station.os_platform = os_platform.strip()
            if last_ip is not None:
                station.last_ip = last_ip
            station.status = status
            station.last_seen_at = now
        session.flush()
        return station

    @staticmethod
    def update_status(
        session: Session,
        station_code: str,
        status: str,
        last_ip: Optional[str] = None,
    ) -> Optional[Station]:
        """Update status and last_seen_at for an existing station."""
        stmt = select(Station).where(Station.station_code == station_code.strip())
        station = session.scalar(stmt)
        if station is None:
            return None
        station.status = status
        if last_ip is not None:
            station.last_ip = last_ip
        station.last_seen_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.flush()
        return station

    @staticmethod
    def list_all(session: Session) -> List[Station]:
        """Return all registered stations ordered by station_code."""
        stmt = select(Station).order_by(Station.station_code.asc())
        return list(session.scalars(stmt).all())
