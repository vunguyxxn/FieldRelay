"""SQLAlchemy 2.0 ORM models mapping 1-1 to database/schema.sql."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import CHAR, Enum, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, INTEGER, TINYINT
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import Numeric


class Base(DeclarativeBase):
    """Base class for all FieldRelay ORM models."""


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(
        Enum("ADMIN", "COMMANDER", "FIELD_AGENT", name="user_role"),
        nullable=False,
        default="FIELD_AGENT",
    )
    is_active: Mapped[bool] = mapped_column(TINYINT(1), nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=3), nullable=False, server_default=func.current_timestamp(3)
    )

    missions: Mapped[List["Mission"]] = relationship(back_populates="user")
    messages: Mapped[List["MissionMessage"]] = relationship(back_populates="sender_user")
    audit_logs: Mapped[List["AuditLog"]] = relationship(back_populates="user")


class Station(Base):
    __tablename__ = "stations"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    station_code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    station_name: Mapped[str] = mapped_column(String(128), nullable=False)
    os_platform: Mapped[str] = mapped_column(String(64), nullable=False)
    last_ip: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    status: Mapped[str] = mapped_column(
        Enum("ONLINE", "OFFLINE", "TRANSFERRING", name="station_status"),
        nullable=False,
        default="OFFLINE",
    )
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=3), nullable=True)

    missions: Mapped[List["Mission"]] = relationship(back_populates="station")
    audit_logs: Mapped[List["AuditLog"]] = relationship(back_populates="station")


class Mission(Base):
    __tablename__ = "missions"
    __table_args__ = (
        Index("idx_missions_priority_status_created", "priority", "status", "created_at"),
        Index("idx_missions_station_id", "station_id"),
        Index("idx_missions_user_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    mission_code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    station_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("stations.id", ondelete="RESTRICT", onupdate="CASCADE"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id", ondelete="RESTRICT", onupdate="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    location: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    latitude: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 6), nullable=True)
    longitude: Mapped[Optional[Decimal]] = mapped_column(Numeric(9, 6), nullable=True)
    priority: Mapped[str] = mapped_column(
        Enum("CRITICAL", "HIGH", "NORMAL", "LOW", name="mission_priority"),
        nullable=False,
        default="NORMAL",
    )
    status: Mapped[str] = mapped_column(
        Enum(
            "RECEIVING",
            "PENDING_REVIEW",
            "APPROVED",
            "DISPATCHED",
            "REJECTED",
            "FAILED",
            name="mission_status",
        ),
        nullable=False,
        default="RECEIVING",
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    command_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=3), nullable=False, server_default=func.current_timestamp(3)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=3),
        nullable=False,
        server_default=func.current_timestamp(3),
        onupdate=func.current_timestamp(3),
    )

    station: Mapped["Station"] = relationship(back_populates="missions")
    user: Mapped["User"] = relationship(back_populates="missions")
    files: Mapped[List["MissionFile"]] = relationship(
        back_populates="mission", cascade="all, delete-orphan"
    )
    messages: Mapped[List["MissionMessage"]] = relationship(
        back_populates="mission", cascade="all, delete-orphan"
    )


class MissionFile(Base):
    __tablename__ = "mission_files"
    __table_args__ = (
        Index("idx_mission_files_mission_role", "mission_id", "file_role"),
        Index("idx_mission_files_verified", "is_verified"),
    )

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    mission_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("missions.id", ondelete="CASCADE", onupdate="CASCADE"), nullable=False
    )
    file_role: Mapped[str] = mapped_column(
        Enum("ORIGINAL", "THUMBNAIL", "DISPATCH", name="file_role"),
        nullable=False,
        default="ORIGINAL",
    )
    original_name: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_path: Mapped[str] = mapped_column(String(512), nullable=False)
    file_size: Mapped[int] = mapped_column(BIGINT(unsigned=True), nullable=False, default=0)
    mime_type: Mapped[str] = mapped_column(
        String(128), nullable=False, default="application/octet-stream"
    )
    sha256_expected: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    sha256_actual: Mapped[Optional[str]] = mapped_column(CHAR(64), nullable=True)
    is_verified: Mapped[bool] = mapped_column(TINYINT(1), nullable=False, default=False)
    total_chunks: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False, default=0)
    received_chunks: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False, default=0)

    mission: Mapped["Mission"] = relationship(back_populates="files")
    transfer_sessions: Mapped[List["TransferSession"]] = relationship(
        back_populates="file", cascade="all, delete-orphan"
    )


class TransferSession(Base):
    __tablename__ = "transfer_sessions"
    __table_args__ = (
        Index("idx_transfer_sessions_file_id", "file_id"),
        Index("idx_transfer_sessions_result_started", "result", "started_at"),
    )

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    file_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("mission_files.id", ondelete="CASCADE", onupdate="CASCADE"), nullable=False
    )
    transfer_uid: Mapped[str] = mapped_column(CHAR(36), nullable=False, unique=True)
    direction: Mapped[str] = mapped_column(
        Enum("CLIENT_TO_SERVER", "SERVER_TO_CLIENT", name="transfer_direction"),
        nullable=False,
        default="CLIENT_TO_SERVER",
    )
    started_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=3), nullable=False, server_default=func.current_timestamp(3)
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=3), nullable=True)
    packets_sent: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False, default=0)
    packets_lost: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False, default=0)
    packets_retransmitted: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False, default=0)
    packets_out_of_order: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False, default=0)
    packets_corrupted: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False, default=0)
    avg_rtt_ms: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    avg_speed_kbps: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    simulated_loss_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    simulated_reorder_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    result: Mapped[str] = mapped_column(
        Enum("IN_PROGRESS", "COMPLETED", "PAUSED", "FAILED", "HASH_MISMATCH", name="transfer_result"),
        nullable=False,
        default="IN_PROGRESS",
    )

    file: Mapped["MissionFile"] = relationship(back_populates="transfer_sessions")


class MissionMessage(Base):
    __tablename__ = "mission_messages"
    __table_args__ = (Index("idx_mission_messages_mission_created", "mission_id", "created_at"),)

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    mission_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("missions.id", ondelete="CASCADE", onupdate="CASCADE"), nullable=False
    )
    sender_user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id", ondelete="RESTRICT", onupdate="CASCADE"), nullable=False
    )
    sender_role: Mapped[str] = mapped_column(
        Enum("COMMAND_CENTER", "FIELD_STATION", name="message_sender_role"),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=3), nullable=False, server_default=func.current_timestamp(3)
    )

    mission: Mapped["Mission"] = relationship(back_populates="messages")
    sender_user: Mapped["User"] = relationship(back_populates="messages")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_logs_created", "created_at"),
        Index("idx_audit_logs_action", "action"),
        Index("idx_audit_logs_user_id", "user_id"),
        Index("idx_audit_logs_station_id", "station_id"),
    )

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id", ondelete="SET NULL", onupdate="CASCADE"), nullable=True
    )
    station_id: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("stations.id", ondelete="SET NULL", onupdate="CASCADE"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=3), nullable=False, server_default=func.current_timestamp(3)
    )

    user: Mapped[Optional["User"]] = relationship(back_populates="audit_logs")
    station: Mapped[Optional["Station"]] = relationship(back_populates="audit_logs")
