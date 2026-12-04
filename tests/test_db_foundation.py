"""Phase 01 integration tests against real MySQL / MariaDB instance."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from config.settings import sanitize_filename, settings
from core.security.auth import hash_password, verify_password
from database.repositories.audit_repo import AuditRepository
from database.repositories.mission_repo import MissionRepository
from database.repositories.station_repo import StationRepository
from database.repositories.transfer_repo import TransferRepository
from database.repositories.user_repo import UserRepository
from database.session import check_db_connection, engine

EXPECTED_TABLES = {
    "users",
    "stations",
    "missions",
    "mission_files",
    "transfer_sessions",
    "mission_messages",
    "audit_logs",
}


def test_mysql_connection_and_seven_tables() -> None:
    """Verify real MySQL connection, 7 tables, InnoDB engine, and utf8mb4 charset."""
    assert check_db_connection() is True

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT TABLE_NAME, ENGINE, TABLE_COLLATION "
                "FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = :db_name"
            ),
            {"db_name": settings.db_name},
        ).fetchall()

    table_map = {row[0]: (row[1], row[2]) for row in rows}
    assert EXPECTED_TABLES.issubset(table_map.keys())
    for tbl in EXPECTED_TABLES:
        eng, collation = table_map[tbl]
        assert eng == "InnoDB"
        assert collation.startswith("utf8mb4")


def test_seed_users_bcrypt_and_stations(db_session) -> None:
    """Verify seeded users use bcrypt hashes ($2b$...) and authenticate cleanly."""
    seeded = [
        ("admin", "Admin@123", "ADMIN"),
        ("commander", "Cmd@123", "COMMANDER"),
        ("field01", "Field@123", "FIELD_AGENT"),
    ]
    for username, plain_pw, expected_role in seeded:
        user = UserRepository.get_by_username(db_session, username)
        assert user is not None, f"Seeded user '{username}' missing"
        assert user.role == expected_role
        assert user.password_hash.startswith("$2b$")
        assert user.password_hash != plain_pw
        assert verify_password(plain_pw, user.password_hash) is True
        assert UserRepository.authenticate(db_session, username, plain_pw) is not None
        assert UserRepository.authenticate(db_session, username, "wrong-pass") is None

    stations = {s.station_code: s for s in StationRepository.list_all(db_session)}
    assert "ST-WIN-01" in stations
    assert "ST-MAC-01" in stations


def test_full_crud_across_seven_tables(db_session) -> None:
    """Create, read, update, and clean up records across all 7 tables."""
    suffix = uuid.uuid4().hex[:8]
    username = f"test_agent_{suffix}"
    station_code = f"ST-TST-{suffix[:6]}"
    mission_code = f"MSN-TST-{suffix}"
    transfer_uid = str(uuid.uuid4())

    user = None
    station = None
    mission = None
    audit = None

    try:
        user = UserRepository.create(
            db_session,
            username=username,
            password="TestPassword!1",
            full_name="Test Field Agent",
            role="FIELD_AGENT",
        )
        assert user.id > 0

        station = StationRepository.upsert_station(
            db_session,
            station_code=station_code,
            station_name="Test Portable Station",
            os_platform="Windows 11",
            last_ip="127.0.0.1",
            status="ONLINE",
        )
        assert station.id > 0

        mission = MissionRepository.create_mission(
            db_session,
            mission_code=mission_code,
            station_id=station.id,
            user_id=user.id,
            title="Integration Test Mission",
            category="SURVEY",
            location="Sector 7",
            latitude=Decimal("10.762622"),
            longitude=Decimal("106.660172"),
            priority="HIGH",
            status="RECEIVING",
            description="Automated 7-table CRUD test",
        )
        assert mission.id > 0

        mfile = MissionRepository.add_file(
            db_session,
            mission_id=mission.id,
            original_name="capture.jpg",
            stored_path=f"missions/{mission_code}/capture.jpg",
            file_size=102400,
            sha256_expected="a" * 64,
            file_role="ORIGINAL",
            mime_type="image/jpeg",
            total_chunks=86,
        )
        assert mfile.id > 0

        tsession = TransferRepository.create_session(
            db_session,
            file_id=mfile.id,
            transfer_uid=transfer_uid,
            direction="CLIENT_TO_SERVER",
            simulated_loss_pct=Decimal("10.00"),
            simulated_reorder_pct=Decimal("15.00"),
        )
        assert tsession.id > 0

        TransferRepository.update_metrics(
            db_session,
            transfer_uid,
            packets_sent=100,
            packets_lost=10,
            packets_retransmitted=10,
            packets_out_of_order=15,
            packets_corrupted=0,
            avg_rtt_ms=Decimal("24.50"),
            avg_speed_kbps=Decimal("512.00"),
        )
        completed = TransferRepository.mark_completed(db_session, transfer_uid)
        assert completed is not None
        assert completed.result == "COMPLETED"
        assert completed.completed_at is not None

        msg = MissionRepository.add_message(
            db_session,
            mission_id=mission.id,
            sender_user_id=user.id,
            sender_role="FIELD_STATION",
            content="Package uploaded from test station.",
        )
        assert msg.id > 0

        audit = AuditRepository.log_action(
            db_session,
            action="TEST_CRUD_VERIFIED",
            detail=f"Mission {mission_code}",
            user_id=user.id,
            station_id=station.id,
        )
        assert audit.id > 0

        MissionRepository.update_status(
            db_session, mission_code, "PENDING_REVIEW", command_note="Ready for review"
        )
        db_session.commit()

        # Read back and verify
        fetched_mission = MissionRepository.get_by_code(db_session, mission_code)
        assert fetched_mission is not None
        assert fetched_mission.status == "PENDING_REVIEW"
        assert len(fetched_mission.files) == 1
        assert len(fetched_mission.messages) == 1
        fetched_ts = TransferRepository.get_by_uid(db_session, transfer_uid)
        assert fetched_ts is not None
        assert fetched_ts.packets_sent == 100
        recent_audits = AuditRepository.list_recent(db_session, limit=10)
        assert any(a.id == audit.id for a in recent_audits)
    finally:
        # Clean up test records in FK-safe order
        db_session.rollback()
        if audit is not None and audit.id is not None:
            db_session.delete(audit)
        if mission is not None and mission.id is not None:
            db_session.delete(mission)
            db_session.flush()
        if station is not None and station.id is not None:
            db_session.delete(station)
        if user is not None and user.id is not None:
            db_session.delete(user)
        db_session.commit()


def test_foreign_key_constraint_rejects_invalid_station(db_session) -> None:
    """Creating a Mission with a non-existent station_id must raise IntegrityError."""
    user = UserRepository.get_by_username(db_session, "field01")
    assert user is not None

    with pytest.raises(IntegrityError):
        MissionRepository.create_mission(
            db_session,
            mission_code=f"MSN-BADFK-{uuid.uuid4().hex[:6]}",
            station_id=999999999,
            user_id=user.id,
            title="Invalid FK Mission",
            category="INCIDENT",
        )
    db_session.rollback()


def test_sanitize_filename_cross_os() -> None:
    """Verify sanitize_filename removes Windows/macOS forbidden characters safely."""
    assert sanitize_filename('report:2026/12*02?"<|>\\.pdf') == "report_2026_12_02______.pdf"
    assert sanitize_filename("  valid_photo.jpg.  ") == "valid_photo.jpg"
    assert sanitize_filename("CON") == "_CON"
    assert sanitize_filename("..") == "unnamed_file"
    assert sanitize_filename("") == "unnamed_file"


def test_password_hash_and_verify_roundtrip() -> None:
    """Verify bcrypt hash_password and verify_password behavior."""
    hashed = hash_password("Secret#2026")
    assert hashed.startswith("$2b$")
    assert verify_password("Secret#2026", hashed) is True
    assert verify_password("wrong", hashed) is False
    assert verify_password("Secret#2026", "not-a-valid-hash") is False
