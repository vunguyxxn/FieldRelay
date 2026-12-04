"""Comprehensive unit tests for Priority RUDP core modules and crypto primitives."""

from __future__ import annotations

import hashlib
import os
import random
import struct
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

from core.rudp.constants import (
    HEADER_FORMAT,
    HEADER_SIZE,
    MAX_DATAGRAM_SIZE,
    MAX_PAYLOAD_SIZE,
    MAX_RTO_MS,
    MIN_RTO_MS,
    MIN_WINDOW_SIZE,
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
from core.security.crypto import (
    decrypt_aes_gcm,
    derive_key_from_passphrase,
    encrypt_aes_gcm,
    generate_aes_key,
    sha256_bytes,
    sha256_file,
)


def test_header_size_and_packet_roundtrip() -> None:
    """Verify 30-byte binary header and lossless pack/unpack roundtrip."""
    assert struct.calcsize(HEADER_FORMAT) == 30
    assert HEADER_SIZE == 30
    assert MAX_DATAGRAM_SIZE == 1230

    payload = b"FieldRelay-RUDP-Payload-Data-0123456789"
    ts = monotonic_ms()
    pkt = RUDPPacket(
        pkt_type=PacketType.DATA,
        priority=Priority.HIGH,
        flags=PacketFlags.ENCRYPTED | PacketFlags.COMPRESSED,
        transfer_id=0x12345678,
        seq_num=42,
        ack_num=40,
        window_size=64,
        timestamp_ms=ts,
        payload=payload,
    )
    raw = pkt.pack()
    assert len(raw) == HEADER_SIZE + len(payload)

    decoded = RUDPPacket.unpack(raw)
    assert decoded.magic == b"FR"
    assert decoded.version == 1
    assert decoded.pkt_type == PacketType.DATA
    assert decoded.priority == Priority.HIGH
    assert decoded.flags == (PacketFlags.ENCRYPTED | PacketFlags.COMPRESSED)
    assert decoded.transfer_id == 0x12345678
    assert decoded.seq_num == 42
    assert decoded.ack_num == 40
    assert decoded.window_size == 64
    assert decoded.payload_len == len(payload)
    assert decoded.timestamp_ms == ts
    assert decoded.payload == payload


def test_every_single_bit_flip_detected_by_crc32() -> None:
    """Flipping any single bit in header or payload must raise PacketCorruptedError."""
    pkt = RUDPPacket(
        pkt_type=PacketType.DATA,
        priority=Priority.CRITICAL,
        flags=PacketFlags.THUMBNAIL,
        transfer_id=99,
        seq_num=7,
        ack_num=5,
        window_size=32,
        timestamp_ms=123456,
        payload=b"A" * 64,
    )
    raw = pkt.pack()

    for byte_idx in range(len(raw)):
        for bit_idx in range(8):
            corrupted = bytearray(raw)
            corrupted[byte_idx] ^= 1 << bit_idx
            with pytest.raises(PacketCorruptedError):
                RUDPPacket.unpack(bytes(corrupted))


def test_packet_validation_errors() -> None:
    """Reject oversized payloads and truncated datagrams."""
    with pytest.raises(PacketError):
        RUDPPacket(pkt_type=PacketType.DATA, payload=b"X" * (MAX_PAYLOAD_SIZE + 1)).pack()

    with pytest.raises(PacketError):
        RUDPPacket.unpack(b"FR\x01" + b"\x00" * 10)


def test_nack_and_sack_payload_helpers() -> None:
    """Verify NACK uint32 list and SACK bitmap encoding/decoding."""
    missing = [3, 7, 8, 15, 1024]
    nack_bytes = pack_nack_payload(missing)
    assert len(nack_bytes) == len(missing) * 4
    assert unpack_nack_payload(nack_bytes) == missing

    ack_num = 10
    sacked = [11, 13, 18, 25]
    sack_bytes = pack_sack_payload(ack_num, sacked)
    assert unpack_sack_payload(ack_num, sack_bytes) == sacked


def test_rtt_estimator_jacobson_karels_karn_and_backoff() -> None:
    """Verify Jacobson/Karels RTO, Karn's algorithm, clamping, and backoff."""
    est = RTTEstimator(initial_rto_ms=250.0)
    assert est.sample_count == 0
    assert est.rto_ms == 250.0

    # First sample: 100ms -> SRTT=100, RTTVAR=50 -> RTO = 100 + 4*50 = 300ms
    rto1 = est.on_rtt_sample(100.0, is_retransmit=False)
    assert est.sample_count == 1
    assert est.srtt_ms == pytest.approx(100.0)
    assert est.rttvar_ms == pytest.approx(50.0)
    assert rto1 == pytest.approx(300.0)

    # Karn's algorithm: retransmit sample must be completely ignored
    rto_after_retx = est.on_rtt_sample(2000.0, is_retransmit=True)
    assert est.sample_count == 1
    assert est.srtt_ms == pytest.approx(100.0)
    assert rto_after_retx == pytest.approx(300.0)

    # Very small RTT clamps to MIN_RTO_MS (80ms)
    est_fast = RTTEstimator()
    rto_fast = est_fast.on_rtt_sample(5.0)
    assert rto_fast == MIN_RTO_MS

    # Exponential backoff doubles RTO and clamps to MAX_RTO_MS (3000ms)
    assert est.on_timeout() == pytest.approx(600.0)
    assert est.on_timeout() == pytest.approx(1200.0)
    assert est.on_timeout() == pytest.approx(2400.0)
    assert est.on_timeout() == MAX_RTO_MS
    assert est.rto_seconds == pytest.approx(3.0)


def test_selective_repeat_window_sack_nack_and_aimd() -> None:
    """Verify Selective Repeat window sliding, SACK, NACK lookup, timeouts, and AIMD."""
    win = SelectiveRepeatWindow(initial_window=8, min_window=4, max_window=32, peer_window=16)
    assert win.effective_window == 8

    for seq in range(6):
        assert win.can_send() is True
        win.register_sent(seq, f"pkt-{seq}".encode(), now=1.0 + seq * 0.01)

    # Cumulative ACK=2 + SACK={3, 5} -> acks 0, 1, 3, 5; send_base advances to 2 (waiting for 2)
    acked = win.on_cumulative_ack(ack_num=2, sack_seqs=[3, 5])
    assert [p.seq_num for p in acked] == [0, 1, 3, 5]
    assert win.send_base == 2
    assert set(win.in_flight.keys()) == {2, 4}

    # NACK for missing {2, 4} returns only those 2 packets
    nacks = win.get_nack_packets([2, 4, 99])
    assert [p.seq_num for p in nacks] == [2, 4]

    # Timeout scan
    timed_out = win.get_timed_out_packets(now=1.5, rto_sec=0.25)
    assert [p.seq_num for p in timed_out] == [2, 4]
    win.mark_retransmitted(2, now=1.5)
    assert win.in_flight[2].retransmit_count == 1

    # Cumulative ACK=3 now advances send_base past already-SACKed 3 -> send_base becomes 4
    win.on_cumulative_ack(ack_num=3)
    assert win.send_base == 4

    # AIMD: clean RTT increases cwnd by 1; loss multiplies by 0.7 with floor MIN_WINDOW_SIZE
    assert win.on_clean_rtt() == 9
    assert win.on_loss_event() == 6  # int(9 * 0.7) == 6
    assert win.on_loss_event() == MIN_WINDOW_SIZE  # int(6 * 0.7) == 4


def test_reassembly_buffer_reversed_order_and_sha256(tmp_path: Path) -> None:
    """Receive chunks in completely reversed order and verify 100% SHA-256 match."""
    chunk_size = 512
    data = os.urandom(chunk_size * 15 + 123)
    expected_sha = sha256_bytes(data)
    total_chunks = (len(data) + chunk_size - 1) // chunk_size

    cp_dir = tmp_path / "checkpoints"
    out_file = tmp_path / "out" / "reversed.bin"

    with ReassemblyBuffer(
        transfer_uid="uid-rev-001",
        total_chunks=total_chunks,
        file_size=len(data),
        chunk_size=chunk_size,
        sha256_expected=expected_sha,
        checkpoint_dir=cp_dir,
    ) as buf:
        for seq in reversed(range(total_chunks)):
            chunk = data[seq * chunk_size : (seq + 1) * chunk_size]
            res = buf.receive_chunk(seq, chunk)
            if seq > 0:
                assert res == ChunkInsertResult.ACCEPTED_OUT_OF_ORDER
            else:
                assert res == ChunkInsertResult.ACCEPTED_IN_ORDER

        assert buf.out_of_order_count == total_chunks - 1
        assert buf.expected_seq == total_chunks
        assert buf.is_complete is True
        ok, actual_sha = buf.finalize(out_file)

    assert ok is True
    assert actual_sha == expected_sha
    assert out_file.read_bytes() == data
    assert not (cp_dir / "uid-rev-001.meta").exists()


def test_reassembly_buffer_checkpoint_resume_from_45_percent(tmp_path: Path) -> None:
    """Stop at ~45%, reload .part + .meta checkpoint, receive missing chunks, verify SHA-256."""
    chunk_size = 256
    data = os.urandom(chunk_size * 20 + 77)
    expected_sha = sha256_bytes(data)
    total_chunks = (len(data) + chunk_size - 1) // chunk_size  # 21 chunks
    cp_dir = tmp_path / "checkpoints"
    out_file = tmp_path / "out" / "resumed.bin"

    all_seqs = list(range(total_chunks))
    rng = random.Random(2026)
    rng.shuffle(all_seqs)
    split_idx = int(total_chunks * 0.45)  # ~45% -> 9 chunks
    first_batch = all_seqs[:split_idx]

    with ReassemblyBuffer(
        transfer_uid="uid-resume-45",
        total_chunks=total_chunks,
        file_size=len(data),
        chunk_size=chunk_size,
        sha256_expected=expected_sha,
        checkpoint_dir=cp_dir,
    ) as buf1:
        for seq in first_batch:
            chunk = data[seq * chunk_size : (seq + 1) * chunk_size]
            buf1.receive_chunk(seq, chunk)

        # Duplicate & out-of-range checks
        assert buf1.receive_chunk(first_batch[0], b"dup") == ChunkInsertResult.DUPLICATE
        assert buf1.receive_chunk(total_chunks + 5, b"oor") == ChunkInsertResult.OUT_OF_RANGE
        buf1.save_checkpoint()

    # Reload checkpoint into a brand new ReassemblyBuffer instance
    with ReassemblyBuffer.load_checkpoint(cp_dir, "uid-resume-45") as buf2:
        assert buf2.received_count == len(first_batch)
        missing = buf2.get_missing_seqs(max_count=100)
        assert set(missing) == set(all_seqs[split_idx:])

        for seq in missing:
            chunk = data[seq * chunk_size : (seq + 1) * chunk_size]
            buf2.receive_chunk(seq, chunk)

        assert buf2.is_complete is True
        ok, actual_sha = buf2.finalize(out_file)

    assert ok is True
    assert actual_sha == expected_sha
    assert out_file.read_bytes() == data


def test_reassembly_buffer_detects_hash_mismatch(tmp_path: Path) -> None:
    """Finalize must return (False, actual_sha256) if expected SHA-256 does not match."""
    data = b"corrupted-payload-check"
    cp_dir = tmp_path / "checkpoints"
    out_file = tmp_path / "out" / "bad.bin"

    with ReassemblyBuffer(
        transfer_uid="uid-bad-hash",
        total_chunks=1,
        file_size=len(data),
        chunk_size=1200,
        sha256_expected="0" * 64,
        checkpoint_dir=cp_dir,
    ) as buf:
        buf.receive_chunk(0, data)
        buf.save_checkpoint()
        ok, actual = buf.finalize(out_file)

    assert ok is False
    assert actual == sha256_bytes(data)
    assert not out_file.exists()
    assert (cp_dir / "uid-bad-hash.part").exists()


def test_priority_scheduler_strict_preemption_without_loss() -> None:
    """CRITICAL (P0) items must always dequeue before NORMAL (P2) without dropping NORMAL."""
    sched = PriorityScheduler()
    for i in range(10):
        sched.enqueue(transfer_id=100, priority=Priority.NORMAL, item=f"norm-a-{i}")
        sched.enqueue(transfer_id=101, priority=Priority.NORMAL, item=f"norm-b-{i}")

    # Inject CRITICAL items while 20 NORMAL items are queued
    for j in range(3):
        sched.enqueue(transfer_id=200, priority=Priority.CRITICAL, item=f"crit-{j}")

    assert len(sched) == 23
    assert sched.pending_count(Priority.CRITICAL) == 3
    assert sched.pending_count(Priority.NORMAL) == 20

    dequeued = []
    while not sched.is_empty():
        item = sched.dequeue()
        assert item is not None
        dequeued.append((item.priority, item.item))

    assert [x[1] for x in dequeued[:3]] == ["crit-0", "crit-1", "crit-2"]
    normal_items = [x[1] for x in dequeued[3:]]
    assert len(normal_items) == 20
    assert set(normal_items) == {f"norm-a-{i}" for i in range(10)} | {
        f"norm-b-{i}" for i in range(10)
    }


def test_crypto_sha256_and_aes_gcm_tamper_detection(tmp_path: Path) -> None:
    """Verify streaming SHA-256, PBKDF2, and AES-256-GCM tamper detection."""
    sample_file = tmp_path / "large_sample.bin"
    raw = os.urandom(200_000)
    sample_file.write_bytes(raw)
    assert sha256_file(sample_file) == hashlib.sha256(raw).hexdigest()

    key = generate_aes_key()
    assert len(key) == 32
    derived1 = derive_key_from_passphrase("FieldRelay#2026", b"salt12345678", iterations=10_000)
    derived2 = derive_key_from_passphrase("FieldRelay#2026", b"salt12345678", iterations=10_000)
    assert derived1 == derived2
    assert len(derived1) == 32

    aad = b"transfer_id=42"
    plaintext = b"Sensitive field telemetry and image chunk"
    blob = encrypt_aes_gcm(key, plaintext, aad=aad)
    assert decrypt_aes_gcm(key, blob, aad=aad) == plaintext

    # Tampering 1 bit in ciphertext/tag must raise InvalidTag
    tampered = bytearray(blob)
    tampered[-1] ^= 0x01
    with pytest.raises(InvalidTag):
        decrypt_aes_gcm(key, bytes(tampered), aad=aad)

    # Wrong AAD must raise InvalidTag
    with pytest.raises(InvalidTag):
        decrypt_aes_gcm(key, blob, aad=b"transfer_id=99")
