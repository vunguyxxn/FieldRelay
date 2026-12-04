"""TASK-012 regressions: stable forms, async picker, and real UDP resume."""
from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import delete

from core.rudp.constants import PacketFlags, PacketType, Priority
from core.rudp.packet import RUDPPacket
from core.rudp.transport import RUDPReceiver, RUDPSender
from core.security.crypto import generate_aes_key, sha256_file
from database.models import AuditLog, Mission, Station
from database.repositories.mission_repo import MissionRepository
from database.repositories.station_repo import StationRepository
from database.repositories.user_repo import UserRepository
from database.session import get_session
from services.client_service import FieldStationService
from services.server_service import CommandCenterService
from ui.client.composer_view import ComposerView
from ui.client.queue_view import QueueView
from ui.server.missions_view import MissionsView


def test_mission_forms_survive_polling_data_changes_and_switches(tmp_path: Path) -> None:
    suffix = uuid.uuid4().hex[:8]
    station_code = f"ST-DRAFT-{suffix}"
    codes = [f"MSN-DRAFT-{suffix}-{i}" for i in range(2)]
    try:
        with get_session() as db:
            user = UserRepository.get_by_username(db, "field01")
            station = StationRepository.upsert_station(db, station_code=station_code,
                station_name="Draft regression", os_platform="Windows")
            for code in codes:
                MissionRepository.create_mission(db, mission_code=code, station_id=station.id,
                    user_id=user.id, title="Draft regression", category="INCIDENT", priority="NORMAL")
        view = MissionsView(CommandCenterService(output_dir=tmp_path / "out", checkpoint_dir=tmp_path / "cp"))
        view._select_mission(codes[0])
        form = view._forms[codes[0]]
        fields = [form[key] for key in ("note", "chat", "path", "export_status")]
        for control in fields:
            control.value = "unsent draft"
        ancestors = list(view._detail_col.controls)
        for _ in range(3):
            view.refresh(update_ui=False)
        with get_session() as db:
            mission = MissionRepository.get_by_code(db, codes[0])
            MissionRepository.add_message(db, mission_id=mission.id, sender_user_id=1,
                sender_role="COMMAND_CENTER", content="new incoming message")
        view.refresh(update_ui=False)
        assert view._detail_col.controls == ancestors
        assert all(form[key] is control for key, control in zip(("note", "chat", "path", "export_status"), fields))
        assert all(control.value == "unsent draft" for control in fields)
        view._select_mission(codes[1])
        assert view._forms[codes[1]]["chat"].value in (None, "")
        view._select_mission(codes[0])
        assert view._forms[codes[0]]["chat"].value == "unsent draft"
        threads = [threading.Thread(target=lambda: view.refresh(update_ui=False)) for _ in range(4)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        assert len(view._mission_list_col.controls) == len(view.service.list_missions(limit=100))
    finally:
        with get_session() as db:
            db.execute(delete(Mission).where(Mission.mission_code.in_(codes)))
            db.execute(delete(Station).where(Station.station_code == station_code))


def test_async_native_picker_callbacks_and_cancel(tmp_path: Path) -> None:
    sample = tmp_path / "selected.txt"
    sample.write_text("selected by native picker")
    composer = ComposerView(FieldStationService())

    class Picker:
        async def pick_files(self, **kwargs):
            assert kwargs["allow_multiple"]
            return [SimpleNamespace(path=str(sample))]

        async def get_directory_path(self, **kwargs):
            return str(tmp_path)

    composer._file_picker = Picker()
    asyncio.run(composer._on_pick_files_click(None))
    assert composer.attached_files == [sample]
    asyncio.run(composer._on_pick_folder_click(None))
    assert composer.attached_files == [sample]

    class Cancelled:
        async def pick_files(self, **kwargs): return []
        async def get_directory_path(self, **kwargs): return None

    composer._file_picker = Cancelled()
    asyncio.run(composer._on_pick_files_click(None))
    assert "cancelled" in composer._status_text.value
    asyncio.run(composer._on_pick_folder_click(None))
    assert "cancelled" in composer._status_text.value
    assert composer.attached_files == [sample]


@pytest.mark.parametrize("encrypted", [False, True])
def test_same_sender_receiver_resume_missing_chunks_and_subdir(tmp_path: Path, encrypted: bool) -> None:
    source = tmp_path / "telemetry.csv"
    source.write_bytes(b"station,sector,training\n" * 30000)
    key = generate_aes_key() if encrypted else None
    uid = str(uuid.uuid4())
    with RUDPReceiver("127.0.0.1", 0, output_dir=tmp_path / "out", checkpoint_dir=tmp_path / "cp", aes_key=key) as receiver:
        with RUDPSender("127.0.0.1", receiver.port, aes_key=key) as sender:
            paused = sender.send_file(source, transfer_uid=uid, subdir="MSN-RESUME",
                encrypted=encrypted, compress=True, stop_after_chunks=100)
            assert paused.result == "PAUSED"
            resumed = sender.send_file(source, transfer_uid=uid, subdir="MSN-RESUME", encrypted=encrypted, compress=True)
            assert resumed is not paused
            assert resumed.resumed_chunks > 0
            assert resumed.verified
            assert sha256_file(tmp_path / "out" / "MSN-RESUME" / source.name) == sha256_file(source)
            assert not (tmp_path / "out" / source.name).exists()


def test_malformed_syn_and_compression_bomb_do_not_kill_receiver(tmp_path: Path) -> None:
    import zlib
    with RUDPReceiver("127.0.0.1", 0, output_dir=tmp_path / "out", checkpoint_dir=tmp_path / "cp") as receiver:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            for meta in ({}, [], {"transfer_uid": "../escape"}, {"transfer_uid": "bad", "file_size": "oops"}):
                sock.sendto(RUDPPacket(pkt_type=PacketType.SYN, payload=json.dumps(meta).encode()).pack(), ("127.0.0.1", receiver.port))
            sock.settimeout(1.0)
            bomb_uid = "compression-bomb"
            metadata = {"transfer_uid": bomb_uid, "filename": "bomb.bin", "file_size": 1200,
                        "chunk_size": 1200, "total_chunks": 1, "sha256_expected": "0" * 64}
            sock.sendto(RUDPPacket(pkt_type=PacketType.SYN, payload=json.dumps(metadata).encode()).pack(), ("127.0.0.1", receiver.port))
            reply = RUDPPacket.unpack(sock.recvfrom(4096)[0])
            transfer_id = json.loads(reply.payload)["transfer_id"]
            sock.sendto(RUDPPacket(pkt_type=PacketType.DATA, transfer_id=transfer_id, seq_num=0,
                flags=PacketFlags.COMPRESSED, payload=zlib.compress(b"x" * 20000)).pack(), ("127.0.0.1", receiver.port))
            sample = tmp_path / "valid.bin"
            sample.write_bytes(b"x" * 1200)
            # A normal transfer after malformed packets proves the receiving loop stayed alive.
            with RUDPSender("127.0.0.1", receiver.port) as sender:
                result = sender.send_file(sample)
                assert result.verified
            assert receiver._thread.is_alive()
            assert receiver._sessions_by_uid[bomb_uid].buffer.received_count == 0
            assert receiver._sessions_by_uid[bomb_uid].packets_corrupted == 1
            assert not (tmp_path.parent / "escape.part").exists()


def test_queue_guards_and_progress_summary(tmp_path: Path) -> None:
    source = tmp_path / "a.bin"
    source.write_bytes(b"x" * 12000)
    view = QueueView(FieldStationService())
    event = threading.Event()
    view.register_item("uid", source.name, "ORIGINAL", 10, source, Priority.NORMAL, False, event)
    view.update_progress("uid", 5, 10, 2.0)
    assert "50.0%" in view._summary.value
    assert "ETA 3s" in view._summary.value
    view.resume_transfer("uid")  # Active transfers cannot be submitted twice.
    assert view._entries["uid"].state == "TRANSFERRING"
    view.pause_transfer("uid")
    assert event.is_set()
    assert view._entries["uid"].state == "PAUSING"


def test_service_per_file_cancel_completion_and_retained_thumbnail(tmp_path: Path) -> None:
    from PIL import Image
    import random
    station_code = f"ST-PERFILE-{uuid.uuid4().hex[:6]}"
    code = f"MSN-PERFILE-{uuid.uuid4().hex[:6]}"
    image = tmp_path / "photo.png"
    Image.new("RGB", (800, 600), "blue").save(image)
    binary = tmp_path / "large.bin"
    binary.write_bytes(random.Random(12).randbytes(2 * 1024 * 1024))
    queued = []
    finished = []
    try:
        with CommandCenterService(host="127.0.0.1", rudp_port=0, control_port=0, discovery_port=0,
                output_dir=tmp_path / "out", checkpoint_dir=tmp_path / "cp") as server:
            with FieldStationService(download_dir=tmp_path / "downloads") as client:
                assert client.connect_and_authenticate(server_host="127.0.0.1", rudp_port=server.rudp_port,
                    control_port=server.control_port, username="field01", password="Field@123",
                    station_code=station_code, station_name="Per-file regression")["ok"]

                def on_queued(uid, name, role, chunks, path, priority, encrypted):
                    queued.append(uid)
                    if role == "THUMBNAIL":
                        client.get_transfer_context(uid)["cancel_event"].set()

                def progress(uid, done, total, speed):
                    context = client.get_transfer_context(uid)
                    if context["file_path"] == binary and done >= 20:
                        context["cancel_event"].set()

                result = client.send_mission_package(files=[image, binary], title="Per-file regression",
                    mission_code=code, on_file_queued=on_queued, on_file_finished=finished.append,
                    on_progress=progress)
                assert len(finished) == len(queued) == 3
                paused = [m for m in finished if m.result == "PAUSED"]
                assert len(paused) == 2
                original = [m for m in finished if Path(m.file_path) == image][0]
                assert original.verified
                for metric in paused:
                    context = client.get_transfer_context(metric.transfer_uid)
                    assert context["subdir"] == code
                    assert context["file_path"].is_file()  # including thumbnail after package returns
                    resumed = client.resume_file_transfer(file_path=context["file_path"], transfer_uid=metric.transfer_uid)
                    assert resumed.verified
                    assert sha256_file(tmp_path / "out" / code / context["file_path"].name) == sha256_file(context["file_path"])
                detail = server.get_mission_detail(code)
                assert all(file["is_verified"] for file in detail["files"])
    finally:
        with get_session() as db:
            db.execute(delete(Mission).where(Mission.mission_code == code))
            db.execute(delete(AuditLog).where(AuditLog.detail.like(f"%{code}%")))
            db.execute(delete(AuditLog).where(AuditLog.detail.like(f"%{station_code}%")))
            db.execute(delete(Station).where(Station.station_code == station_code))
