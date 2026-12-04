"""Phase 07 tests for PDF/CSV reporting, XML escaping, and security hardening."""

from __future__ import annotations

import csv
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import delete, select

from config.settings import sanitize_filename
from database.models import AuditLog, Mission, Station
from database.repositories.mission_repo import MissionRepository
from database.repositories.station_repo import StationRepository
from database.repositories.transfer_repo import TransferRepository
from database.repositories.user_repo import UserRepository
from database.session import get_session
from services.report_service import export_mission_pdf, export_missions_csv


def test_path_traversal_sanitization() -> None:
    """Path traversal payloads must be neutralized cleanly across Windows and macOS."""
    for bad in ("../../etc/passwd", "..\\..\\evil.exe", "/root/.ssh/id_rsa", "C:\\Windows\\System32\\cmd.exe"):
        cleaned = sanitize_filename(bad)
        assert "/" not in cleaned
        assert "\\" not in cleaned
        assert ".." not in cleaned


def test_export_pdf_csv_and_missing_image_fallback(tmp_path: Path) -> None:
    """Export real PDF (with XML chars + image + missing-image fallback) and CSV from MySQL."""
    suffix = uuid.uuid4().hex[:6].upper()
    station_code = f"ST-RPT-{suffix}"
    mission_code = f"MSN-RPT-{suffix}"
    transfer_uid = str(uuid.uuid4())

    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    exports_dir = tmp_path / "exports"

    img_name = f"evidence_{suffix}.jpg"
    img_path = uploads_dir / img_name
    Image.new("RGB", (320, 240), (200, 60, 40)).save(img_path, format="JPEG")

    try:
        with get_session() as db:
            user = UserRepository.get_by_username(db, "field01")
            assert user is not None
            station = StationRepository.upsert_station(
                db,
                station_code=station_code,
                station_name="Report Test Station",
                os_platform="macOS 15",
                last_ip="127.0.0.1",
                status="ONLINE",
            )
            mission = MissionRepository.create_mission(
                db,
                mission_code=mission_code,
                station_id=station.id,
                user_id=user.id,
                title="Bridge Collapse <Urgent & Critical>",
                category="RESCUE",
                location="Sector 9",
                latitude=Decimal("10.776889"),
                longitude=Decimal("106.700806"),
                priority="CRITICAL",
                status="APPROVED",
                description="Details with <tag> & special chars.",
            )
            mfile = MissionRepository.add_file(
                db,
                mission_id=mission.id,
                original_name=img_name,
                stored_path=f"uploads/{img_name}",
                file_size=img_path.stat().st_size,
                sha256_expected="a" * 64,
                file_role="ORIGINAL",
                mime_type="image/jpeg",
                total_chunks=5,
            )
            mfile.sha256_actual = "a" * 64
            mfile.is_verified = True
            ts = TransferRepository.create_session(
                db, file_id=mfile.id, transfer_uid=transfer_uid
            )
            ts.packets_sent = 12
            ts.packets_retransmitted = 2
            ts.avg_rtt_ms = Decimal("14.50")
            ts.avg_speed_kbps = Decimal("840.25")
            ts.result = "COMPLETED"

            MissionRepository.add_message(
                db,
                mission_id=mission.id,
                sender_user_id=user.id,
                sender_role="COMMAND_CENTER",
                content="Dispatched rescue unit <Alpha & Beta>.",
            )

        # 1. Export PDF with real image
        pdf_path = export_mission_pdf(
            mission_code=mission_code,
            output_dir=exports_dir,
            uploads_dir=uploads_dir,
            exported_by_user_id=1,
        )
        assert pdf_path.is_file()
        pdf_bytes = pdf_path.read_bytes()
        assert pdf_bytes.startswith(b"%PDF-")
        assert len(pdf_bytes) > 2048

        # 2. Export PDF again after deleting image on disk -> graceful fallback
        img_path.unlink()
        pdf_path_no_img = export_mission_pdf(
            mission_code=mission_code,
            output_dir=exports_dir,
            uploads_dir=uploads_dir,
            exported_by_user_id=1,
        )
        assert pdf_path_no_img.is_file()
        assert pdf_path_no_img.read_bytes().startswith(b"%PDF-")

        # 3. Export CSV
        csv_path = export_missions_csv(output_dir=exports_dir, exported_by_user_id=1)
        assert csv_path.is_file()
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as fh:
            reader = list(csv.DictReader(fh))
        assert any(row["mission_code"] == mission_code for row in reader)

        # 4. Verify audit_logs entries
        with get_session() as db:
            actions = set(
                db.scalars(
                    select(AuditLog.action).where(
                        AuditLog.action.in_(["REPORT_EXPORTED_PDF", "REPORT_EXPORTED_CSV"])
                    )
                ).all()
            )
            assert "REPORT_EXPORTED_PDF" in actions
            assert "REPORT_EXPORTED_CSV" in actions

        # 5. Missing mission raises ValueError
        with pytest.raises(ValueError):
            export_mission_pdf("MSN-DOES-NOT-EXIST", exports_dir, uploads_dir)
    finally:
        with get_session() as db:
            db.execute(delete(Mission).where(Mission.mission_code == mission_code))
            db.execute(delete(AuditLog).where(AuditLog.detail.like(f"%{mission_code}%")))
            db.execute(delete(AuditLog).where(AuditLog.action == "REPORT_EXPORTED_CSV"))
            db.execute(delete(Station).where(Station.station_code == station_code))
