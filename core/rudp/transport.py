"""Pure UDP (SOCK_DGRAM) Priority RUDP Transport Engine (Sender & Receiver)."""

from __future__ import annotations

import json
import re
import select
import socket
import struct
import threading
import time
import uuid
import zlib
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from cryptography.exceptions import InvalidTag

from config.settings import sanitize_filename, settings
from core.rudp.constants import (
    MAX_PAYLOAD_SIZE,
    MAX_WINDOW_SIZE,
    PacketFlags,
    PacketType,
    Priority,
)
from core.rudp.packet import (
    PacketCorruptedError,
    PacketError,
    RUDPPacket,
    monotonic_ms,
    pack_nack_payload,
    pack_sack_payload,
    unpack_nack_payload,
    unpack_sack_payload,
)
from core.rudp.reassembly import ChunkInsertResult, ReassemblyBuffer
from core.rudp.rtt import RTTEstimator
from core.rudp.scheduler import PriorityScheduler
from core.rudp.window import SelectiveRepeatWindow
from core.security.crypto import decrypt_aes_gcm, encrypt_aes_gcm, sha256_file

AES_GCM_OVERHEAD: int = 28  # 12B nonce + 16B tag
ENCRYPTED_CHUNK_SIZE: int = MAX_PAYLOAD_SIZE - AES_GCM_OVERHEAD  # 1172 bytes
DEFAULT_SOCKET_BUFFER_SIZE: int = 4 * 1024 * 1024  # 4 MiB
COMPRESSIBLE_EXTENSIONS: frozenset[str] = frozenset(
    {".txt", ".csv", ".json", ".log", ".xml", ".md", ".pdf", ".bmp", ".wav", ".svg"}
)


def is_compressible_file(path: Path) -> bool:
    """Return True if file extension typically benefits from zlib compression."""
    return Path(path).suffix.lower() in COMPRESSIBLE_EXTENSIONS
SocketFactory = Callable[[], Any]
ProgressCallback = Callable[[str, int, int, float], None]
FileReceivedCallback = Callable[[str, Path, bool, str], None]


def create_udp_socket() -> socket.socket:
    """Create a cross-OS UDP (SOCK_DGRAM) socket with tuned buffer sizes."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for opt in (socket.SO_RCVBUF, socket.SO_SNDBUF):
        try:
            sock.setsockopt(socket.SOL_SOCKET, opt, DEFAULT_SOCKET_BUFFER_SIZE)
        except OSError:
            pass
    sock.settimeout(0.01)
    return sock


def _build_chunk_aad(transfer_id: int, seq_num: int) -> bytes:
    """Bind AES-256-GCM AAD to (transfer_id, seq_num) to prevent chunk swapping."""
    return struct.pack("!II", transfer_id & 0xFFFFFFFF, seq_num & 0xFFFFFFFF)


@dataclass
class TransferMetrics:
    """Statistics for a completed, paused, or failed RUDP transfer session."""

    transfer_uid: str
    file_path: str
    output_path: str
    file_size: int
    priority: int
    packets_sent: int = 0
    packets_lost: int = 0
    packets_retransmitted: int = 0
    packets_out_of_order: int = 0
    packets_corrupted: int = 0
    avg_rtt_ms: float = 0.0
    avg_speed_kbps: float = 0.0
    sha256_expected: str = ""
    sha256_actual: str = ""
    verified: bool = False
    resumed_chunks: int = 0
    elapsed_sec: float = 0.0
    result: str = "IN_PROGRESS"
    completed_at_monotonic: float = 0.0
    payload_bytes_sent: int = 0


@dataclass
class _ReceiverSession:
    transfer_id: int
    transfer_uid: str
    addr: tuple[str, int]
    buffer: ReassemblyBuffer
    output_path: Path
    encrypted: bool
    resumed: bool
    last_ack_time: float = 0.0
    last_nack_time: float = 0.0
    last_checkpoint_time: float = 0.0
    packets_since_ack: int = 0
    last_checkpoint_chunks: int = 0
    packets_corrupted: int = 0
    finalized_result: Optional[dict[str, Any]] = None


class RUDPReceiver:
    """Multi-session Pure UDP RUDP Receiver running in a background thread."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 9900,
        *,
        output_dir: Path,
        checkpoint_dir: Path,
        aes_key: Optional[bytes] = None,
        socket_factory: Optional[SocketFactory] = None,
        on_file_received: Optional[FileReceivedCallback] = None,
        checkpoint_interval_chunks: int = 2048,
        checkpoint_interval_sec: float = 1.5,
    ) -> None:
        self.host = host
        self._requested_port = port
        self.output_dir = Path(output_dir)
        self.checkpoint_dir = Path(checkpoint_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
        self.aes_key = aes_key
        self._socket_factory = socket_factory or create_udp_socket
        self.on_file_received = on_file_received
        self.checkpoint_interval_chunks = checkpoint_interval_chunks
        self.checkpoint_interval_sec = checkpoint_interval_sec

        self._sock: Optional[Any] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.Lock()
        self._next_transfer_id = 1
        self._sessions_by_id: dict[int, _ReceiverSession] = {}
        self._sessions_by_uid: dict[str, _ReceiverSession] = {}
        self.global_packets_corrupted: int = 0

    @property
    def port(self) -> int:
        """Return bound UDP port (useful when initialized with port=0)."""
        if self._sock is not None:
            return int(self._sock.getsockname()[1])
        return self._requested_port

    def start(self) -> None:
        """Bind UDP socket and start the receiver background thread."""
        if self._running:
            return
        self._sock = self._socket_factory()
        self._sock.bind((self.host, self._requested_port))
        self._sock.settimeout(0.01)
        self._running = True
        self._thread = threading.Thread(
            target=self._recv_loop, name="RUDPReceiverThread", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop the receiver thread, flush checkpoints, and close socket cleanly (< 1s)."""
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=0.8)
            self._thread = None

        with self._lock:
            for session in self._sessions_by_id.values():
                if session.finalized_result is None:
                    try:
                        session.buffer.save_checkpoint()
                    except OSError:
                        pass
                session.buffer.close()
            self._sessions_by_id.clear()
            self._sessions_by_uid.clear()

        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def __enter__(self) -> "RUDPReceiver":
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop()

    def _send_packet(self, pkt: RUDPPacket, addr: tuple[str, int]) -> None:
        if self._sock is not None and self._running:
            try:
                self._sock.sendto(pkt.pack(), addr)
            except OSError:
                pass

    def _recv_loop(self) -> None:
        assert self._sock is not None
        self._sock.settimeout(0.0)
        while self._running:
            try:
                readable, _, _ = select.select([self._sock], [], [], 0.005)
            except (OSError, ValueError, TypeError):
                readable = [self._sock]

            if not readable:
                self._flush_delayed_acks()
                continue

            for _ in range(256):
                try:
                    raw, addr = self._sock.recvfrom(4096)
                except (BlockingIOError, socket.timeout, TimeoutError):
                    break
                except OSError:
                    return

                try:
                    pkt = RUDPPacket.unpack(raw)
                except PacketCorruptedError:
                    self.global_packets_corrupted += 1
                    continue
                except PacketError:
                    continue

                now = time.monotonic()
                if pkt.pkt_type == PacketType.SYN:
                    self._handle_syn(pkt, addr, now)
                elif pkt.pkt_type == PacketType.RESUME_REQ:
                    self._handle_resume_req(pkt, addr)
                elif pkt.pkt_type == PacketType.DATA:
                    self._handle_data(pkt, addr, now)
                elif pkt.pkt_type == PacketType.FIN:
                    self._handle_fin(pkt, addr)

            self._flush_delayed_acks()

    def _handle_syn(self, pkt: RUDPPacket, addr: tuple[str, int], now: float) -> None:
        try:
            meta = json.loads(pkt.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return

        try:
            if not isinstance(meta, dict):
                return
            transfer_uid = meta["transfer_uid"]
            if not isinstance(transfer_uid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", transfer_uid):
                return
            filename = sanitize_filename(str(meta.get("filename", f"{transfer_uid}.bin")))
            subdir_raw = str(meta.get("subdir", "")).strip()
            file_size = meta["file_size"]
            chunk_size = meta["chunk_size"]
            total_chunks = meta["total_chunks"]
            if any(type(value) is not int for value in (file_size, chunk_size, total_chunks)):
                return
            encrypted = meta.get("encrypted", False)
            if type(encrypted) is not bool:
                return
            maximum_chunk = ENCRYPTED_CHUNK_SIZE if encrypted else MAX_PAYLOAD_SIZE
            if not 0 <= file_size <= settings.max_file_size_mb * 1024 * 1024 or not 1 <= chunk_size <= maximum_chunk:
                return
            if total_chunks != (file_size + chunk_size - 1) // chunk_size:
                return
            max_chunks = (settings.max_file_size_mb * 1024 * 1024 + ENCRYPTED_CHUNK_SIZE - 1) // ENCRYPTED_CHUNK_SIZE
            if total_chunks > max_chunks or (encrypted and self.aes_key is None):
                return
            sha256_expected = str(meta["sha256_expected"]).lower()
            if not re.fullmatch(r"[0-9a-f]{64}", sha256_expected):
                return
        except (KeyError, TypeError, ValueError):
            return

        with self._lock:
            session = self._sessions_by_uid.get(transfer_uid)
            if session is None:
                tid = self._next_transfer_id
                self._next_transfer_id += 1
                if subdir_raw:
                    output_path = self.output_dir / sanitize_filename(subdir_raw) / filename
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                else:
                    output_path = self.output_dir / filename
                resumed = False

                meta_file = self.checkpoint_dir / f"{transfer_uid}.meta"
                part_file = self.checkpoint_dir / f"{transfer_uid}.part"
                if meta_file.exists() and part_file.exists():
                    try:
                        loaded = ReassemblyBuffer.load_checkpoint(
                            self.checkpoint_dir, transfer_uid
                        )
                        if (
                            loaded.sha256_expected == sha256_expected
                            and loaded.file_size == file_size
                            and loaded.chunk_size == chunk_size
                            and loaded.total_chunks == total_chunks
                        ):
                            buf = loaded
                            resumed = True
                        else:
                            loaded.close()
                            buf = ReassemblyBuffer(
                                transfer_uid=transfer_uid,
                                total_chunks=total_chunks,
                                file_size=file_size,
                                chunk_size=chunk_size,
                                sha256_expected=sha256_expected,
                                checkpoint_dir=self.checkpoint_dir,
                            )
                    except (OSError, ValueError, KeyError):
                        buf = ReassemblyBuffer(
                            transfer_uid=transfer_uid,
                            total_chunks=total_chunks,
                            file_size=file_size,
                            chunk_size=chunk_size,
                            sha256_expected=sha256_expected,
                            checkpoint_dir=self.checkpoint_dir,
                        )
                else:
                    buf = ReassemblyBuffer(
                        transfer_uid=transfer_uid,
                        total_chunks=total_chunks,
                        file_size=file_size,
                        chunk_size=chunk_size,
                        sha256_expected=sha256_expected,
                        checkpoint_dir=self.checkpoint_dir,
                    )

                session = _ReceiverSession(
                    transfer_id=tid,
                    transfer_uid=transfer_uid,
                    addr=addr,
                    buffer=buf,
                    output_path=output_path,
                    encrypted=encrypted,
                    resumed=resumed,
                    last_ack_time=now,
                    last_checkpoint_chunks=buf.received_count,
                )
                self._sessions_by_id[tid] = session
                self._sessions_by_uid[transfer_uid] = session
            else:
                if (session.buffer.file_size != file_size
                    or session.buffer.chunk_size != chunk_size
                    or session.buffer.total_chunks != total_chunks
                    or session.buffer.sha256_expected != sha256_expected
                    or session.output_path.name != filename):
                    return
                session.addr = addr
                session.resumed = session.buffer.received_count > 0

        syn_ack_payload = json.dumps(
            {
                "transfer_id": session.transfer_id,
                "resumed": session.resumed,
                "expected_seq": session.buffer.expected_seq,
                "received_chunks": session.buffer.received_count,
                "total_chunks": session.buffer.total_chunks,
            },
            separators=(",", ":"),
        ).encode("utf-8")

        ack_pkt = RUDPPacket(
            pkt_type=PacketType.SYN_ACK,
            transfer_id=session.transfer_id,
            ack_num=session.buffer.expected_seq,
            timestamp_ms=pkt.timestamp_ms,
            payload=syn_ack_payload,
        )
        self._send_packet(ack_pkt, addr)

    def _handle_resume_req(self, pkt: RUDPPacket, addr: tuple[str, int]) -> None:
        with self._lock:
            session = self._sessions_by_id.get(pkt.transfer_id)
        if session is None:
            return

        offset = pkt.seq_num
        max_per_pkt = 250
        missing: list[int] = []
        has_more = 0
        buf = session.buffer
        for seq in range(offset, buf.total_chunks):
            if not buf._has_chunk(seq):
                if len(missing) >= max_per_pkt:
                    has_more = 1
                    break
                missing.append(seq)

        payload = struct.pack(f"!HH{len(missing)}I", has_more, len(missing), *missing)
        res_pkt = RUDPPacket(
            pkt_type=PacketType.RESUME_RES,
            transfer_id=session.transfer_id,
            seq_num=offset,
            timestamp_ms=pkt.timestamp_ms,
            payload=payload,
        )
        self._send_packet(res_pkt, addr)

    def _handle_data(self, pkt: RUDPPacket, addr: tuple[str, int], now: float) -> None:
        with self._lock:
            session = self._sessions_by_id.get(pkt.transfer_id)
        if session is None or session.finalized_result is not None:
            return

        session.addr = addr
        data = pkt.payload
        if pkt.flags & PacketFlags.ENCRYPTED:
            if self.aes_key is None:
                return
            try:
                data = decrypt_aes_gcm(
                    self.aes_key,
                    pkt.payload,
                    aad=_build_chunk_aad(pkt.transfer_id, pkt.seq_num),
                )
            except (InvalidTag, ValueError):
                session.packets_corrupted += 1
                return

        if pkt.flags & PacketFlags.COMPRESSED:
            try:
                inflater = zlib.decompressobj()
                data = inflater.decompress(data, session.buffer.chunk_size + 1)
                if len(data) > session.buffer.chunk_size or not inflater.eof or inflater.unused_data or inflater.unconsumed_tail:
                    raise zlib.error("Invalid or oversized compressed chunk")
            except zlib.error:
                session.packets_corrupted += 1
                return

        res = session.buffer.receive_chunk(pkt.seq_num, data)
        session.packets_since_ack += 1

        if (
            (
                session.buffer.received_count - session.last_checkpoint_chunks
                >= self.checkpoint_interval_chunks
            )
            or ((now - session.last_checkpoint_time) >= self.checkpoint_interval_sec)
        ):
            session.buffer.save_checkpoint()
            session.last_checkpoint_chunks = session.buffer.received_count
            session.last_checkpoint_time = now

        should_ack = (
            res == ChunkInsertResult.ACCEPTED_OUT_OF_ORDER
            or session.packets_since_ack >= 16
            or (now - session.last_ack_time) >= 0.005
            or session.buffer.is_complete
        )
        if should_ack:
            self._send_ack_for_session(session, pkt.timestamp_ms, now)

        if res == ChunkInsertResult.ACCEPTED_OUT_OF_ORDER and (now - session.last_nack_time) >= 0.02:
            missing = session.buffer.get_missing_seqs(max_count=64)
            if missing:
                nack_pkt = RUDPPacket(
                    pkt_type=PacketType.NACK,
                    transfer_id=session.transfer_id,
                    ack_num=session.buffer.expected_seq,
                    timestamp_ms=pkt.timestamp_ms,
                    payload=pack_nack_payload(missing),
                )
                self._send_packet(nack_pkt, addr)
                session.last_nack_time = now

    def _send_ack_for_session(
        self, session: _ReceiverSession, echo_ts: int, now: float
    ) -> None:
        ack_num = session.buffer.expected_seq
        sacks = session.buffer.get_sack_seqs(max_count=256)
        flags = PacketFlags.HAS_SACK if sacks else PacketFlags.NONE
        payload = pack_sack_payload(ack_num, sacks) if sacks else b""
        ack_pkt = RUDPPacket(
            pkt_type=PacketType.ACK,
            transfer_id=session.transfer_id,
            ack_num=ack_num,
            window_size=MAX_WINDOW_SIZE,
            flags=flags,
            timestamp_ms=echo_ts,
            payload=payload,
        )
        self._send_packet(ack_pkt, session.addr)
        session.packets_since_ack = 0
        session.last_ack_time = now

    def _flush_delayed_acks(self) -> None:
        now = time.monotonic()
        with self._lock:
            sessions = list(self._sessions_by_id.values())
        for session in sessions:
            if (
                session.finalized_result is None
                and session.packets_since_ack > 0
                and (now - session.last_ack_time) >= 0.005
            ):
                self._send_ack_for_session(session, monotonic_ms(), now)

    def _handle_fin(self, pkt: RUDPPacket, addr: tuple[str, int]) -> None:
        with self._lock:
            session = self._sessions_by_id.get(pkt.transfer_id)
        if session is None:
            return

        if session.finalized_result is None:
            ok, actual_sha = session.buffer.finalize(session.output_path)
            session.finalized_result = {
                "status": "OK" if ok else "HASH_MISMATCH",
                "sha256_actual": actual_sha,
                "packets_out_of_order": session.buffer.out_of_order_count,
                "packets_corrupted": session.packets_corrupted + self.global_packets_corrupted,
            }
            if self.on_file_received is not None:
                self.on_file_received(
                    session.transfer_uid, session.output_path, ok, actual_sha
                )

        fin_ack = RUDPPacket(
            pkt_type=PacketType.FIN_ACK,
            transfer_id=session.transfer_id,
            ack_num=session.buffer.total_chunks,
            timestamp_ms=pkt.timestamp_ms,
            payload=json.dumps(session.finalized_result, separators=(",", ":")).encode("utf-8"),
        )
        self._send_packet(fin_ack, addr)


@dataclass
class _SenderTransfer:
    transfer_uid: str
    transfer_id: int
    file_path: Path
    file_size: int
    chunk_size: int
    total_chunks: int
    sha256_expected: str
    priority: Priority
    encrypted: bool
    window: SelectiveRepeatWindow
    rtt: RTTEstimator
    is_resumed: bool
    metrics: TransferMetrics
    done_event: threading.Event
    compress: bool = False
    subdir: str = ""
    is_dispatch_file: bool = False
    next_seq_cursor: int = 0
    resume_queue: deque[int] = field(default_factory=deque)
    queued_in_scheduler: int = 0
    on_progress: Optional[ProgressCallback] = None
    stop_after_chunks: Optional[int] = None
    cancel_event: Optional[threading.Event] = None
    started_at: float = 0.0
    last_progress_at: float = 0.0
    stall_timeout_sec: float = float(settings.transfer_stall_timeout_sec)
    chunks_sent_this_session: int = 0
    fin_sent_at: float = 0.0
    fin_retries: int = 0
    last_nack_retx: dict[int, float] = field(default_factory=dict)
    file_handle: Any = None

    def __post_init__(self) -> None:
        self.file_handle = open(self.file_path, "rb")
        if self.last_progress_at == 0.0:
            self.last_progress_at = self.started_at or time.monotonic()

    def has_remaining_chunks(self) -> bool:
        if self.is_resumed:
            return bool(self.resume_queue)
        return self.next_seq_cursor < self.total_chunks

    def pop_next_chunk(self) -> Optional[int]:
        if self.is_resumed:
            return self.resume_queue.popleft() if self.resume_queue else None
        if self.next_seq_cursor < self.total_chunks:
            seq = self.next_seq_cursor
            self.next_seq_cursor += 1
            return seq
        return None

    def close(self) -> None:
        if self.file_handle is not None and not self.file_handle.closed:
            self.file_handle.close()
            self.file_handle = None


class RUDPSender:
    """Priority-aware Pure UDP RUDP Sender supporting concurrent transfers & Auto-Resume."""

    def __init__(
        self,
        remote_host: str,
        remote_port: int,
        *,
        aes_key: Optional[bytes] = None,
        socket_factory: Optional[SocketFactory] = None,
    ) -> None:
        self.remote_addr = (remote_host, remote_port)
        self.aes_key = aes_key
        self._socket_factory = socket_factory or create_udp_socket

        self._sock: Optional[Any] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.Lock()
        self._submit_lock = threading.Lock()
        self._scheduler = PriorityScheduler()
        self._transfers_by_id: dict[int, _SenderTransfer] = {}
        self._transfers_by_uid: dict[str, _SenderTransfer] = {}

    def start(self) -> None:
        """Open UDP socket and start the sender coordination thread."""
        if self._running:
            return
        self._sock = self._socket_factory()
        self._sock.settimeout(0.005)
        self._running = True
        self._thread = threading.Thread(
            target=self._sender_loop, name="RUDPSenderThread", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop the sender loop, close all open file handles and UDP socket (< 1s)."""
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=0.8)
            self._thread = None

        with self._lock:
            for tr in self._transfers_by_id.values():
                tr.close()
            self._transfers_by_id.clear()
            self._transfers_by_uid.clear()

        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def __enter__(self) -> "RUDPSender":
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop()

    def submit_transfer(self, file_path: Path, **kwargs: Any) -> str:
        with self._submit_lock:
            return self._submit_transfer(file_path, **kwargs)

    def _submit_transfer(
        self,
        file_path: Path,
        *,
        priority: Priority = Priority.NORMAL,
        encrypted: bool = False,
        compress: bool = False,
        subdir: str = "",
        is_dispatch_file: bool = False,
        transfer_uid: Optional[str] = None,
        on_progress: Optional[ProgressCallback] = None,
        stop_after_chunks: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> str:
        """Handshake and enqueue a file transfer into the PriorityScheduler."""
        if not self._running:
            self.start()
        if encrypted and self.aes_key is None:
            raise ValueError("encrypted=True requires aes_key to be provided to RUDPSender.")

        fpath = Path(file_path)
        file_size = fpath.stat().st_size
        chunk_size = ENCRYPTED_CHUNK_SIZE if encrypted else MAX_PAYLOAD_SIZE
        total_chunks = (file_size + chunk_size - 1) // chunk_size if file_size > 0 else 0
        sha256_expected = sha256_file(fpath)
        uid = transfer_uid or str(uuid.uuid4())

        self._init_handshake_state()
        with self._lock:
            old = self._transfers_by_uid.get(uid)
            if old is not None and not old.done_event.is_set():
                raise RuntimeError(f"Transfer {uid} is already active")
            if old is not None:
                self._scheduler.remove_transfer(old.transfer_id)
                self._transfers_by_id.pop(old.transfer_id, None)
                old.close()

        # Temporarily pause background recv during synchronous handshake if no active transfers,
        # or better: let handshake run under a handshake lock? Even cleaner: if background loop
        # is running, route SYN_ACK/RESUME_RES or pause recv?
        # Wait: if another transfer IS running (Priority Preemption!), _sender_loop is reading
        # from self._sock! If submit_transfer also calls self._sock.recvfrom(), they would race!
        # Solution: Route SYN_ACK and RESUME_RES through _sender_loop via a pending-handshake map!
        with self._handshake_lock:
            syn_info = self._perform_handshake_via_loop(
                transfer_uid=uid,
                filename=fpath.name,
                file_size=file_size,
                chunk_size=chunk_size,
                total_chunks=total_chunks,
                sha256_expected=sha256_expected,
                priority=priority,
                encrypted=encrypted,
                subdir=subdir,
                is_dispatch_file=is_dispatch_file,
            )

        tid = int(syn_info["transfer_id"])
        resumed = bool(syn_info.get("resumed", False))
        resumed_chunks = int(syn_info.get("received_chunks", 0)) if resumed else 0

        if resumed and resumed_chunks < total_chunks:
            missing_list = self._perform_resume_query_via_loop(tid, total_chunks)
        else:
            missing_list = []

        win = SelectiveRepeatWindow()
        if resumed:
            win.send_base = int(syn_info.get("expected_seq", 0))

        metrics = TransferMetrics(
            transfer_uid=uid,
            file_path=str(fpath),
            output_path="",
            file_size=file_size,
            priority=int(priority),
            sha256_expected=sha256_expected,
            resumed_chunks=resumed_chunks,
        )

        now_start = time.monotonic()
        tr = _SenderTransfer(
            transfer_uid=uid,
            transfer_id=tid,
            file_path=fpath,
            file_size=file_size,
            chunk_size=chunk_size,
            total_chunks=total_chunks,
            sha256_expected=sha256_expected,
            priority=priority,
            encrypted=encrypted,
            window=win,
            rtt=RTTEstimator(),
            is_resumed=resumed,
            resume_queue=deque(missing_list) if resumed else deque(),
            metrics=metrics,
            done_event=threading.Event(),
            compress=compress,
            subdir=subdir,
            is_dispatch_file=is_dispatch_file,
            on_progress=on_progress,
            stop_after_chunks=stop_after_chunks,
            cancel_event=cancel_event,
            started_at=now_start,
            last_progress_at=now_start,
        )

        with self._lock:
            self._transfers_by_id[tid] = tr
            self._transfers_by_uid[uid] = tr
            self._feed_scheduler_for_transfer_locked(tr)

        return uid

    def _feed_scheduler_for_transfer_locked(self, tr: _SenderTransfer) -> None:
        """Lazily feed at most max(256, min(MAX_WINDOW_SIZE * 2, cwnd * 2)) chunks."""
        watermark = max(256, min(MAX_WINDOW_SIZE * 2, tr.window.effective_window * 2))
        while tr.queued_in_scheduler < watermark and tr.has_remaining_chunks():
            seq = tr.pop_next_chunk()
            if seq is None:
                break
            self._scheduler.enqueue(tr.transfer_id, tr.priority, seq)
            tr.queued_in_scheduler += 1

    def _init_handshake_state(self) -> None:
        if not hasattr(self, "_handshake_lock"):
            self._handshake_lock = threading.Lock()
            self._syn_event = threading.Event()
            self._syn_result: Optional[dict[str, Any]] = None
            self._resume_event = threading.Event()
            self._resume_result: Optional[tuple[int, int, list[int]]] = None

    def _perform_handshake_via_loop(
        self,
        *,
        transfer_uid: str,
        filename: str,
        file_size: int,
        chunk_size: int,
        total_chunks: int,
        sha256_expected: str,
        priority: Priority,
        encrypted: bool,
        subdir: str = "",
        is_dispatch_file: bool = False,
    ) -> dict[str, Any]:
        self._init_handshake_state()
        assert self._sock is not None
        syn_payload = json.dumps(
            {
                "transfer_uid": transfer_uid,
                "filename": sanitize_filename(filename),
                "subdir": subdir,
                "file_size": file_size,
                "chunk_size": chunk_size,
                "total_chunks": total_chunks,
                "sha256_expected": sha256_expected,
                "priority": int(priority),
                "encrypted": encrypted,
                "is_dispatch_file": is_dispatch_file,
            },
            separators=(",", ":"),
        ).encode("utf-8")
        raw_syn = RUDPPacket(
            pkt_type=PacketType.SYN,
            priority=priority,
            timestamp_ms=monotonic_ms(),
            payload=syn_payload,
        ).pack()

        for _ in range(30):
            self._syn_result = None
            self._syn_event.clear()
            self._sock.sendto(raw_syn, self.remote_addr)
            if self._syn_event.wait(timeout=0.2) and self._syn_result is not None:
                return self._syn_result
        raise TimeoutError(f"SYN handshake timed out for {transfer_uid}")

    def _perform_resume_query_via_loop(self, transfer_id: int, total_chunks: int) -> list[int]:
        self._init_handshake_state()
        assert self._sock is not None
        missing: list[int] = []
        offset = 0
        while offset < total_chunks:
            raw_req = RUDPPacket(
                pkt_type=PacketType.RESUME_REQ,
                transfer_id=transfer_id,
                seq_num=offset,
                timestamp_ms=monotonic_ms(),
            ).pack()
            got_page = False
            for _ in range(30):
                self._resume_result = None
                self._resume_event.clear()
                self._sock.sendto(raw_req, self.remote_addr)
                if self._resume_event.wait(timeout=0.2) and self._resume_result is not None:
                    res_offset, has_more, seqs = self._resume_result
                    if res_offset == offset:
                        missing.extend(seqs)
                        got_page = True
                        if not has_more or not seqs:
                            return missing
                        offset = seqs[-1] + 1
                        break
                if got_page:
                    break
            if not got_page:
                raise TimeoutError(f"RESUME_REQ timed out at offset {offset}")
        return missing

    def transfer_result(self, transfer_uid: str) -> Optional[TransferMetrics]:
        """Return a terminal result without blocking other files' completion."""
        with self._lock:
            tr = self._transfers_by_uid.get(transfer_uid)
            return tr.metrics if tr is not None and tr.done_event.is_set() else None

    def wait_for_transfer(
        self, transfer_uid: str, timeout: float = float(settings.transfer_timeout_sec)
    ) -> TransferMetrics:
        """Block until the specified transfer completes, pauses, or fails."""
        with self._lock:
            tr = self._transfers_by_uid.get(transfer_uid)
        if tr is None:
            raise KeyError(f"Unknown transfer_uid: {transfer_uid}")
        if not tr.done_event.wait(timeout=timeout):
            raise TimeoutError(f"Transfer {transfer_uid} timed out after {timeout}s")
        return tr.metrics

    def send_file(
        self,
        file_path: Path,
        *,
        priority: Priority = Priority.NORMAL,
        encrypted: bool = False,
        compress: bool = False,
        subdir: str = "",
        is_dispatch_file: bool = False,
        transfer_uid: Optional[str] = None,
        on_progress: Optional[ProgressCallback] = None,
        stop_after_chunks: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
        timeout: float = float(settings.transfer_timeout_sec),
    ) -> TransferMetrics:
        """Convenience synchronous API to send a single file and return TransferMetrics."""
        self._init_handshake_state()
        uid = self.submit_transfer(
            file_path,
            priority=priority,
            encrypted=encrypted,
            compress=compress,
            subdir=subdir,
            is_dispatch_file=is_dispatch_file,
            transfer_uid=transfer_uid,
            on_progress=on_progress,
            stop_after_chunks=stop_after_chunks,
            cancel_event=cancel_event,
        )
        return self.wait_for_transfer(uid, timeout=timeout)

    def _sender_loop(self) -> None:
        self._init_handshake_state()
        assert self._sock is not None
        self._sock.settimeout(0.0)
        while self._running:
            drained = self._drain_incoming()
            now = time.monotonic()
            with self._lock:
                for tr in self._transfers_by_id.values():
                    if not tr.done_event.is_set():
                        self._feed_scheduler_for_transfer_locked(tr)
            self._process_timeouts_and_fins(now)
            sent = self._dispatch_scheduled_chunks(now)
            if sent > 0 or drained > 0:
                time.sleep(0.0005)
            else:
                time.sleep(0.005)

    def _drain_incoming(self) -> int:
        assert self._sock is not None
        count = 0
        for _ in range(512):
            try:
                raw, _ = self._sock.recvfrom(4096)
            except (socket.timeout, BlockingIOError, TimeoutError):
                break
            except OSError:
                return count
            count += 1

            try:
                pkt = RUDPPacket.unpack(raw)
            except PacketError:
                continue

            if pkt.pkt_type == PacketType.SYN_ACK:
                try:
                    self._syn_result = json.loads(pkt.payload.decode("utf-8"))
                    self._syn_event.set()
                except (UnicodeDecodeError, json.JSONDecodeError):
                    pass
                continue

            if pkt.pkt_type == PacketType.RESUME_RES:
                if len(pkt.payload) >= 4:
                    has_more, count = struct.unpack("!HH", pkt.payload[:4])
                    seqs = list(struct.unpack(f"!{count}I", pkt.payload[4 : 4 + count * 4]))
                    self._resume_result = (pkt.seq_num, has_more, seqs)
                    self._resume_event.set()
                continue

            with self._lock:
                tr = self._transfers_by_id.get(pkt.transfer_id)
            if tr is None or tr.done_event.is_set():
                continue

            if pkt.pkt_type == PacketType.ACK:
                self._handle_ack(tr, pkt)
            elif pkt.pkt_type == PacketType.NACK:
                self._handle_nack(tr, pkt)
            elif pkt.pkt_type == PacketType.FIN_ACK:
                self._handle_fin_ack(tr, pkt)
        return count

    def _handle_ack(self, tr: _SenderTransfer, pkt: RUDPPacket) -> None:
        tr.window.peer_window = max(4, pkt.window_size)
        sacks = (
            unpack_sack_payload(pkt.ack_num, pkt.payload)
            if (pkt.flags & PacketFlags.HAS_SACK)
            else ()
        )
        newly_acked = tr.window.on_cumulative_ack(pkt.ack_num, sacks)
        if newly_acked:
            now_mono = time.monotonic()
            tr.last_progress_at = now_mono
            now_ms = monotonic_ms()
            rtt_ms = float((now_ms - pkt.timestamp_ms) & 0xFFFFFFFF)
            for in_flight in newly_acked:
                if in_flight.retransmit_count == 0 and rtt_ms < 60000.0:
                    tr.rtt.on_rtt_sample(rtt_ms, is_retransmit=False)
            tr.window.on_clean_rtt(acked_count=len(newly_acked))
            if tr.on_progress is not None:
                elapsed = max(0.001, now_mono - tr.started_at)
                speed_kbps = (
                    (tr.window.send_base * tr.chunk_size) / 1024.0
                ) / elapsed
                tr.on_progress(
                    tr.transfer_uid,
                    min(tr.total_chunks, tr.window.send_base),
                    tr.total_chunks,
                    speed_kbps,
                )

    def _handle_nack(self, tr: _SenderTransfer, pkt: RUDPPacket) -> None:
        assert self._sock is not None
        missing = unpack_nack_payload(pkt.payload)
        retx_pkts = tr.window.get_nack_packets(missing)
        now = time.monotonic()
        did_retx = False
        for in_flight in retx_pkts:
            last_t = tr.last_nack_retx.get(in_flight.seq_num, 0.0)
            if (now - last_t) < 0.02:
                continue
            raw_retx = self._set_retransmit_flag(in_flight.raw_bytes)
            try:
                self._sock.sendto(raw_retx, self.remote_addr)
            except OSError:
                return
            tr.window.mark_retransmitted(in_flight.seq_num, now)
            tr.last_nack_retx[in_flight.seq_num] = now
            tr.metrics.packets_sent += 1
            tr.metrics.packets_retransmitted += 1
            tr.metrics.packets_lost += 1
            did_retx = True
        if did_retx:
            tr.window.on_loss_event()

    def _handle_fin_ack(self, tr: _SenderTransfer, pkt: RUDPPacket) -> None:
        try:
            info = json.loads(pkt.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return

        now = time.monotonic()
        elapsed = max(0.001, now - tr.started_at)
        status = info.get("status", "HASH_MISMATCH")
        verified = status == "OK" and info.get("sha256_actual", "") == tr.sha256_expected

        tr.metrics.sha256_actual = str(info.get("sha256_actual", ""))
        tr.metrics.verified = verified
        tr.metrics.packets_out_of_order = int(info.get("packets_out_of_order", 0))
        tr.metrics.packets_corrupted = int(info.get("packets_corrupted", 0))
        tr.metrics.avg_rtt_ms = round(tr.rtt.avg_rtt_ms, 2)
        tr.metrics.elapsed_sec = round(elapsed, 4)
        tr.metrics.avg_speed_kbps = round((tr.file_size / 1024.0) / elapsed, 2)
        tr.metrics.result = "COMPLETED" if verified else "HASH_MISMATCH"
        tr.metrics.completed_at_monotonic = now
        tr.close()
        tr.done_event.set()

    @staticmethod
    def _set_retransmit_flag(raw_bytes: bytes) -> bytes:
        pkt = RUDPPacket.unpack(raw_bytes)
        pkt.flags |= PacketFlags.RETRANSMIT
        pkt.timestamp_ms = monotonic_ms()
        return pkt.pack()

    def _process_timeouts_and_fins(self, now: float) -> None:
        assert self._sock is not None
        with self._lock:
            transfers = list(self._transfers_by_id.values())

        for tr in transfers:
            if tr.done_event.is_set():
                continue

            # Check manual stop_after_chunks / cancel_event (for Auto-Resume testing)
            if (
                tr.stop_after_chunks is not None
                and tr.chunks_sent_this_session >= tr.stop_after_chunks
            ) or (tr.cancel_event is not None and tr.cancel_event.is_set()):
                tr.metrics.result = "PAUSED"
                tr.metrics.elapsed_sec = round(max(0.001, now - tr.started_at), 4)
                tr.metrics.avg_rtt_ms = round(tr.rtt.avg_rtt_ms, 2)
                tr.metrics.completed_at_monotonic = now
                tr.close()
                tr.done_event.set()
                continue

            # Retransmit timed-out packets
            timed_out = tr.window.get_timed_out_packets(now, tr.rtt.rto_seconds)
            if timed_out:
                tr.rtt.on_timeout()
                tr.window.on_loss_event()
                for in_flight in timed_out:
                    raw_retx = self._set_retransmit_flag(in_flight.raw_bytes)
                    try:
                        self._sock.sendto(raw_retx, self.remote_addr)
                    except OSError:
                        return
                    tr.window.mark_retransmitted(in_flight.seq_num, now)
                    tr.metrics.packets_sent += 1
                    tr.metrics.packets_retransmitted += 1
                    tr.metrics.packets_lost += 1

            # Check stall timeout (no ACK progress for stall_timeout_sec)
            if tr.stall_timeout_sec > 0 and (now - tr.last_progress_at) >= tr.stall_timeout_sec:
                tr.metrics.result = "FAILED"
                tr.metrics.elapsed_sec = round(max(0.001, now - tr.started_at), 4)
                tr.metrics.completed_at_monotonic = now
                tr.close()
                tr.done_event.set()
                continue

            # If all chunks sent & ACKed, send FIN
            if not tr.has_remaining_chunks() and tr.queued_in_scheduler == 0 and not tr.window.in_flight:
                if (now - tr.fin_sent_at) >= tr.rtt.rto_seconds:
                    if tr.fin_retries >= 30:
                        tr.metrics.result = "FAILED"
                        tr.metrics.elapsed_sec = round(max(0.001, now - tr.started_at), 4)
                        tr.metrics.completed_at_monotonic = now
                        tr.close()
                        tr.done_event.set()
                        continue
                    fin_pkt = RUDPPacket(
                        pkt_type=PacketType.FIN,
                        transfer_id=tr.transfer_id,
                        seq_num=tr.total_chunks,
                        priority=tr.priority,
                        timestamp_ms=monotonic_ms(),
                    ).pack()
                    try:
                        self._sock.sendto(fin_pkt, self.remote_addr)
                    except OSError:
                        return
                    tr.fin_sent_at = now
                    tr.fin_retries += 1

    def _dispatch_scheduled_chunks(self, now: float) -> int:
        assert self._sock is not None
        deferred: list[tuple[int, Priority, int]] = []
        sent_this_tick = 0
        max_per_tick = 256

        while sent_this_tick < max_per_tick:
            with self._lock:
                sched_item = self._scheduler.dequeue()
            if sched_item is None:
                break

            tid = sched_item.transfer_id
            seq_num = int(sched_item.item)
            with self._lock:
                tr = self._transfers_by_id.get(tid)
                if tr is not None:
                    tr.queued_in_scheduler = max(0, tr.queued_in_scheduler - 1)

            if tr is None or tr.done_event.is_set():
                continue

            if (
                tr.stop_after_chunks is not None
                and tr.chunks_sent_this_session >= tr.stop_after_chunks
            ):
                continue

            if not tr.window.can_send():
                deferred.append((tid, sched_item.priority, seq_num))
                if len(deferred) >= 16:
                    break
                continue

            tr.file_handle.seek(seq_num * tr.chunk_size)
            chunk_data = tr.file_handle.read(tr.chunk_size)
            flags = PacketFlags.NONE
            if tr.compress and len(chunk_data) > 0:
                compressed = zlib.compress(chunk_data, level=6)
                if len(compressed) < len(chunk_data):
                    chunk_data = compressed
                    flags |= PacketFlags.COMPRESSED
            if tr.encrypted:
                assert self.aes_key is not None
                chunk_data = encrypt_aes_gcm(
                    self.aes_key,
                    chunk_data,
                    aad=_build_chunk_aad(tr.transfer_id, seq_num),
                )
                flags |= PacketFlags.ENCRYPTED
            if tr.is_dispatch_file:
                flags |= PacketFlags.DISPATCH_FILE

            pkt = RUDPPacket(
                pkt_type=PacketType.DATA,
                transfer_id=tr.transfer_id,
                seq_num=seq_num,
                priority=tr.priority,
                flags=flags,
                timestamp_ms=monotonic_ms(),
                payload=chunk_data,
            )
            raw_pkt = pkt.pack()
            try:
                self._sock.sendto(raw_pkt, self.remote_addr)
            except OSError:
                return sent_this_tick

            tr.window.register_sent(seq_num, raw_pkt, now)
            tr.metrics.packets_sent += 1
            tr.metrics.payload_bytes_sent += len(chunk_data)
            tr.chunks_sent_this_session += 1
            sent_this_tick += 1

        if deferred:
            with self._lock:
                for tid, prio, seq_num in reversed(deferred):
                    self._scheduler.requeue_front(tid, prio, seq_num)
                    tr = self._transfers_by_id.get(tid)
                    if tr is not None:
                        tr.queued_in_scheduler += 1
        return sent_this_tick
