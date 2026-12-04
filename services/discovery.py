"""Pure UDP Broadcast LAN Discovery Responder (Server) & Scanner (Client)."""

from __future__ import annotations

import json
import platform
import socket
import threading
import time
from dataclasses import dataclass
from typing import Iterable, Optional

from core.rudp.constants import PacketType
from core.rudp.packet import PacketError, RUDPPacket, monotonic_ms


@dataclass(frozen=True)
class DiscoveredServer:
    """Metadata of a Command Center Server discovered over LAN UDP Broadcast."""

    server_name: str
    host: str
    rudp_port: int
    control_port: int
    version: str
    os_platform: str


class DiscoveryResponder:
    """Listens for UDP DISCOVERY_REQ packets and replies with server endpoints."""

    def __init__(
        self,
        *,
        host: str = "0.0.0.0",
        discovery_port: int = 9901,
        server_name: str = "FieldRelay Command Center",
        rudp_port: int = 9900,
        control_port: int = 9902,
        version: str = "1.0",
    ) -> None:
        self.host = host
        self._requested_port = discovery_port
        self.server_name = server_name
        self.rudp_port = rudp_port
        self.control_port = control_port
        self.version = version
        self.os_platform = f"{platform.system()} {platform.release()}"

        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False

    @property
    def port(self) -> int:
        if self._sock is not None:
            return int(self._sock.getsockname()[1])
        return self._requested_port

    def start(self) -> None:
        if self._running:
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        sock.bind((self.host, self._requested_port))
        sock.settimeout(0.1)
        self._sock = sock
        self._running = True
        self._thread = threading.Thread(
            target=self._serve_loop, name="DiscoveryResponderThread", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=0.8)
            self._thread = None
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def __enter__(self) -> "DiscoveryResponder":
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop()

    def _serve_loop(self) -> None:
        assert self._sock is not None
        while self._running:
            try:
                raw, addr = self._sock.recvfrom(2048)
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                break

            try:
                pkt = RUDPPacket.unpack(raw)
            except PacketError:
                continue

            if pkt.pkt_type != PacketType.DISCOVERY_REQ:
                continue

            payload = json.dumps(
                {
                    "server_name": self.server_name,
                    "rudp_port": self.rudp_port,
                    "control_port": self.control_port,
                    "version": self.version,
                    "os_platform": self.os_platform,
                },
                separators=(",", ":"),
            ).encode("utf-8")
            res = RUDPPacket(
                pkt_type=PacketType.DISCOVERY_RES,
                timestamp_ms=pkt.timestamp_ms,
                payload=payload,
            ).pack()
            try:
                self._sock.sendto(res, addr)
            except OSError:
                pass


def discover_servers(
    discovery_port: int = 9901,
    timeout: float = 1.5,
    broadcast_addrs: Iterable[str] = ("255.255.255.255", "127.0.0.1"),
) -> list[DiscoveredServer]:
    """Broadcast DISCOVERY_REQ over UDP and return discovered Command Center servers."""
    req = RUDPPacket(
        pkt_type=PacketType.DISCOVERY_REQ,
        timestamp_ms=monotonic_ms(),
        payload=b"FIELDRELAY_DISCOVER",
    ).pack()

    found: dict[tuple[str, int, int], DiscoveredServer] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.1)

        for addr in broadcast_addrs:
            try:
                sock.sendto(req, (addr, discovery_port))
            except OSError:
                continue

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                raw, (src_ip, _) = sock.recvfrom(2048)
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                break

            try:
                pkt = RUDPPacket.unpack(raw)
            except PacketError:
                continue

            if pkt.pkt_type != PacketType.DISCOVERY_RES:
                continue

            try:
                info = json.loads(pkt.payload.decode("utf-8"))
                srv = DiscoveredServer(
                    server_name=str(info["server_name"]),
                    host=src_ip,
                    rudp_port=int(info["rudp_port"]),
                    control_port=int(info["control_port"]),
                    version=str(info.get("version", "1.0")),
                    os_platform=str(info.get("os_platform", "Unknown")),
                )
                key = (srv.host, srv.rudp_port, srv.control_port)
                found[key] = srv
            except (UnicodeDecodeError, json.JSONDecodeError, KeyError, ValueError):
                continue
    finally:
        sock.close()

    return list(found.values())
