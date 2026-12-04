"""Command Center Server backend service (Server-Only MySQL + Pure UDP RUDP/Control)."""

from __future__ import annotations

import json
import mimetypes
import socket
import threading
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Optional

from sqlalchemy import select

from config.settings import sanitize_filename, settings
from core.chaos.simulator import ChaosConfig, ChaosSocket, ChaosStats
from core.rudp.constants import MAX_PAYLOAD_SIZE, PacketType, Priority
from core.rudp.packet import PacketError, RUDPPacket, monotonic_ms
from core.rudp.transport import (
    ENCRYPTED_CHUNK_SIZE,
    RUDPReceiver,
    RUDPSender,
    TransferMetrics,
    create_udp_socket,
    is_compressible_file,
)
from core.security.crypto import sha256_file
from database.models import Mission, MissionFile, Station, TransferSession
from database.repositories.audit_repo import AuditRepository
from database.repositories.mission_repo import MissionRepository
from database.repositories.station_repo import StationRepository
from database.repositories.transfer_repo import TransferRepository
from database.repositories.user_repo import UserRepository
from database.session import get_session
from services.discovery import DiscoveryResponder

MessageCallback = Callable[[str, str, str], None]  # (mission_code, sender_role, content)
MissionCallback = Callable[[str], None]  # (mission_code)


class CommandCenterService:
    """Orchestrates RUDPReceiver, ChaosSimulator, DiscoveryResponder, UDP Control, and MySQL."""

    def __init__(
        self,
        *,
        host: str = "0.0.0.0",
        rudp_port: int = settings.rudp_port,
        discovery_port: int = settings.discovery_port,
        control_port: Optional[int] = None,
        output_dir: Optional[Path] = None,
        checkpoint_dir: Optional[Path] = None,
        aes_key: Optional[bytes] = None,
        server_name: str = "FieldRelay Command Center",
        on_message_received: Optional[MessageCallback] = None,
        on_mission_updated: Optional[MissionCallback] = None,
    ) -> None:
        self.host = host
        self._requested_rudp_port = rudp_port
        self._requested_discovery_port = discovery_port
        self._requested_control_port = (
            control_port if control_port is not None else (rudp_port + 2 if rudp_port > 0 else 0)
        )
        self.output_dir = Path(output_dir or settings.server_uploads_dir)
        self.checkpoint_dir = Path(checkpoint_dir or settings.checkpoints_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

        self.aes_key = aes_key
        self.server_name = server_name
        self.on_message_received = on_message_received
        self.on_mission_updated = on_mission_updated

        self.chaos_config = ChaosConfig(enabled=False)
        self.chaos_stats = ChaosStats()

        self._receiver: Optional[RUDPReceiver] = None
        self._discovery: Optional[DiscoveryResponder] = None
        self._ctrl_sock: Optional[socket.socket] = None
        self._ctrl_thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.Lock()

        # Active authenticated sessions: token -> session info dict
        self._sessions: dict[str, dict[str, Any]] = {}
        # station_code -> (ip, client_dispatch_port)
        self._station_addrs: dict[str, tuple[str, int]] = {}
        # station_code -> (ip, client_rudp_port) for Server->Client DISPATCH_FILE
        self._station_rudp_addrs: dict[str, tuple[str, int]] = {}
        # transfer_uid -> {mission_id, mission_code, file_id, file_role}
        self._transfer_map: dict[str, dict[str, Any]] = {}
        # req_id -> Event for server->client dispatch ACKs
        self._dispatch_acks: dict[str, threading.Event] = {}
        # Bounded idempotency reply cache: req_id -> (PacketType, payload_dict)
        self._reply_cache: OrderedDict[str, tuple[PacketType, dict[str, Any]]] = OrderedDict()
        self._reply_cache_max: int = 2048

    @property
    def rudp_port(self) -> int:
        return self._receiver.port if self._receiver is not None else self._requested_rudp_port

    @property
    def control_port(self) -> int:
        if self._ctrl_sock is not None:
            return int(self._ctrl_sock.getsockname()[1])
        return self._requested_control_port

    @property
    def discovery_port(self) -> int:
        return self._discovery.port if self._discovery is not None else self._requested_discovery_port

    def start(self) -> None:
        """Start RUDPReceiver, UDP Control channel, and LAN DiscoveryResponder."""
        if self._running:
            return

        self._receiver = RUDPReceiver(
            self.host,
            self._requested_rudp_port,
            output_dir=self.output_dir,
            checkpoint_dir=self.checkpoint_dir,
            aes_key=self.aes_key,
            socket_factory=lambda: ChaosSocket(
                config=self.chaos_config, stats=self.chaos_stats
            ),
            on_file_received=self._on_rudp_file_received,
        )
        self._receiver.start()

        self._ctrl_sock = create_udp_socket()
        self._ctrl_sock.bind((self.host, self._requested_control_port))
        self._ctrl_sock.settimeout(0.05)

        self._running = True
        self._ctrl_thread = threading.Thread(
            target=self._control_loop, name="CommandCenterControlThread", daemon=True
        )
        self._ctrl_thread.start()

        self._discovery = DiscoveryResponder(
            host=self.host,
            discovery_port=self._requested_discovery_port,
            server_name=self.server_name,
            rudp_port=self.rudp_port,
            control_port=self.control_port,
        )
        self._discovery.start()

    def stop(self) -> None:
        """Stop all background services and close UDP sockets cleanly (< 1s)."""
        self._running = False
        if self._discovery is not None:
            self._discovery.stop()
            self._discovery = None
        if self._ctrl_thread is not None:
            self._ctrl_thread.join(timeout=0.8)
            self._ctrl_thread = None
        if self._ctrl_sock is not None:
            try:
                self._ctrl_sock.close()
            except OSError:
                pass
            self._ctrl_sock = None
        if self._receiver is not None:
            self._receiver.stop()
            self._receiver = None

    def __enter__(self) -> "CommandCenterService":
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop()

    def _send_ctrl_reply(
        self,
        addr: tuple[str, int],
        pkt_type: PacketType,
        seq_num: int,
        payload_dict: dict[str, Any],
    ) -> None:
        req_id = str(payload_dict.get("req_id", ""))
        if req_id:
            with self._lock:
                self._reply_cache[req_id] = (pkt_type, payload_dict)
                self._reply_cache.move_to_end(req_id)
                while len(self._reply_cache) > self._reply_cache_max:
                    self._reply_cache.popitem(last=False)

        if self._ctrl_sock is None:
            return
        raw = RUDPPacket(
            pkt_type=pkt_type,
            seq_num=seq_num,
            timestamp_ms=monotonic_ms(),
            payload=json.dumps(payload_dict, separators=(",", ":")).encode("utf-8"),
        ).pack()
        try:
            self._ctrl_sock.sendto(raw, addr)
        except OSError:
            pass

    def _control_loop(self) -> None:
        assert self._ctrl_sock is not None
        while self._running:
            try:
                raw, addr = self._ctrl_sock.recvfrom(4096)
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                break

            try:
                pkt = RUDPPacket.unpack(raw)
            except PacketError:
                continue

            try:
                if pkt.pkt_type == PacketType.HEARTBEAT:
                    self._handle_heartbeat(pkt, addr)
                elif pkt.pkt_type == PacketType.ACK:
                    data = json.loads(pkt.payload.decode("utf-8"))
                    req_id = data.get("req_id")
                    if req_id:
                        with self._lock:
                            ev = self._dispatch_acks.get(req_id)
                        if ev is not None:
                            ev.set()
                elif pkt.pkt_type == PacketType.DISPATCH:
                    self._handle_control_dispatch(pkt, addr)
            except Exception as exc:
                req_id = ""
                try:
                    req_id = str(json.loads(pkt.payload.decode("utf-8")).get("req_id", ""))
                except Exception:
                    pass
                self._send_ctrl_reply(
                    addr,
                    PacketType.ERROR,
                    pkt.seq_num,
                    {"req_id": req_id, "ok": False, "error": str(exc)},
                )

    def _handle_heartbeat(self, pkt: RUDPPacket, addr: tuple[str, int]) -> None:
        try:
            data = json.loads(pkt.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return

        token = str(data.get("session_token", ""))
        status = str(data.get("status", "ONLINE"))
        with self._lock:
            sess = self._sessions.get(token)
        if sess is None:
            return

        with get_session() as db:
            StationRepository.update_status(
                db, sess["station_code"], status=status, last_ip=addr[0]
            )
        self._send_ctrl_reply(addr, PacketType.ACK, pkt.seq_num, {"ok": True})

    def _handle_control_dispatch(self, pkt: RUDPPacket, addr: tuple[str, int]) -> None:
        try:
            data = json.loads(pkt.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_ctrl_reply(addr, PacketType.ERROR, pkt.seq_num, {"ok": False, "error": "Invalid JSON"})
            return

        op = str(data.get("op", ""))
        req_id = str(data.get("req_id", ""))

        if req_id:
            with self._lock:
                cached = self._reply_cache.get(req_id)
                if cached is not None:
                    self._reply_cache.move_to_end(req_id)
            if cached is not None:
                cached_pkt_type, cached_payload = cached
                self._send_ctrl_reply(addr, cached_pkt_type, pkt.seq_num, cached_payload)
                return

        if op == "AUTH_REQ":
            self._op_auth(data, req_id, pkt.seq_num, addr)
            return

        token = str(data.get("session_token", ""))
        with self._lock:
            sess = self._sessions.get(token)
        if sess is None:
            self._send_ctrl_reply(
                addr,
                PacketType.ERROR,
                pkt.seq_num,
                {"req_id": req_id, "ok": False, "error": "Unauthorized or invalid session"},
            )
            return

        if op == "MISSION_CREATE":
            self._op_mission_create(data, sess, req_id, pkt.seq_num, addr)
        elif op == "FILE_REGISTER":
            self._op_file_register(data, req_id, pkt.seq_num, addr)
        elif op == "TRANSFER_REPORT":
            self._op_transfer_report(data, sess, req_id, pkt.seq_num, addr)
        elif op == "CHAT_SEND":
            self._op_chat_send(data, sess, req_id, pkt.seq_num, addr)
        else:
            self._send_ctrl_reply(
                addr,
                PacketType.ERROR,
                pkt.seq_num,
                {"req_id": req_id, "ok": False, "error": f"Unknown op: {op}"},
            )

    def _op_auth(
        self, data: dict[str, Any], req_id: str, seq_num: int, addr: tuple[str, int]
    ) -> None:
        username = str(data.get("username", ""))
        password = str(data.get("password", ""))
        station_code = str(data.get("station_code", ""))
        station_name = str(data.get("station_name", station_code))
        os_platform = str(data.get("os_platform", "Unknown"))
        client_listen_port = int(data.get("client_listen_port", addr[1]))

        with get_session() as db:
            user = UserRepository.authenticate(db, username, password)
            if user is None:
                AuditRepository.log_action(
                    db,
                    action="LOGIN_FAILED",
                    detail=f"username={username} ip={addr[0]}",
                )
                self._send_ctrl_reply(
                    addr,
                    PacketType.ERROR,
                    seq_num,
                    {"req_id": req_id, "ok": False, "error": "Invalid credentials"},
                )
                return

            station = StationRepository.upsert_station(
                db,
                station_code=station_code,
                station_name=station_name,
                os_platform=os_platform,
                last_ip=addr[0],
                status="ONLINE",
            )
            AuditRepository.log_action(
                db,
                action="LOGIN_SUCCESS",
                detail=f"station={station_code} ip={addr[0]}",
                user_id=user.id,
                station_id=station.id,
            )
            token = uuid.uuid4().hex
            sess_info = {
                "user_id": user.id,
                "username": user.username,
                "role": user.role,
                "station_id": station.id,
                "station_code": station.station_code,
            }

        with self._lock:
            self._sessions[token] = sess_info
            self._station_addrs[station_code] = (addr[0], client_listen_port)
            client_rudp_port = int(data.get("client_rudp_port", 0))
            if client_rudp_port > 0:
                self._station_rudp_addrs[station_code] = (addr[0], client_rudp_port)

        resp: dict[str, Any] = {
            "req_id": req_id,
            "ok": True,
            "session_token": token,
            "user_id": sess_info["user_id"],
            "role": sess_info["role"],
            "station_id": sess_info["station_id"],
            "aes_enabled": self.aes_key is not None,
        }
        if self.aes_key is not None:
            resp["aes_key_hex"] = self.aes_key.hex()
        self._send_ctrl_reply(addr, PacketType.ACK, seq_num, resp)

    def _op_mission_create(
        self,
        data: dict[str, Any],
        sess: dict[str, Any],
        req_id: str,
        seq_num: int,
        addr: tuple[str, int],
    ) -> None:
        mission_code = str(data["mission_code"])
        lat = Decimal(str(data["latitude"])) if data.get("latitude") is not None else None
        lon = Decimal(str(data["longitude"])) if data.get("longitude") is not None else None

        with get_session() as db:
            existing = MissionRepository.get_by_code(db, mission_code)
            if existing is not None:
                self._send_ctrl_reply(
                    addr,
                    PacketType.ACK,
                    seq_num,
                    {
                        "req_id": req_id,
                        "ok": True,
                        "mission_id": existing.id,
                        "mission_code": mission_code,
                    },
                )
                return

            mission = MissionRepository.create_mission(
                db,
                mission_code=mission_code,
                station_id=sess["station_id"],
                user_id=sess["user_id"],
                title=str(data["title"]),
                category=str(data.get("category", "INCIDENT")),
                location=data.get("location"),
                latitude=lat,
                longitude=lon,
                priority=str(data.get("priority", "NORMAL")),
                status="RECEIVING",
                description=data.get("description"),
            )
            AuditRepository.log_action(
                db,
                action="MISSION_CREATED",
                detail=f"mission={mission_code} priority={mission.priority}",
                user_id=sess["user_id"],
                station_id=sess["station_id"],
            )
            mission_id = mission.id

        if self.on_mission_updated is not None:
            self.on_mission_updated(mission_code)

        self._send_ctrl_reply(
            addr,
            PacketType.ACK,
            seq_num,
            {"req_id": req_id, "ok": True, "mission_id": mission_id, "mission_code": mission_code},
        )

    def _op_file_register(
        self, data: dict[str, Any], req_id: str, seq_num: int, addr: tuple[str, int]
    ) -> None:
        mission_code = str(data["mission_code"])
        transfer_uid = str(data["transfer_uid"])
        original_name = str(data["original_name"])
        file_role = str(data.get("file_role", "ORIGINAL"))
        file_size = int(data["file_size"])
        sha256_expected = str(data["sha256_expected"]).lower()
        total_chunks = int(data["total_chunks"])
        mime_type = str(
            data.get("mime_type")
            or mimetypes.guess_type(original_name)[0]
            or "application/octet-stream"
        )
        stored_rel = f"{sanitize_filename(mission_code)}/{original_name}"

        with get_session() as db:
            existing_ts = TransferRepository.get_by_uid(db, transfer_uid)
            if existing_ts is not None:
                self._send_ctrl_reply(
                    addr,
                    PacketType.ACK,
                    seq_num,
                    {
                        "req_id": req_id,
                        "ok": True,
                        "file_id": existing_ts.file_id,
                        "transfer_uid": transfer_uid,
                    },
                )
                return

            mission = MissionRepository.get_by_code(db, mission_code)
            if mission is None:
                self._send_ctrl_reply(
                    addr,
                    PacketType.ERROR,
                    seq_num,
                    {"req_id": req_id, "ok": False, "error": "Mission not found"},
                )
                return

            mfile = MissionRepository.add_file(
                db,
                mission_id=mission.id,
                original_name=original_name,
                stored_path=stored_rel,
                file_size=file_size,
                sha256_expected=sha256_expected,
                file_role=file_role,
                mime_type=mime_type,
                total_chunks=total_chunks,
            )
            TransferRepository.create_session(
                db,
                file_id=mfile.id,
                transfer_uid=transfer_uid,
                direction="CLIENT_TO_SERVER",
            )
            mission_id = mission.id
            file_id = mfile.id

        with self._lock:
            self._transfer_map[transfer_uid] = {
                "mission_id": mission_id,
                "mission_code": mission_code,
                "file_id": file_id,
                "file_role": file_role,
            }

        self._send_ctrl_reply(
            addr, PacketType.ACK, seq_num, {"req_id": req_id, "ok": True, "file_id": file_id}
        )

    def _op_transfer_report(
        self,
        data: dict[str, Any],
        sess: dict[str, Any],
        req_id: str,
        seq_num: int,
        addr: tuple[str, int],
    ) -> None:
        transfer_uid = str(data["transfer_uid"])
        with get_session() as db:
            ts = TransferRepository.get_by_uid(db, transfer_uid)
            if ts is not None:
                ts.packets_sent = int(data.get("packets_sent", 0))
                ts.packets_lost = int(data.get("packets_lost", 0))
                ts.packets_retransmitted = int(data.get("packets_retransmitted", 0))
                ts.packets_out_of_order = max(
                    ts.packets_out_of_order, int(data.get("packets_out_of_order", 0))
                )
                ts.packets_corrupted = max(
                    ts.packets_corrupted, int(data.get("packets_corrupted", 0))
                )
                ts.avg_rtt_ms = Decimal(str(round(float(data.get("avg_rtt_ms", 0.0)), 2)))
                ts.avg_speed_kbps = Decimal(str(round(float(data.get("avg_speed_kbps", 0.0)), 2)))
                ts.simulated_loss_pct = Decimal(
                    str(round(float(data.get("simulated_loss_pct", 0.0)), 2))
                )
                ts.simulated_reorder_pct = Decimal(
                    str(round(float(data.get("simulated_reorder_pct", 0.0)), 2))
                )
                db.flush()

        self._send_ctrl_reply(addr, PacketType.ACK, seq_num, {"req_id": req_id, "ok": True})

    def _op_chat_send(
        self,
        data: dict[str, Any],
        sess: dict[str, Any],
        req_id: str,
        seq_num: int,
        addr: tuple[str, int],
    ) -> None:
        mission_code = str(data["mission_code"])
        content = str(data["content"])

        with get_session() as db:
            mission = MissionRepository.get_by_code(db, mission_code)
            if mission is None:
                self._send_ctrl_reply(
                    addr,
                    PacketType.ERROR,
                    seq_num,
                    {"req_id": req_id, "ok": False, "error": "Mission not found"},
                )
                return
            MissionRepository.add_message(
                db,
                mission_id=mission.id,
                sender_user_id=sess["user_id"],
                sender_role="FIELD_STATION",
                content=content,
            )

        if self.on_message_received is not None:
            self.on_message_received(mission_code, "FIELD_STATION", content)

        self._send_ctrl_reply(addr, PacketType.ACK, seq_num, {"req_id": req_id, "ok": True})

    def _on_rudp_file_received(
        self, transfer_uid: str, output_path: Path, ok: bool, actual_sha: str
    ) -> None:
        with self._lock:
            tinfo = self._transfer_map.get(transfer_uid)
        if tinfo is None:
            return

        mission_id = tinfo["mission_id"]
        mission_code = tinfo["mission_code"]
        file_id = tinfo["file_id"]

        with get_session() as db:
            mfile = db.get(MissionFile, file_id)
            if mfile is not None:
                mfile.stored_path = f"{sanitize_filename(mission_code)}/{output_path.name}"
                mfile.sha256_actual = actual_sha
                mfile.is_verified = ok
                if ok:
                    mfile.received_chunks = mfile.total_chunks

            if ok:
                TransferRepository.mark_completed(db, transfer_uid, result="COMPLETED")
            else:
                TransferRepository.mark_failed(db, transfer_uid, result="HASH_MISMATCH")

            # Check if all ORIGINAL files for this mission are now verified
            stmt = select(MissionFile).where(
                MissionFile.mission_id == mission_id,
                MissionFile.file_role == "ORIGINAL",
            )
            originals = list(db.scalars(stmt).all())
            if originals and all(f.is_verified for f in originals):
                MissionRepository.update_status(db, mission_code, "PENDING_REVIEW")
                AuditRepository.log_action(
                    db,
                    action="TRANSFER_VERIFIED",
                    detail=f"mission={mission_code} all_originals_verified=True",
                )

        if self.on_mission_updated is not None:
            self.on_mission_updated(mission_code)

    def send_dispatch(
        self,
        mission_code: str,
        sender_user_id: int,
        content: str,
        target_station_code: Optional[str] = None,
    ) -> bool:
        """Persist a COMMAND_CENTER message to MySQL and push it via UDP to the Field Station."""
        with get_session() as db:
            mission = MissionRepository.get_by_code(db, mission_code)
            if mission is None:
                return False
            msg = MissionRepository.add_message(
                db,
                mission_id=mission.id,
                sender_user_id=sender_user_id,
                sender_role="COMMAND_CENTER",
                content=content,
            )
            if target_station_code is None:
                station = db.get(Station, mission.station_id)
                target_station_code = station.station_code if station is not None else None
            msg_id = msg.id

        if self.on_message_received is not None:
            self.on_message_received(mission_code, "COMMAND_CENTER", content)

        if target_station_code is None or self._ctrl_sock is None:
            return False

        with self._lock:
            target_addr = self._station_addrs.get(target_station_code)
        if target_addr is None:
            return False

        req_id = uuid.uuid4().hex
        ev = threading.Event()
        with self._lock:
            self._dispatch_acks[req_id] = ev

        payload = json.dumps(
            {
                "op": "SERVER_DISPATCH",
                "req_id": req_id,
                "msg_id": msg_id,
                "mission_code": mission_code,
                "sender_user_id": sender_user_id,
                "content": content,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        raw = RUDPPacket(
            pkt_type=PacketType.DISPATCH,
            timestamp_ms=monotonic_ms(),
            payload=payload,
        ).pack()

        delivered = False
        try:
            for _ in range(5):
                self._ctrl_sock.sendto(raw, target_addr)
                if ev.wait(timeout=0.3):
                    delivered = True
                    break
        finally:
            with self._lock:
                self._dispatch_acks.pop(req_id, None)
        return delivered

    def send_dispatch_file(
        self,
        mission_code: str,
        sender_user_id: int,
        file_path: Path,
        target_station_code: Optional[str] = None,
        encrypted: bool = False,
    ) -> TransferMetrics:
        """Send a dispatch file from Command Center to Field Station via Pure UDP."""
        fpath = Path(file_path)
        if not fpath.is_file():
            raise FileNotFoundError(f"Dispatch file not found: {fpath}")

        with get_session() as db:
            mission = MissionRepository.get_by_code(db, mission_code)
            if mission is None:
                raise ValueError(f"Mission '{mission_code}' not found.")
            if target_station_code is None:
                station = db.get(Station, mission.station_id)
                target_station_code = station.station_code if station is not None else None
            mission_id = mission.id
            station_id = mission.station_id

        if target_station_code is None:
            raise RuntimeError("Target station code could not be determined for dispatch file.")

        with self._lock:
            target_rudp = self._station_rudp_addrs.get(target_station_code)
        if target_rudp is None:
            raise RuntimeError(
                f"Station '{target_station_code}' has no active RUDP receiver port registered."
            )

        target_ip, target_port = target_rudp
        safe_name = sanitize_filename(fpath.name)
        file_size = fpath.stat().st_size
        chunk_size = ENCRYPTED_CHUNK_SIZE if encrypted else MAX_PAYLOAD_SIZE
        total_chunks = (file_size + chunk_size - 1) // chunk_size if file_size > 0 else 0
        sha_expected = sha256_file(fpath)
        transfer_uid = str(uuid.uuid4())
        mime_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"

        with RUDPSender(
            target_ip,
            target_port,
            aes_key=self.aes_key if encrypted else None,
        ) as sender:
            metrics = sender.send_file(
                fpath,
                priority=Priority.HIGH,
                encrypted=encrypted,
                compress=is_compressible_file(fpath),
                subdir=mission_code,
                is_dispatch_file=True,
                transfer_uid=transfer_uid,
            )

        with get_session() as db:
            mfile = MissionRepository.add_file(
                db,
                mission_id=mission_id,
                original_name=safe_name,
                stored_path=f"dispatch/{sanitize_filename(mission_code)}/{safe_name}",
                file_size=file_size,
                sha256_expected=sha_expected,
                file_role="DISPATCH",
                mime_type=mime_type,
                total_chunks=total_chunks,
            )
            mfile.sha256_actual = metrics.sha256_actual
            mfile.is_verified = metrics.verified
            if metrics.verified:
                mfile.received_chunks = total_chunks

            ts = TransferRepository.create_session(
                db,
                file_id=mfile.id,
                transfer_uid=transfer_uid,
                direction="SERVER_TO_CLIENT",
            )
            ts.packets_sent = metrics.packets_sent
            ts.packets_lost = metrics.packets_lost
            ts.packets_retransmitted = metrics.packets_retransmitted
            ts.packets_out_of_order = metrics.packets_out_of_order
            ts.packets_corrupted = metrics.packets_corrupted
            ts.avg_rtt_ms = Decimal(str(round(metrics.avg_rtt_ms, 2)))
            ts.avg_speed_kbps = Decimal(str(round(metrics.avg_speed_kbps, 2)))
            ts.result = metrics.result
            ts.completed_at = datetime.now(timezone.utc).replace(tzinfo=None)

            MissionRepository.add_message(
                db,
                mission_id=mission_id,
                sender_user_id=sender_user_id,
                sender_role="COMMAND_CENTER",
                content=f"[DISPATCH FILE] {safe_name} ({file_size} B)",
            )
            AuditRepository.log_action(
                db,
                action="DISPATCH_FILE_SENT",
                detail=f"mission={mission_code} file={safe_name} verified={metrics.verified}",
                user_id=sender_user_id,
                station_id=station_id,
            )

        if self.on_mission_updated is not None:
            self.on_mission_updated(mission_code)
        return metrics

    # --- UI Query Helpers (Phase 05 ready, return detached plain dicts) ---

    def list_missions(
        self, status: Optional[str] = None, priority: Optional[str] = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        with get_session() as db:
            missions = MissionRepository.list_missions(
                db, status=status, priority=priority, limit=limit
            )
            return [
                {
                    "id": m.id,
                    "mission_code": m.mission_code,
                    "station_id": m.station_id,
                    "user_id": m.user_id,
                    "title": m.title,
                    "category": m.category,
                    "location": m.location,
                    "latitude": float(m.latitude) if m.latitude is not None else None,
                    "longitude": float(m.longitude) if m.longitude is not None else None,
                    "priority": m.priority,
                    "status": m.status,
                    "description": m.description,
                    "command_note": m.command_note,
                    "created_at": m.created_at.isoformat(),
                }
                for m in missions
            ]

    def list_stations(self) -> list[dict[str, Any]]:
        with get_session() as db:
            stations = StationRepository.list_all(db)
            return [
                {
                    "id": s.id,
                    "station_code": s.station_code,
                    "station_name": s.station_name,
                    "os_platform": s.os_platform,
                    "last_ip": s.last_ip,
                    "status": s.status,
                    "last_seen_at": s.last_seen_at.isoformat() if s.last_seen_at else None,
                }
                for s in stations
            ]

    def get_mission_detail(self, mission_code: str) -> Optional[dict[str, Any]]:
        with get_session() as db:
            m = MissionRepository.get_by_code(db, mission_code)
            if m is None:
                return None
            files = []
            for f in m.files:
                sessions = [
                    {
                        "transfer_uid": ts.transfer_uid,
                        "packets_sent": ts.packets_sent,
                        "packets_lost": ts.packets_lost,
                        "packets_retransmitted": ts.packets_retransmitted,
                        "packets_out_of_order": ts.packets_out_of_order,
                        "packets_corrupted": ts.packets_corrupted,
                        "avg_rtt_ms": float(ts.avg_rtt_ms),
                        "avg_speed_kbps": float(ts.avg_speed_kbps),
                        "result": ts.result,
                    }
                    for ts in f.transfer_sessions
                ]
                files.append(
                    {
                        "id": f.id,
                        "file_role": f.file_role,
                        "original_name": f.original_name,
                        "stored_path": f.stored_path,
                        "file_size": f.file_size,
                        "sha256_expected": f.sha256_expected,
                        "sha256_actual": f.sha256_actual,
                        "is_verified": bool(f.is_verified),
                        "transfer_sessions": sessions,
                    }
                )
            messages = [
                {
                    "id": msg.id,
                    "sender_user_id": msg.sender_user_id,
                    "sender_role": msg.sender_role,
                    "content": msg.content,
                    "created_at": msg.created_at.isoformat(),
                }
                for msg in m.messages
            ]
            return {
                "id": m.id,
                "mission_code": m.mission_code,
                "title": m.title,
                "category": m.category,
                "location": m.location,
                "priority": m.priority,
                "status": m.status,
                "description": m.description,
                "command_note": m.command_note,
                "files": files,
                "messages": messages,
            }

    def update_mission_status(
        self,
        mission_code: str,
        status: str,
        command_note: Optional[str] = None,
        actor_user_id: Optional[int] = None,
    ) -> bool:
        with get_session() as db:
            m = MissionRepository.update_status(db, mission_code, status, command_note)
            if m is None:
                return False
            AuditRepository.log_action(
                db,
                action="MISSION_STATUS_UPDATED",
                detail=f"mission={mission_code} status={status}",
                user_id=actor_user_id,
            )
            return True

    def list_audit_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        with get_session() as db:
            logs = AuditRepository.list_recent(db, limit=limit)
            return [
                {
                    "id": entry.id,
                    "user_id": entry.user_id,
                    "station_id": entry.station_id,
                    "action": entry.action,
                    "detail": entry.detail,
                    "created_at": entry.created_at.isoformat(),
                }
                for entry in logs
            ]
