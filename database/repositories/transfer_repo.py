"""Transfer session repository for tracking RUDP transfer metrics."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import TransferSession


class TransferRepository:
    """Data access methods for the transfer_sessions table."""

    @staticmethod
    def create_session(
        session: Session,
        *,
        file_id: int,
        transfer_uid: str,
        direction: str = "CLIENT_TO_SERVER",
        simulated_loss_pct: Decimal = Decimal("0.00"),
        simulated_reorder_pct: Decimal = Decimal("0.00"),
    ) -> TransferSession:
        """Create a new RUDP transfer session record."""
        transfer = TransferSession(
            file_id=file_id,
            transfer_uid=transfer_uid,
            direction=direction,
            simulated_loss_pct=simulated_loss_pct,
            simulated_reorder_pct=simulated_reorder_pct,
            result="IN_PROGRESS",
        )
        session.add(transfer)
        session.flush()
        return transfer

    @staticmethod
    def get_by_uid(session: Session, transfer_uid: str) -> Optional[TransferSession]:
        """Fetch a transfer session by its UUIDv4 transfer_uid."""
        stmt = select(TransferSession).where(TransferSession.transfer_uid == transfer_uid)
        return session.scalar(stmt)

    @staticmethod
    def update_metrics(
        session: Session,
        transfer_uid: str,
        *,
        packets_sent: int,
        packets_lost: int,
        packets_retransmitted: int,
        packets_out_of_order: int,
        packets_corrupted: int,
        avg_rtt_ms: Decimal,
        avg_speed_kbps: Decimal,
    ) -> Optional[TransferSession]:
        """Update live packet and throughput metrics for an active session."""
        transfer = TransferRepository.get_by_uid(session, transfer_uid)
        if transfer is None:
            return None
        transfer.packets_sent = packets_sent
        transfer.packets_lost = packets_lost
        transfer.packets_retransmitted = packets_retransmitted
        transfer.packets_out_of_order = packets_out_of_order
        transfer.packets_corrupted = packets_corrupted
        transfer.avg_rtt_ms = avg_rtt_ms
        transfer.avg_speed_kbps = avg_speed_kbps
        session.flush()
        return transfer

    @staticmethod
    def mark_completed(
        session: Session,
        transfer_uid: str,
        result: str = "COMPLETED",
    ) -> Optional[TransferSession]:
        """Mark a transfer session as completed with timestamp."""
        transfer = TransferRepository.get_by_uid(session, transfer_uid)
        if transfer is None:
            return None
        transfer.result = result
        transfer.completed_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.flush()
        return transfer

    @staticmethod
    def mark_failed(
        session: Session,
        transfer_uid: str,
        result: str = "FAILED",
    ) -> Optional[TransferSession]:
        """Mark a transfer session as failed or hash-mismatched."""
        transfer = TransferRepository.get_by_uid(session, transfer_uid)
        if transfer is None:
            return None
        transfer.result = result
        transfer.completed_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.flush()
        return transfer
