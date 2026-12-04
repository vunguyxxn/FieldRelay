"""End-to-end tests for Phase 04 Backend Services on real UDP + real MySQL."""

from __future__ import annotations

import os
import threading
import uuid
from pathlib import Path

from PIL import Image
from sqlalchemy import delete, func, select

from core.security.crypto import generate_aes_key
from database.models import AuditLog, Mission, MissionMessage, Station
from database.session import get_session
from services.client_service import FieldStationService
from services.media import capture_webcam_photo
from services.server_service import CommandCenterService


def test_webcam_graceful_fallback_on_missing_camera(tmp_path: Path) -> None:
    """capture_webcam_photo must return (False, msg) cleanly when camera is absent."""
    ok, msg = capture_webcam_photo(tmp_path / "missing_cam.jpg", camera_index=99)
    assert ok is False
    assert isinstance(msg, str) and len(msg) > 0


def test_end_to_end_discovery_auth_mission_aes_thumbnail_dispatch_mysql(
    tmp_path: Path,
) -> None:
    """Full E2E: Discovery -> Auth -> Thumbnail P0 + Original + AES -> Two-Way Dispatch -> MySQL."""
    suffix = uuid.uuid4().hex[:6].upper()
    station_code = f"ST-E2E-{suffix}"
    mission_code = f"MSN-E2E-{suffix}"
    aes_key = generate_aes_key()

    # Create real PNG image (Pillow) + binary attachment
    src_dir = tmp_path / "client_src"
    src_dir.mkdir(parents=True, exist_ok=True)
    img_path = src_dir / f"scene_{suffix}.png"
    img = Image.new("RGBA", (1024, 768), (30, 120, 200, 255))
    img.save(img_path, format="PNG")

    bin_path = src_dir / f"telemetry_{suffix}.bin"
    bin_path.write_bytes(os.urandom(300_000))

    received_dispatches: list[tuple[str, str]] = []
    dispatch_event = threading.Event()

    def _on_client_dispatch(mcode: str, content: str) -> None:
        received_dispatches.append((mcode, content))
        dispatch_event.set()

    out_dir = tmp_path / "server_uploads"
    cp_dir = tmp_path / "checkpoints"

    try:
        with CommandCenterService(
            host="127.0.0.1",
            rudp_port=0,
            discovery_port=0,
            control_port=0,
            output_dir=out_dir,
            checkpoint_dir=cp_dir,
            aes_key=aes_key,
            server_name=f"E2E-Center-{suffix}",
        ) as server:
            # 1. LAN Discovery
            found = FieldStationService.discover_lan_servers(
                discovery_port=server.discovery_port,
                timeout=1.0,
                broadcast_addrs=("127.0.0.1",),
            )
            assert len(found) >= 1
            target = next(s for s in found if s.server_name == f"E2E-Center-{suffix}")
            assert target.rudp_port == server.rudp_port
            assert target.control_port == server.control_port

            with FieldStationService(
                heartbeat_interval_sec=60.0,
                on_dispatch_received=_on_client_dispatch,
            ) as client:
                # 2a. Wrong password rejected
                bad_auth = client.connect_and_authenticate(
                    server_host=target.host,
                    rudp_port=target.rudp_port,
                    control_port=target.control_port,
                    username="field01",
                    password="WrongPassword!",
                    station_code=station_code,
                    station_name="E2E Field Station",
                )
                assert bad_auth.get("ok") is False

                # 2b. Correct password succeeds
                good_auth = client.connect_and_authenticate(
                    server_host=target.host,
                    rudp_port=target.rudp_port,
                    control_port=target.control_port,
                    username="field01",
                    password="Field@123",
                    station_code=station_code,
                    station_name="E2E Field Station",
                )
                assert good_auth.get("ok") is True
                assert good_auth.get("aes_enabled") is True

                stations = {s["station_code"]: s for s in server.list_stations()}
                assert station_code in stations
                assert stations[station_code]["status"] == "ONLINE"

                # 3. Mission Package (Fast Thumbnail P0 + Original PNG + Binary + AES-256-GCM)
                send_res = client.send_mission_package(
                    files=[img_path, bin_path],
                    title=f"E2E Rescue Survey {suffix}",
                    category="RESCUE",
                    location="Bridge Sector 4",
                    latitude=10.776889,
                    longitude=106.700806,
                    priority="HIGH",
                    description="Automated E2E test with Fast Thumbnail First + AES-256-GCM",
                    encrypted=True,
                    mission_code=mission_code,
                )
                assert send_res["mission_code"] == mission_code
                assert send_res["all_verified"] is True

                # 4. Two-Way Dispatch
                assert client.send_dispatch_message(mission_code, "Field team awaiting orders.") is True
                delivered = server.send_dispatch(
                    mission_code=mission_code,
                    sender_user_id=1,
                    content="Approved. Proceed to extraction point.",
                    target_station_code=station_code,
                )
                assert delivered is True
                assert dispatch_event.wait(timeout=2.0)
                assert (mission_code, "Approved. Proceed to extraction point.") in received_dispatches

            # 5. Verify MySQL 7-table persistence directly via server query API
            detail = server.get_mission_detail(mission_code)
            assert detail is not None
            assert detail["status"] == "PENDING_REVIEW"

            roles = [f["file_role"] for f in detail["files"]]
            assert "THUMBNAIL" in roles
            assert roles.count("ORIGINAL") == 2

            for f in detail["files"]:
                assert f["is_verified"] is True
                assert f["sha256_actual"] == f["sha256_expected"]
                assert (out_dir / f["stored_path"]).is_file()
                assert len(f["transfer_sessions"]) == 1
                ts = f["transfer_sessions"][0]
                assert ts["result"] == "COMPLETED"
                assert ts["packets_sent"] > 0
                assert ts["avg_rtt_ms"] >= 0.0
                assert ts["avg_speed_kbps"] > 0.0

            msg_roles = [m["sender_role"] for m in detail["messages"]]
            assert "FIELD_STATION" in msg_roles
            assert "COMMAND_CENTER" in msg_roles

            audits = server.list_audit_logs(limit=20)
            actions = {a["action"] for a in audits}
            assert "LOGIN_SUCCESS" in actions
            assert "MISSION_CREATED" in actions
            assert "TRANSFER_VERIFIED" in actions
    finally:
        # Clean up test records from real MySQL in FK-safe order
        with get_session() as db:
            db.execute(delete(Mission).where(Mission.mission_code == mission_code))
            db.execute(delete(AuditLog).where(AuditLog.detail.like(f"%{station_code}%")))
            db.execute(delete(AuditLog).where(AuditLog.detail.like(f"%{mission_code}%")))
            db.execute(delete(Station).where(Station.station_code == station_code))


def test_control_udp_duplicate_retry_is_idempotent(tmp_path: Path) -> None:
    """Duplicate UDP control retries (same req_id or same mission_code) must be idempotent."""
    suffix = uuid.uuid4().hex[:6].upper()
    station_code = f"ST-IDEM-{suffix}"
    mission_code = f"MSN-IDEM-{suffix}"

    try:
        with CommandCenterService(
            host="127.0.0.1",
            rudp_port=0,
            discovery_port=0,
            control_port=0,
            output_dir=tmp_path / "out",
            checkpoint_dir=tmp_path / "cp",
        ) as server:
            with FieldStationService(heartbeat_interval_sec=60.0) as client:
                auth = client.connect_and_authenticate(
                    server_host="127.0.0.1",
                    rudp_port=server.rudp_port,
                    control_port=server.control_port,
                    username="field01",
                    password="Field@123",
                    station_code=station_code,
                    station_name="Idempotency Test Station",
                )
                assert auth.get("ok") is True

                # 1. Send exact same MISSION_CREATE twice with identical req_id & mission_code
                req_id_mission = uuid.uuid4().hex
                payload_mission = {
                    "op": "MISSION_CREATE",
                    "req_id": req_id_mission,
                    "session_token": client.session_token,
                    "mission_code": mission_code,
                    "title": "Idempotency Check",
                    "category": "INCIDENT",
                    "priority": "NORMAL",
                }
                r1 = client._send_control_request(dict(payload_mission))
                r2 = client._send_control_request(dict(payload_mission))
                assert r1.get("ok") is True
                assert r2.get("ok") is True
                assert r1["mission_id"] == r2["mission_id"]

                # 2. Also test DB-level idempotency with a DIFFERENT req_id for same mission_code
                payload_mission_diff_req = dict(payload_mission)
                payload_mission_diff_req["req_id"] = uuid.uuid4().hex
                r3 = client._send_control_request(payload_mission_diff_req)
                assert r3.get("ok") is True
                assert r3["mission_id"] == r1["mission_id"]

                # 3. Send exact same CHAT_SEND twice with identical req_id
                req_id_chat = uuid.uuid4().hex
                payload_chat = {
                    "op": "CHAT_SEND",
                    "req_id": req_id_chat,
                    "session_token": client.session_token,
                    "mission_code": mission_code,
                    "content": "Duplicate UDP retry message",
                }
                c1 = client._send_control_request(dict(payload_chat))
                c2 = client._send_control_request(dict(payload_chat))
                assert c1.get("ok") is True
                assert c2.get("ok") is True

                # 4. Verify MySQL has exactly 1 mission row and 1 message row
                with get_session() as db:
                    m_count = db.scalar(
                        select(func.count(Mission.id)).where(Mission.mission_code == mission_code)
                    )
                    msg_count = db.scalar(
                        select(func.count(MissionMessage.id))
                        .join(Mission, MissionMessage.mission_id == Mission.id)
                        .where(Mission.mission_code == mission_code)
                    )
                    assert m_count == 1
                    assert msg_count == 1
    finally:
        with get_session() as db:
            db.execute(delete(Mission).where(Mission.mission_code == mission_code))
            db.execute(delete(AuditLog).where(AuditLog.detail.like(f"%{station_code}%")))
            db.execute(delete(AuditLog).where(AuditLog.detail.like(f"%{mission_code}%")))
            db.execute(delete(Station).where(Station.station_code == station_code))
