"""Reliability Matrix stress tests on real UDP localhost + ChaosSocket."""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

from core.chaos.simulator import ChaosConfig, ChaosSocket, ChaosStats
from core.rudp.constants import Priority
from core.rudp.transport import RUDPReceiver, RUDPSender
from core.security.crypto import sha256_file


def test_chaos_socket_unit_config_stats_and_clean_close() -> None:
    """Verify ChaosConfig clamping, realtime toggle, stats recording, and fast close."""
    cfg = ChaosConfig(
        enabled=False,
        loss_pct=80.0,      # clamps to 50.0
        reorder_pct=-5.0,   # clamps to 0.0
        latency_ms=600.0,   # clamps to 500.0
        jitter_ms=100.0,
        corrupt_pct=30.0,   # clamps to 20.0
        seed=42,
    )
    snap = cfg.snapshot()
    assert snap.loss_pct == 50.0
    assert snap.reorder_pct == 0.0
    assert snap.latency_ms == 500.0
    assert snap.corrupt_pct == 20.0

    stats = ChaosStats()
    cs = ChaosSocket(config=cfg, stats=stats)
    try:
        # Realtime toggle to enabled with 100% effective chaos
        cfg.update(enabled=True, loss_pct=50.0, reorder_pct=50.0, corrupt_pct=20.0, latency_ms=5.0)
        cs.bind(("127.0.0.1", 0))
        dest = ("127.0.0.1", cs.getsockname()[1])
        for _ in range(100):
            cs.sendto(b"chaos-unit-test-packet", dest)
        s = stats.snapshot()
        assert s["total_packets"] == 100
        assert s["dropped_packets"] > 0
        assert s["reordered_packets"] > 0
        assert s["corrupted_packets"] > 0
    finally:
        t0 = time.monotonic()
        cs.close()
        assert (time.monotonic() - t0) < 0.5


def test_chaos_mild_weak_network(tmp_path: Path) -> None:
    """10% loss, 15% reorder, 30ms jitter on ~1.5MB file -> 100% SHA-256."""
    src_file = tmp_path / "src" / "mild_1_5mb.bin"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    src_file.write_bytes(os.urandom(1_500_000))
    expected_sha = sha256_file(src_file)

    sender_cfg = ChaosConfig(enabled=True, loss_pct=10.0, reorder_pct=15.0, jitter_ms=30.0, seed=101)
    sender_stats = ChaosStats()

    with RUDPReceiver(
        "127.0.0.1", 0, output_dir=tmp_path / "out", checkpoint_dir=tmp_path / "cp"
    ) as receiver:
        with RUDPSender(
            "127.0.0.1",
            receiver.port,
            socket_factory=lambda: ChaosSocket(config=sender_cfg, stats=sender_stats),
        ) as sender:
            metrics = sender.send_file(src_file, priority=Priority.NORMAL, timeout=90.0)

    s = sender_stats.snapshot()
    assert metrics.verified is True
    assert metrics.sha256_actual == expected_sha
    assert s["dropped_packets"] > 0
    assert s["reordered_packets"] > 0
    assert metrics.packets_retransmitted > 0
    assert metrics.packets_out_of_order > 0
    assert (tmp_path / "out" / "mild_1_5mb.bin").read_bytes() == src_file.read_bytes()


def test_chaos_extreme_network(tmp_path: Path) -> None:
    """25% loss, 30% reorder, 80ms jitter, 5% bit corrupt on ~1.2MB -> 100% SHA-256."""
    src_file = tmp_path / "src" / "extreme_1_2mb.bin"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    src_file.write_bytes(os.urandom(1_200_000))
    expected_sha = sha256_file(src_file)

    sender_cfg = ChaosConfig(
        enabled=True, loss_pct=25.0, reorder_pct=30.0, jitter_ms=80.0, corrupt_pct=5.0, seed=202
    )
    sender_stats = ChaosStats()

    with RUDPReceiver(
        "127.0.0.1", 0, output_dir=tmp_path / "out", checkpoint_dir=tmp_path / "cp"
    ) as receiver:
        with RUDPSender(
            "127.0.0.1",
            receiver.port,
            socket_factory=lambda: ChaosSocket(config=sender_cfg, stats=sender_stats),
        ) as sender:
            metrics = sender.send_file(src_file, priority=Priority.HIGH, timeout=180.0)

    s = sender_stats.snapshot()
    assert metrics.verified is True
    assert metrics.sha256_actual == expected_sha
    assert s["dropped_packets"] > 0
    assert s["reordered_packets"] > 0
    assert s["corrupted_packets"] > 0
    assert metrics.packets_corrupted > 0
    assert metrics.packets_retransmitted > 0
    assert metrics.packets_out_of_order > 0
    assert (tmp_path / "out" / "extreme_1_2mb.bin").read_bytes() == src_file.read_bytes()


def test_chaos_auto_resume_under_weak_network(tmp_path: Path) -> None:
    """Stop at ~45% under 10% loss/15% reorder/30ms jitter, resume with new sender."""
    src_file = tmp_path / "src" / "resume_chaos_1_5mb.bin"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    src_file.write_bytes(os.urandom(1_500_000))  # 1250 chunks
    expected_sha = sha256_file(src_file)
    uid = str(uuid.uuid4())

    cfg = ChaosConfig(enabled=True, loss_pct=10.0, reorder_pct=15.0, jitter_ms=30.0, seed=303)
    stats = ChaosStats()

    with RUDPReceiver(
        "127.0.0.1",
        0,
        output_dir=tmp_path / "out",
        checkpoint_dir=tmp_path / "cp",
        checkpoint_interval_chunks=64,
    ) as receiver:
        port = receiver.port
        with RUDPSender(
            "127.0.0.1",
            port,
            socket_factory=lambda: ChaosSocket(config=cfg, stats=stats),
        ) as sender1:
            m1 = sender1.send_file(src_file, transfer_uid=uid, stop_after_chunks=560)
            assert m1.result == "PAUSED"

    with RUDPReceiver(
        "127.0.0.1",
        port,
        output_dir=tmp_path / "out",
        checkpoint_dir=tmp_path / "cp",
        checkpoint_interval_chunks=64,
    ) as receiver2:
        with RUDPSender(
            "127.0.0.1",
            receiver2.port,
            socket_factory=lambda: ChaosSocket(config=cfg, stats=stats),
        ) as sender2:
            m2 = sender2.send_file(src_file, transfer_uid=uid, timeout=90.0)

    assert m2.verified is True
    assert m2.resumed_chunks > 0
    assert m2.sha256_actual == expected_sha
    assert (tmp_path / "out" / "resume_chaos_1_5mb.bin").read_bytes() == src_file.read_bytes()


def test_chaos_priority_preemption_under_weak_network(tmp_path: Path) -> None:
    """CRITICAL (P0, ~300KB) finishes before NORMAL (P2, ~2MB) under weak network."""
    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    normal_file = src_dir / "norm_2mb.bin"
    crit_file = src_dir / "crit_300kb.bin"
    normal_file.write_bytes(os.urandom(2_000_000))
    crit_file.write_bytes(os.urandom(300_000))

    cfg = ChaosConfig(enabled=True, loss_pct=10.0, reorder_pct=15.0, jitter_ms=30.0, seed=404)
    stats = ChaosStats()

    with RUDPReceiver(
        "127.0.0.1", 0, output_dir=tmp_path / "out", checkpoint_dir=tmp_path / "cp"
    ) as receiver:
        with RUDPSender(
            "127.0.0.1",
            receiver.port,
            socket_factory=lambda: ChaosSocket(config=cfg, stats=stats),
        ) as sender:
            uid_norm = sender.submit_transfer(normal_file, priority=Priority.NORMAL)
            time.sleep(0.05)
            uid_crit = sender.submit_transfer(crit_file, priority=Priority.CRITICAL)

            m_crit = sender.wait_for_transfer(uid_crit, timeout=90.0)
            m_norm = sender.wait_for_transfer(uid_norm, timeout=120.0)

    assert m_crit.verified is True
    assert m_norm.verified is True
    assert m_crit.completed_at_monotonic < m_norm.completed_at_monotonic
