"""Network Chaos Simulator (Pure Python, non-blocking, no Admin/Root required)."""

from __future__ import annotations

import heapq
import random
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from core.rudp.transport import create_udp_socket


def _clamp(val: float, low: float, high: float) -> float:
    return max(low, min(high, float(val)))


@dataclass(frozen=True)
class ChaosConfigSnapshot:
    """Immutable snapshot of ChaosConfig for lock-free per-packet evaluation."""

    enabled: bool
    loss_pct: float
    reorder_pct: float
    latency_ms: float
    jitter_ms: float
    corrupt_pct: float


@dataclass
class ChaosConfig:
    """Thread-safe realtime network chaos configuration."""

    enabled: bool = False
    loss_pct: float = 0.0
    reorder_pct: float = 0.0
    latency_ms: float = 0.0
    jitter_ms: float = 0.0
    corrupt_pct: float = 0.0
    seed: Optional[int] = None
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        self.loss_pct = _clamp(self.loss_pct, 0.0, 50.0)
        self.reorder_pct = _clamp(self.reorder_pct, 0.0, 50.0)
        self.latency_ms = _clamp(self.latency_ms, 0.0, 500.0)
        self.jitter_ms = _clamp(self.jitter_ms, 0.0, 500.0)
        self.corrupt_pct = _clamp(self.corrupt_pct, 0.0, 20.0)

    def update(
        self,
        *,
        enabled: Optional[bool] = None,
        loss_pct: Optional[float] = None,
        reorder_pct: Optional[float] = None,
        latency_ms: Optional[float] = None,
        jitter_ms: Optional[float] = None,
        corrupt_pct: Optional[float] = None,
    ) -> None:
        """Update one or more chaos parameters atomically at runtime."""
        with self._lock:
            if enabled is not None:
                self.enabled = bool(enabled)
            if loss_pct is not None:
                self.loss_pct = _clamp(loss_pct, 0.0, 50.0)
            if reorder_pct is not None:
                self.reorder_pct = _clamp(reorder_pct, 0.0, 50.0)
            if latency_ms is not None:
                self.latency_ms = _clamp(latency_ms, 0.0, 500.0)
            if jitter_ms is not None:
                self.jitter_ms = _clamp(jitter_ms, 0.0, 500.0)
            if corrupt_pct is not None:
                self.corrupt_pct = _clamp(corrupt_pct, 0.0, 20.0)

    def snapshot(self) -> ChaosConfigSnapshot:
        """Return an immutable snapshot of current chaos settings."""
        with self._lock:
            return ChaosConfigSnapshot(
                enabled=self.enabled,
                loss_pct=self.loss_pct,
                reorder_pct=self.reorder_pct,
                latency_ms=self.latency_ms,
                jitter_ms=self.jitter_ms,
                corrupt_pct=self.corrupt_pct,
            )


@dataclass
class ChaosStats:
    """Thread-safe packet counters recorded by ChaosSocket."""

    total_packets: int = 0
    dropped_packets: int = 0
    reordered_packets: int = 0
    corrupted_packets: int = 0
    delayed_packets: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def record(
        self,
        *,
        total: int = 0,
        dropped: int = 0,
        reordered: int = 0,
        corrupted: int = 0,
        delayed: int = 0,
    ) -> None:
        with self._lock:
            self.total_packets += total
            self.dropped_packets += dropped
            self.reordered_packets += reordered
            self.corrupted_packets += corrupted
            self.delayed_packets += delayed

    def reset(self) -> None:
        with self._lock:
            self.total_packets = 0
            self.dropped_packets = 0
            self.reordered_packets = 0
            self.corrupted_packets = 0
            self.delayed_packets = 0

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "total_packets": self.total_packets,
                "dropped_packets": self.dropped_packets,
                "reordered_packets": self.reordered_packets,
                "corrupted_packets": self.corrupted_packets,
                "delayed_packets": self.delayed_packets,
            }


class ChaosSocket:
    """Non-blocking UDP socket wrapper injecting Loss, Reorder, Jitter, and Bit Corruption."""

    def __init__(
        self,
        sock: Optional[socket.socket] = None,
        *,
        config: Optional[ChaosConfig] = None,
        stats: Optional[ChaosStats] = None,
    ) -> None:
        self._sock = sock if sock is not None else create_udp_socket()
        self.config = config if config is not None else ChaosConfig()
        self.stats = stats if stats is not None else ChaosStats()
        self._rng = random.Random(self.config.seed)
        self._rng_lock = threading.Lock()

        self._cond = threading.Condition()
        self._heap: list[tuple[float, int, bytes, Any]] = []
        self._seq_counter = 0
        self._running = True
        self._delivery_thread = threading.Thread(
            target=self._delivery_loop,
            name="ChaosSocketDeliveryThread",
            daemon=True,
        )
        self._delivery_thread.start()

    def _next_rand(self) -> float:
        with self._rng_lock:
            return self._rng.random()

    def _rand_uniform(self, low: float, high: float) -> float:
        with self._rng_lock:
            return self._rng.uniform(low, high)

    def _rand_randint(self, low: int, high: int) -> int:
        with self._rng_lock:
            return self._rng.randint(low, high)

    def sendto(self, data: bytes, addr: Any) -> int:
        """Apply chaos rules to outgoing datagram without blocking caller."""
        cfg = self.config.snapshot()
        if not cfg.enabled:
            return self._sock.sendto(data, addr)

        # 1. Drop check
        if cfg.loss_pct > 0.0 and (self._next_rand() * 100.0) < cfg.loss_pct:
            self.stats.record(total=1, dropped=1)
            return len(data)

        # 2. Bit corruption check
        out_bytes = data
        corrupted = 0
        if cfg.corrupt_pct > 0.0 and len(data) > 0 and (self._next_rand() * 100.0) < cfg.corrupt_pct:
            buf = bytearray(data)
            byte_idx = self._rand_randint(0, len(buf) - 1)
            bit_idx = self._rand_randint(0, 7)
            buf[byte_idx] ^= 1 << bit_idx
            out_bytes = bytes(buf)
            corrupted = 1

        # 3. Latency / Jitter / Reorder check
        delay_ms = cfg.latency_ms
        if cfg.jitter_ms > 0.0:
            delay_ms += self._rand_uniform(0.0, cfg.jitter_ms)

        reordered = 0
        if cfg.reorder_pct > 0.0 and (self._next_rand() * 100.0) < cfg.reorder_pct:
            delay_ms += self._rand_uniform(15.0, 60.0)
            reordered = 1

        if delay_ms > 0.0:
            self.stats.record(
                total=1,
                corrupted=corrupted,
                reordered=reordered,
                delayed=1,
            )
            deliver_at = time.monotonic() + (delay_ms / 1000.0)
            with self._cond:
                if self._running:
                    self._seq_counter += 1
                    heapq.heappush(
                        self._heap, (deliver_at, self._seq_counter, out_bytes, addr)
                    )
                    self._cond.notify()
            return len(data)

        self.stats.record(total=1, corrupted=corrupted)
        return self._sock.sendto(out_bytes, addr)

    def _delivery_loop(self) -> None:
        while self._running:
            item: Optional[tuple[float, int, bytes, Any]] = None
            with self._cond:
                while self._running and not self._heap:
                    self._cond.wait(timeout=0.05)
                if not self._running:
                    break
                now = time.monotonic()
                deliver_at = self._heap[0][0]
                if deliver_at > now:
                    self._cond.wait(timeout=deliver_at - now)
                    continue
                item = heapq.heappop(self._heap)

            if item is not None:
                _, _, payload, addr = item
                try:
                    self._sock.sendto(payload, addr)
                except OSError:
                    pass

    def recvfrom(self, bufsize: int) -> tuple[bytes, Any]:
        return self._sock.recvfrom(bufsize)

    def bind(self, address: Any) -> None:
        self._sock.bind(address)

    def settimeout(self, value: Optional[float]) -> None:
        self._sock.settimeout(value)

    def gettimeout(self) -> Optional[float]:
        return self._sock.gettimeout()

    def getsockname(self) -> Any:
        return self._sock.getsockname()

    def setsockopt(self, level: int, optname: int, value: Any) -> None:
        self._sock.setsockopt(level, optname, value)

    def fileno(self) -> int:
        return self._sock.fileno()

    def close(self) -> None:
        """Stop background delivery thread cleanly (< 0.5s) and close UDP socket."""
        with self._cond:
            self._running = False
            self._heap.clear()
            self._cond.notify_all()
        if self._delivery_thread.is_alive():
            self._delivery_thread.join(timeout=0.4)
        try:
            self._sock.close()
        except OSError:
            pass
