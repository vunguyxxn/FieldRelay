"""Integration & UI tests for all 6 TASK-011 upgrade features."""

from __future__ import annotations

import threading
import uuid
from pathlib import Path

from sqlalchemy import delete

from core.rudp.constants import Priority
from core.rudp.transport import RUDPReceiver, RUDPSender
from core.security.crypto import generate_aes_key, sha256_file
from database.models import AuditLog, Mission, Station
from database.session import get_session
from services.client_service import FieldStationService
from services.server_service import CommandCenterService
from ui.client.composer_view import ComposerView
from ui.client.dispatch_view import DispatchView
from ui.server.network_lab_view import NetworkLabView


def test_smart_zlib_compression_with_aes_encryption(tmp_path: Path) -> None:
    """Compress-then-Encrypt on ~2MB repetitive CSV must shrink payload & verify 100%."""
    src_file = tmp_path / "src" / "telemetry_log.csv"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    row = b"2026-12-02T12:00:00Z,ST-WIN-01,10.776889,106.700806,OK,98.5\n"
    src_file.write_bytes(row * 35_000)  # ~2.06 MB
    file_size = src_file.stat().st_size
    expected_sha = sha256_file(src_file)

    aes_key = generate_aes_key()
    out_dir = tmp_path / "out"
    cp_dir = tmp_path / "cp"

    with RUDPReceiver(
        "127.0.0.1", 0, output_dir=out_dir, checkpoint_dir=cp_dir, aes_key=aes_key
    ) as receiver:
        with RUDPSender("127.0.0.1", receiver.port, aes_key=aes_key) as sender:
            metrics = sender.send_file(
                src_file,
                priority=Priority.HIGH,
                encrypted=True,
                compress=True,
                subdir="MSN-COMP-01",
            )

    assert metrics.verified is True
    assert metrics.sha256_actual == expected_sha
    assert metrics.payload_bytes_sent > 0
    assert metrics.payload_bytes_sent < (file_size * 0.5)
    dest = out_dir / "MSN-COMP-01" / "telemetry_log.csv"
    assert dest.is_file()
    assert sha256_file(dest) == expected_sha


def test_shared_sender_mission_subdirs_and_two_way_dispatch_file_mysql(
    tmp_path: Path,
) -> None:
    """Verify shared RUDPSender, non-overwriting mission subdirs, and Server->Client DISPATCH_FILE."""
    suffix = uuid.uuid4().hex[:6].upper()
    station_code = f"ST-UPG-{suffix}"
    msn1 = f"MSN-U1-{suffix}"
    msn2 = f"MSN-U2-{suffix}"
    aes_key = generate_aes_key()

    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    f1 = src_dir / "same_name.txt"
    f1.write_text("Mission 1 content " * 200, encoding="utf-8")

    # Second file with identical filename but different content in another dir
    src_dir2 = tmp_path / "src2"
    src_dir2.mkdir(parents=True, exist_ok=True)
    f2 = src_dir2 / "same_name.txt"
    f2.write_text("Mission 2 DIFFERENT content " * 200, encoding="utf-8")

    dispatch_src = src_dir / "evacuation_plan.json"
    dispatch_src.write_text('{"zone":"Alpha","action":"EVACUATE"}\n' * 100, encoding="utf-8")
    dispatch_sha = sha256_file(dispatch_src)

    received_dispatch_files: list[tuple[str, Path, bool, str]] = []
    dispatch_file_ev = threading.Event()

    def _on_dispatch_file(mc: str, fp: Path, ok: bool, sha: str) -> None:
        received_dispatch_files.append((mc, fp, ok, sha))
        dispatch_file_ev.set()

    out_dir = tmp_path / "server_uploads"
    cp_dir = tmp_path / "checkpoints"
    dl_dir = tmp_path / "client_downloads"

    try:
        with CommandCenterService(
            host="127.0.0.1",
            rudp_port=0,
            discovery_port=0,
            control_port=0,
            output_dir=out_dir,
            checkpoint_dir=cp_dir,
            aes_key=aes_key,
        ) as server:
            with FieldStationService(
                heartbeat_interval_sec=60.0,
                download_dir=dl_dir,
                on_dispatch_file_received=_on_dispatch_file,
            ) as client:
                auth = client.connect_and_authenticate(
                    server_host="127.0.0.1",
                    rudp_port=server.rudp_port,
                    control_port=server.control_port,
                    username="field01",
                    password="Field@123",
                    station_code=station_code,
                    station_name="Upgrade Station",
                )
                assert auth.get("ok") is True
                shared_sender_id = id(client._sender)
                assert client._sender is not None

                res1 = client.send_mission_package(
                    files=[f1],
                    title="Mission Subdir 1",
                    mission_code=msn1,
                    encrypted=True,
                )
                assert res1["all_verified"] is True
                assert id(client._sender) == shared_sender_id

                res2 = client.send_mission_package(
                    files=[f2],
                    title="Mission Subdir 2",
                    mission_code=msn2,
                    encrypted=True,
                )
                assert res2["all_verified"] is True
                assert id(client._sender) == shared_sender_id

                # Verify both files exist in separate mission_code subdirs without overwrite
                p1 = out_dir / msn1 / "same_name.txt"
                p2 = out_dir / msn2 / "same_name.txt"
                assert p1.is_file() and p2.is_file()
                assert p1.read_text(encoding="utf-8") != p2.read_text(encoding="utf-8")

                d1 = server.get_mission_detail(msn1)
                d2 = server.get_mission_detail(msn2)
                assert d1 is not None and d2 is not None
                assert d1["files"][0]["stored_path"] == f"{msn1}/same_name.txt"
                assert d2["files"][0]["stored_path"] == f"{msn2}/same_name.txt"

                # Server -> Client Two-Way Dispatch File
                dm = server.send_dispatch_file(
                    mission_code=msn1,
                    sender_user_id=1,
                    file_path=dispatch_src,
                    target_station_code=station_code,
                    encrypted=True,
                )
                assert dm.verified is True
                assert dispatch_file_ev.wait(timeout=2.0)
                assert len(received_dispatch_files) == 1
                rc_mc, rc_path, rc_ok, rc_sha = received_dispatch_files[0]
                assert rc_mc == msn1
                assert rc_ok is True
                assert rc_sha == dispatch_sha
                assert sha256_file(rc_path) == dispatch_sha

                d1_after = server.get_mission_detail(msn1)
                assert d1_after is not None
                dispatch_files = [f for f in d1_after["files"] if f["file_role"] == "DISPATCH"]
                assert len(dispatch_files) == 1
                assert dispatch_files[0]["is_verified"] is True
    finally:
        with get_session() as db:
            db.execute(delete(Mission).where(Mission.mission_code.in_([msn1, msn2])))
            db.execute(delete(AuditLog).where(AuditLog.detail.like(f"%{station_code}%")))
            db.execute(delete(AuditLog).where(AuditLog.detail.like(f"%{msn1}%")))
            db.execute(delete(AuditLog).where(AuditLog.detail.like(f"%{msn2}%")))
            db.execute(delete(Station).where(Station.station_code == station_code))


def test_ui_telemetry_chart_add_folder_and_dispatch_file_view(tmp_path: Path) -> None:
    """Verify NetworkLabView chart, ComposerView.add_folder(), and DispatchView file card."""
    svc_srv = CommandCenterService(
        host="127.0.0.1",
        rudp_port=0,
        discovery_port=0,
        control_port=0,
        output_dir=tmp_path / "srv_out",
        checkpoint_dir=tmp_path / "srv_cp",
    )
    lab = NetworkLabView(svc_srv, page=None)
    svc_srv.chaos_stats.record(total=50, dropped=5, reordered=8, corrupted=1, delayed=10)
    lab.refresh(update_ui=False)
    svc_srv.chaos_stats.record(total=80, dropped=10, reordered=12, corrupted=2, delayed=20)
    lab.refresh(update_ui=False)
    assert len(lab._history) == 2
    assert len(lab._chart_row.controls) == 2

    svc_cli = FieldStationService(heartbeat_interval_sec=60.0)
    folder = tmp_path / "mission_folder"
    folder.mkdir()
    (folder / "a.txt").write_text("alpha", encoding="utf-8")
    (folder / "b.csv").write_text("1,2,3", encoding="utf-8")
    (folder / ".hidden").write_text("skip", encoding="utf-8")
    sub = folder / "nested"
    sub.mkdir()
    (sub / "c.json").write_text("{}", encoding="utf-8")

    composer = ComposerView(svc_cli, page=None)
    added = composer.add_folder(folder)
    assert added == 3
    names = {p.name for p in composer.attached_files}
    assert names == {"a.txt", "b.csv", "c.json"}

    dispatch = DispatchView(svc_cli, page=None)
    dispatch.append_dispatch_file("MSN-UI-1", folder / "a.txt", True, "a" * 64)
    assert len(dispatch._files_col.controls) == 1
