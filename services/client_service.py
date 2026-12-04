"""Field Station Client backend service (100% Pure UDP, NO MySQL / SQLAlchemy / Flet)."""

from __future__ import annotations

import json
import mimetypes
import platform
import socket
from contextlib import nullcontext
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from config.settings import sanitize_filename, settings
from core.chaos.simulator import ChaosConfig, ChaosSocket, ChaosStats
from core.rudp.constants import MAX_PAYLOAD_SIZE, PacketType, Priority
from core.rudp.packet import PacketError, RUDPPacket, monotonic_ms
from core.rudp.transport import (
    ENCRYPTED_CHUNK_SIZE,
    ProgressCallback,
    RUDPReceiver,
    RUDPSender,
    TransferMetrics,
    create_udp_socket,
    is_compressible_file,
)
from core.security.crypto import sha256_file
from services.discovery import DiscoveredServer, discover_servers
from services.media import generate_thumbnail, generate_video_thumbnail, is_image_file, is_video_file

DispatchCallback = Callable[[str, str], None]  # (mission_code, content)
DispatchFileCallback = Callable[[str, Path, bool, str], None]  # (mission_code, path, ok, sha)

_PRIORITY_MAP: dict[str, Priority] = {
    "CRITICAL": Priority.CRITICAL,
    "HIGH": Priority.HIGH,
    "NORMAL": Priority.NORMAL,
    "LOW": Priority.LOW,
}


class _Cancellation:
    """Combine a file's pause control with the public package cancel event."""
    def __init__(self, local: threading.Event, package: Optional[threading.Event]) -> None:
        self.local = local
        self.package = package

    def is_set(self) -> bool:
        return self.local.is_set() or (self.package is not None and self.package.is_set())


class FieldStationService:
    """Client-side orchestrator communicating exclusively via Pure UDP SOCK_DGRAM."""

    def __init__(
        self,
        *,
        heartbeat_interval_sec: float = 5.0,
        download_dir: Optional[Path] = None,
        on_dispatch_received: Optional[DispatchCallback] = None,
        on_dispatch_file_received: Optional[DispatchFileCallback] = None,
    ) -> None:
        self.heartbeat_interval_sec = heartbeat_interval_sec
        self.download_dir = Path(download_dir or (settings.storage_root / "client_downloads"))
        self.on_dispatch_received = on_dispatch_received
        self.on_dispatch_file_received = on_dispatch_file_received

        self.chaos_config = ChaosConfig(enabled=False)
        self.chaos_stats = ChaosStats()

        self.server_host: Optional[str] = None
        self.rudp_port: int = settings.rudp_port
        self.control_port: int = settings.rudp_port + 2
        self.session_token: Optional[str] = None
        self.user_id: Optional[int] = None
        self.role: Optional[str] = None
        self.station_id: Optional[int] = None
        self.station_code: Optional[str] = None
        self.aes_key: Optional[bytes] = None

        self._ctrl_sock: Optional[socket.socket] = None
        self._recv_thread: Optional[threading.Thread] = None
        self._hb_thread: Optional[threading.Thread] = None
        self._sender: Optional[RUDPSender] = None
        self._dispatch_receiver: Optional[RUDPReceiver] = None
        self._sender_lock = threading.Lock()
        self._running = False
        self._lock = threading.Lock()
        self._transfer_contexts: dict[str, dict[str, Any]] = {}
        self._pending_replies: dict[str, tuple[threading.Event, dict[str, Any]]] = {}

    @staticmethod
    def discover_lan_servers(
        discovery_port: int = settings.discovery_port,
        timeout: float = 1.5,
        broadcast_addrs: Iterable[str] = ("255.255.255.255", "127.0.0.1"),
    ) -> list[DiscoveredServer]:
        """Scan LAN for Command Center servers via UDP Broadcast."""
        return discover_servers(
            discovery_port=discovery_port,
            timeout=timeout,
            broadcast_addrs=broadcast_addrs,
        )

    def _ensure_control_started(self) -> None:
        if self._running:
            return
        sock = create_udp_socket()
        sock.bind(("0.0.0.0", 0))
        sock.settimeout(0.05)
        self._ctrl_sock = sock
        self._running = True
        self._recv_thread = threading.Thread(
            target=self._control_recv_loop, name="FieldStationCtrlRecvThread", daemon=True
        )
        self._recv_thread.start()

    def stop(self) -> None:
        """Stop heartbeat, shared RUDPSender, dispatch receiver, and close sockets (< 1s)."""
        self._running = False
        if self._hb_thread is not None:
            self._hb_thread.join(timeout=0.5)
            self._hb_thread = None
        if self._recv_thread is not None:
            self._recv_thread.join(timeout=0.5)
            self._recv_thread = None
        with self._sender_lock:
            if self._sender is not None:
                self._sender.stop()
                self._sender = None
        if self._dispatch_receiver is not None:
            self._dispatch_receiver.stop()
            self._dispatch_receiver = None
        if self._ctrl_sock is not None:
            try:
                self._ctrl_sock.close()
            except OSError:
                pass
            self._ctrl_sock = None
        self.session_token = None

    def _get_or_start_sender(self) -> RUDPSender:
        """Return the shared persistent RUDPSender for this session."""
        assert self.server_host is not None
        with self._sender_lock:
            if self._sender is None:
                self._sender = RUDPSender(
                    self.server_host,
                    self.rudp_port,
                    aes_key=self.aes_key,
                    socket_factory=lambda: ChaosSocket(
                        config=self.chaos_config, stats=self.chaos_stats
                    ),
                )
                self._sender.start()
            elif self.aes_key is not None and self._sender.aes_key != self.aes_key:
                self._sender.aes_key = self.aes_key
            return self._sender

    def _on_client_dispatch_file(
        self, transfer_uid: str, output_path: Path, ok: bool, actual_sha: str
    ) -> None:
        mission_code = output_path.parent.name if output_path.parent != self.download_dir else ""
        if self.on_dispatch_file_received is not None:
            self.on_dispatch_file_received(mission_code, output_path, ok, actual_sha)

    def __enter__(self) -> "FieldStationService":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop()

    def _control_recv_loop(self) -> None:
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

            if pkt.pkt_type in (PacketType.ACK, PacketType.ERROR):
                try:
                    data = json.loads(pkt.payload.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                req_id = data.get("req_id")
                if req_id:
                    with self._lock:
                        entry = self._pending_replies.get(req_id)
                    if entry is not None:
                        ev, holder = entry
                        holder.update(data)
                        ev.set()
            elif pkt.pkt_type == PacketType.DISPATCH:
                self._handle_server_dispatch(pkt, addr)

    def _handle_server_dispatch(self, pkt: RUDPPacket, addr: tuple[str, int]) -> None:
        try:
            data = json.loads(pkt.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return

        if data.get("op") != "SERVER_DISPATCH":
            return

        req_id = data.get("req_id")
        if req_id and self._ctrl_sock is not None:
            ack = RUDPPacket(
                pkt_type=PacketType.ACK,
                timestamp_ms=pkt.timestamp_ms,
                payload=json.dumps({"req_id": req_id, "ok": True}, separators=(",", ":")).encode(
                    "utf-8"
                ),
            ).pack()
            try:
                self._ctrl_sock.sendto(ack, addr)
            except OSError:
                pass

        if self.on_dispatch_received is not None:
            self.on_dispatch_received(
                str(data.get("mission_code", "")),
                str(data.get("content", "")),
            )

    def _send_control_request(
        self, payload_dict: dict[str, Any], *, timeout: float = 1.0, retries: int = 6
    ) -> dict[str, Any]:
        assert self._ctrl_sock is not None and self.server_host is not None
        req_id = str(payload_dict.get("req_id") or uuid.uuid4().hex)
        payload_dict["req_id"] = req_id
        ev = threading.Event()
        holder: dict[str, Any] = {}

        with self._lock:
            self._pending_replies[req_id] = (ev, holder)

        raw = RUDPPacket(
            pkt_type=PacketType.DISPATCH,
            timestamp_ms=monotonic_ms(),
            payload=json.dumps(payload_dict, separators=(",", ":")).encode("utf-8"),
        ).pack()

        try:
            for _ in range(retries):
                ev.clear()
                self._ctrl_sock.sendto(raw, (self.server_host, self.control_port))
                if ev.wait(timeout=timeout):
                    return holder
            raise TimeoutError(f"UDP control request timed out for op={payload_dict.get('op')}")
        finally:
            with self._lock:
                self._pending_replies.pop(req_id, None)

    def connect_and_authenticate(
        self,
        *,
        server_host: str,
        rudp_port: int,
        control_port: int,
        username: str,
        password: str,
        station_code: str,
        station_name: str,
    ) -> dict[str, Any]:
        """Authenticate against Command Center over Pure UDP and start Heartbeat."""
        self.server_host = server_host
        self.rudp_port = rudp_port
        self.control_port = control_port
        self.station_code = station_code
        self._ensure_control_started()
        assert self._ctrl_sock is not None

        if self._dispatch_receiver is None:
            self.download_dir.mkdir(parents=True, exist_ok=True)
            self._dispatch_receiver = RUDPReceiver(
                "0.0.0.0",
                0,
                output_dir=self.download_dir,
                checkpoint_dir=self.download_dir / ".checkpoints",
                aes_key=self.aes_key,
                on_file_received=self._on_client_dispatch_file,
            )
            self._dispatch_receiver.start()

        listen_port = int(self._ctrl_sock.getsockname()[1])
        resp = self._send_control_request(
            {
                "op": "AUTH_REQ",
                "username": username,
                "password": password,
                "station_code": station_code,
                "station_name": station_name,
                "os_platform": f"{platform.system()} {platform.release()}",
                "client_listen_port": listen_port,
                "client_rudp_port": self._dispatch_receiver.port,
            }
        )
        if not resp.get("ok"):
            return resp

        self.session_token = str(resp["session_token"])
        self.user_id = int(resp["user_id"])
        self.role = str(resp["role"])
        self.station_id = int(resp["station_id"])
        if resp.get("aes_enabled") and resp.get("aes_key_hex"):
            self.aes_key = bytes.fromhex(str(resp["aes_key_hex"]))
            if self._dispatch_receiver is not None:
                self._dispatch_receiver.aes_key = self.aes_key

        self._get_or_start_sender()

        if self._hb_thread is None or not self._hb_thread.is_alive():
            self._hb_thread = threading.Thread(
                target=self._heartbeat_loop, name="FieldStationHeartbeatThread", daemon=True
            )
            self._hb_thread.start()

        return resp

    def _heartbeat_loop(self) -> None:
        while self._running:
            time.sleep(self.heartbeat_interval_sec)
            if not self._running or self.session_token is None or self._ctrl_sock is None:
                continue
            assert self.server_host is not None
            pkt = RUDPPacket(
                pkt_type=PacketType.HEARTBEAT,
                timestamp_ms=monotonic_ms(),
                payload=json.dumps(
                    {
                        "session_token": self.session_token,
                        "station_code": self.station_code,
                        "status": "ONLINE",
                    },
                    separators=(",", ":"),
                ).encode("utf-8"),
            ).pack()
            try:
                self._ctrl_sock.sendto(pkt, (self.server_host, self.control_port))
            except OSError:
                pass

    def send_mission_package(
        self,
        *,
        files: list[Path],
        title: str,
        category: str = "INCIDENT",
        location: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        priority: str = "NORMAL",
        description: Optional[str] = None,
        encrypted: bool = False,
        fast_thumbnail_first: bool = True,
        auto_compress: bool = True,
        mission_code: Optional[str] = None,
        on_progress: Optional[ProgressCallback] = None,
        cancel_event: Optional[threading.Event] = None,
        on_file_queued: Optional[Callable[[str, str, str, int, Path, Priority, bool], None]] = None,
        on_file_finished: Optional[Callable[[TransferMetrics], None]] = None,
    ) -> dict[str, Any]:
        """Create a mission, send P0 thumbnails first, then original files over Pure UDP."""
        if not self.session_token or not self.server_host:
            raise RuntimeError("Client must be authenticated before sending a mission package.")

        prio_str = priority.upper()
        prio_enum = _PRIORITY_MAP.get(prio_str, Priority.NORMAL)
        code = mission_code or (
            f"MSN-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        )

        create_resp = self._send_control_request(
            {
                "op": "MISSION_CREATE",
                "session_token": self.session_token,
                "mission_code": code,
                "title": title,
                "category": category,
                "location": location,
                "latitude": latitude,
                "longitude": longitude,
                "priority": prio_str,
                "description": description,
            }
        )
        if not create_resp.get("ok"):
            raise RuntimeError(f"MISSION_CREATE failed: {create_resp}")

        chunk_size = ENCRYPTED_CHUNK_SIZE if encrypted else MAX_PAYLOAD_SIZE
        transfer_jobs: list[tuple[Path, Priority, str, str]] = []

        # Retain thumbnail sources so a paused thumbnail can resume after the package returns.
        retained_thumbs = self.download_dir / ".outgoing_thumbnails" / sanitize_filename(code)
        retained_thumbs.mkdir(parents=True, exist_ok=True)
        with nullcontext(str(retained_thumbs)) as tmp_thumb_dir:
            thumb_dir = Path(tmp_thumb_dir)
            max_bytes = settings.max_file_size_mb * 1024 * 1024
            for raw_path in files:
                fpath = Path(raw_path)
                o_size = fpath.stat().st_size
                if o_size > max_bytes:
                    raise ValueError(
                        f"File '{fpath.name}' ({o_size} bytes) exceeds MAX_FILE_SIZE_MB={settings.max_file_size_mb}."
                    )

                if fast_thumbnail_first:
                    thumb: Optional[Path] = None
                    if is_image_file(fpath):
                        thumb = generate_thumbnail(fpath, thumb_dir)
                    elif is_video_file(fpath):
                        thumb = generate_video_thumbnail(fpath, thumb_dir)
                    if thumb is not None:
                        t_uid = str(uuid.uuid4())
                        t_size = thumb.stat().st_size
                        t_chunks = (t_size + chunk_size - 1) // chunk_size if t_size > 0 else 0
                        self._register_file(
                            mission_code=code,
                            transfer_uid=t_uid,
                            file_path=thumb,
                            file_role="THUMBNAIL",
                            file_size=t_size,
                            total_chunks=t_chunks,
                        )
                        transfer_jobs.append((thumb, Priority.CRITICAL, "THUMBNAIL", t_uid))
                        self._remember_transfer(t_uid, thumb, code, Priority.CRITICAL, encrypted, auto_compress, cancel_event)
                        if on_file_queued is not None:
                            on_file_queued(t_uid, thumb.name, "THUMBNAIL", t_chunks, thumb, Priority.CRITICAL, encrypted)

                o_uid = str(uuid.uuid4())
                o_chunks = (o_size + chunk_size - 1) // chunk_size if o_size > 0 else 0
                self._register_file(
                    mission_code=code,
                    transfer_uid=o_uid,
                    file_path=fpath,
                    file_role="ORIGINAL",
                    file_size=o_size,
                    total_chunks=o_chunks,
                )
                transfer_jobs.append((fpath, prio_enum, "ORIGINAL", o_uid))
                self._remember_transfer(o_uid, fpath, code, prio_enum, encrypted, auto_compress, cancel_event)
                if on_file_queued is not None:
                    on_file_queued(o_uid, fpath.name, "ORIGINAL", o_chunks, fpath, prio_enum, encrypted)

            metrics_list: list[TransferMetrics] = []
            sender = self._get_or_start_sender()
            submitted_uids: list[str] = []
            for job_path, job_prio, _, job_uid in transfer_jobs:
                sender.submit_transfer(
                    job_path,
                    priority=job_prio,
                    encrypted=encrypted,
                    compress=(auto_compress and is_compressible_file(job_path)),
                    subdir=code,
                    transfer_uid=job_uid,
                    on_progress=on_progress,
                    cancel_event=_Cancellation(self._transfer_contexts[job_uid]["cancel_event"], cancel_event),
                )
                submitted_uids.append(job_uid)

            pending = set(submitted_uids)
            deadline = time.monotonic() + float(settings.transfer_timeout_sec)
            while pending:
                for job_uid in list(pending):
                    m = sender.transfer_result(job_uid)
                    if m is None:
                        continue
                    self._report_transfer(m)
                    metrics_list.append(m)
                    pending.remove(job_uid)
                    if on_file_finished is not None:
                        on_file_finished(m)
                if pending:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Mission package transfer timed out")
                    time.sleep(0.01)

        return {
            "mission_code": code,
            "all_verified": all(m.verified for m in metrics_list),
            "metrics": metrics_list,
        }

    def _remember_transfer(self, uid: str, path: Path, subdir: str, priority: Priority,
                           encrypted: bool, auto_compress: bool,
                           package_cancel_event: Optional[threading.Event]) -> None:
        self._transfer_contexts[uid] = {
            "file_path": path, "subdir": subdir, "priority": priority,
            "encrypted": encrypted, "auto_compress": auto_compress,
            "cancel_event": threading.Event(),
        }
        if package_cancel_event is not None and package_cancel_event.is_set():
            self._transfer_contexts[uid]["cancel_event"].set()

    def get_transfer_context(self, transfer_uid: str) -> dict[str, Any]:
        return dict(self._transfer_contexts.get(transfer_uid, {}))

    def _report_transfer(self, m: TransferMetrics) -> None:
        chaos_snap = self.chaos_config.snapshot()
        self._send_control_request({
            "op": "TRANSFER_REPORT", "session_token": self.session_token,
            "transfer_uid": m.transfer_uid, "packets_sent": m.packets_sent,
            "packets_lost": m.packets_lost, "packets_retransmitted": m.packets_retransmitted,
            "packets_out_of_order": m.packets_out_of_order, "packets_corrupted": m.packets_corrupted,
            "avg_rtt_ms": m.avg_rtt_ms, "avg_speed_kbps": m.avg_speed_kbps,
            "simulated_loss_pct": chaos_snap.loss_pct if chaos_snap.enabled else 0.0,
            "simulated_reorder_pct": chaos_snap.reorder_pct if chaos_snap.enabled else 0.0,
            "result": m.result,
        })

    def resume_file_transfer(
        self,
        *,
        file_path: Path,
        transfer_uid: str,
        priority: Priority = Priority.NORMAL,
        encrypted: bool = False,
        auto_compress: bool = True,
        subdir: str = "",
        on_progress: Optional[ProgressCallback] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> TransferMetrics:
        """Resume a previously paused transfer using its existing transfer_uid."""
        if not self.session_token or not self.server_host:
            raise RuntimeError("Client must be authenticated before resuming transfer.")
        context = self.get_transfer_context(transfer_uid)
        subdir = context.get("subdir", subdir)
        auto_compress = context.get("auto_compress", auto_compress)
        encrypted = context.get("encrypted", encrypted)
        priority = context.get("priority", priority)
        if context:
            file_path = context["file_path"]
            self._transfer_contexts[transfer_uid]["cancel_event"] = cancel_event or threading.Event()
            cancel_event = self._transfer_contexts[transfer_uid]["cancel_event"]
        sender = self._get_or_start_sender()
        m = sender.send_file(
            file_path,
            priority=priority,
            encrypted=encrypted,
            compress=(auto_compress and is_compressible_file(file_path)),
            subdir=subdir,
            transfer_uid=transfer_uid,
            on_progress=on_progress,
            cancel_event=cancel_event,
        )

        self._report_transfer(m)
        return m

    def _register_file(
        self,
        *,
        mission_code: str,
        transfer_uid: str,
        file_path: Path,
        file_role: str,
        file_size: int,
        total_chunks: int,
    ) -> None:
        safe_name = sanitize_filename(file_path.name)
        mime_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
        resp = self._send_control_request(
            {
                "op": "FILE_REGISTER",
                "session_token": self.session_token,
                "mission_code": mission_code,
                "transfer_uid": transfer_uid,
                "original_name": safe_name,
                "file_role": file_role,
                "file_size": file_size,
                "mime_type": mime_type,
                "sha256_expected": sha256_file(file_path),
                "total_chunks": total_chunks,
            }
        )
        if not resp.get("ok"):
            raise RuntimeError(f"FILE_REGISTER failed: {resp}")

    def send_dispatch_message(self, mission_code: str, content: str) -> bool:
        """Send a field-station chat message to Command Center over Pure UDP."""
        if not self.session_token:
            return False
        resp = self._send_control_request(
            {
                "op": "CHAT_SEND",
                "session_token": self.session_token,
                "mission_code": mission_code,
                "content": content,
            }
        )
        return bool(resp.get("ok", False))
