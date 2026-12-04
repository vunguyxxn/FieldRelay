"""Real UDP (127.0.0.1) integration tests for RUDPReceiver and RUDPSender."""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

from core.rudp.constants import Priority
from core.rudp.transport import RUDPReceiver, RUDPSender
from core.security.crypto import generate_aes_key, sha256_file


def test_real_udp_binary_file_transfer(tmp_path: Path) -> None:
    """Transfer a ~2.5MB random binary file over real UDP localhost and verify SHA-256."""
    src_file = tmp_path / "src" / "payload_2_5mb.bin"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    src_file.write_bytes(os.urandom(2_500_000))
    expected_sha = sha256_file(src_file)

    out_dir = tmp_path / "server_out"
    cp_dir = tmp_path / "checkpoints"

    with RUDPReceiver("127.0.0.1", 0, output_dir=out_dir, checkpoint_dir=cp_dir) as receiver:
        with RUDPSender("127.0.0.1", receiver.port) as sender:
            metrics = sender.send_file(src_file, priority=Priority.NORMAL)

    assert metrics.verified is True
    assert metrics.result == "COMPLETED"
    assert metrics.sha256_expected == expected_sha
    assert metrics.sha256_actual == expected_sha
    assert metrics.packets_sent > 0
    assert (out_dir / "payload_2_5mb.bin").read_bytes() == src_file.read_bytes()


def test_real_udp_encrypted_aes_gcm_transfer(tmp_path: Path) -> None:
    """Transfer a ~2MB file with AES-256-GCM encryption enabled and verify SHA-256."""
    src_file = tmp_path / "src" / "secret_2mb.bin"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    src_file.write_bytes(os.urandom(2_000_000))
    expected_sha = sha256_file(src_file)

    aes_key = generate_aes_key()
    out_dir = tmp_path / "server_out"
    cp_dir = tmp_path / "checkpoints"

    with RUDPReceiver(
        "127.0.0.1", 0, output_dir=out_dir, checkpoint_dir=cp_dir, aes_key=aes_key
    ) as receiver:
        with RUDPSender("127.0.0.1", receiver.port, aes_key=aes_key) as sender:
            metrics = sender.send_file(src_file, priority=Priority.HIGH, encrypted=True)

    assert metrics.verified is True
    assert metrics.result == "COMPLETED"
    assert metrics.sha256_actual == expected_sha
    assert (out_dir / "secret_2mb.bin").read_bytes() == src_file.read_bytes()


def test_priority_preemption_p0_over_p2(tmp_path: Path) -> None:
    """CRITICAL (P0, ~512KB) injected during NORMAL (P2, ~4MB) must finish first."""
    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    normal_file = src_dir / "normal_4mb.bin"
    critical_file = src_dir / "critical_512kb.bin"
    normal_file.write_bytes(os.urandom(4_000_000))
    critical_file.write_bytes(os.urandom(512_000))

    out_dir = tmp_path / "server_out"
    cp_dir = tmp_path / "checkpoints"

    with RUDPReceiver("127.0.0.1", 0, output_dir=out_dir, checkpoint_dir=cp_dir) as receiver:
        with RUDPSender("127.0.0.1", receiver.port) as sender:
            uid_norm = sender.submit_transfer(normal_file, priority=Priority.NORMAL)
            time.sleep(0.015)
            uid_crit = sender.submit_transfer(critical_file, priority=Priority.CRITICAL)

            m_crit = sender.wait_for_transfer(uid_crit, timeout=60.0)
            m_norm = sender.wait_for_transfer(uid_norm, timeout=60.0)

    assert m_crit.verified is True
    assert m_norm.verified is True
    assert m_crit.completed_at_monotonic < m_norm.completed_at_monotonic
    assert (out_dir / "critical_512kb.bin").read_bytes() == critical_file.read_bytes()
    assert (out_dir / "normal_4mb.bin").read_bytes() == normal_file.read_bytes()


def test_auto_resume_checkpoint_mid_transfer(tmp_path: Path) -> None:
    """Stop at ~45% progress, resume with a new RUDPSender and same transfer_uid."""
    src_file = tmp_path / "src" / "resume_2_4mb.bin"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    src_file.write_bytes(os.urandom(2_400_000))  # 2000 chunks of 1200B
    expected_sha = sha256_file(src_file)
    total_chunks = 2000
    uid = str(uuid.uuid4())

    out_dir = tmp_path / "server_out"
    cp_dir = tmp_path / "checkpoints"

    with RUDPReceiver(
        "127.0.0.1",
        0,
        output_dir=out_dir,
        checkpoint_dir=cp_dir,
        checkpoint_interval_chunks=64,
    ) as receiver:
        port = receiver.port
        with RUDPSender("127.0.0.1", port) as sender1:
            m1 = sender1.send_file(
                src_file,
                priority=Priority.NORMAL,
                transfer_uid=uid,
                stop_after_chunks=900,
            )
            assert m1.result == "PAUSED"

    # Restart receiver & use a brand-new sender with the same transfer_uid
    with RUDPReceiver(
        "127.0.0.1",
        port,
        output_dir=out_dir,
        checkpoint_dir=cp_dir,
        checkpoint_interval_chunks=64,
    ) as receiver2:
        with RUDPSender("127.0.0.1", receiver2.port) as sender2:
            m2 = sender2.send_file(
                src_file,
                priority=Priority.NORMAL,
                transfer_uid=uid,
            )

    assert m2.verified is True
    assert m2.result == "COMPLETED"
    assert m2.resumed_chunks > 0
    assert m2.packets_sent < total_chunks
    assert m2.sha256_actual == expected_sha
    assert (out_dir / "resume_2_4mb.bin").read_bytes() == src_file.read_bytes()


def test_empty_zero_byte_file_transfer(tmp_path: Path) -> None:
    """Transfer a 0-byte file cleanly without division-by-zero or hangs."""
    src_file = tmp_path / "src" / "empty.bin"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    src_file.write_bytes(b"")
    expected_sha = sha256_file(src_file)

    out_dir = tmp_path / "server_out"
    cp_dir = tmp_path / "checkpoints"

    with RUDPReceiver("127.0.0.1", 0, output_dir=out_dir, checkpoint_dir=cp_dir) as receiver:
        with RUDPSender("127.0.0.1", receiver.port) as sender:
            metrics = sender.send_file(src_file, priority=Priority.LOW)

    assert metrics.verified is True
    assert metrics.result == "COMPLETED"
    assert metrics.file_size == 0
    assert metrics.sha256_actual == expected_sha
    assert (out_dir / "empty.bin").read_bytes() == b""
