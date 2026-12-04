"""30-byte Binary Header framing, CRC32 verification, and NACK/SACK payload helpers."""

from __future__ import annotations

import struct
import time
import zlib
from dataclasses import dataclass
from typing import Iterable

from core.rudp.constants import (
    HEADER_FORMAT,
    HEADER_SIZE,
    INITIAL_WINDOW_SIZE,
    MAX_PAYLOAD_SIZE,
    PROTOCOL_MAGIC,
    PROTOCOL_VERSION,
    PacketFlags,
    PacketType,
    Priority,
)


class PacketError(ValueError):
    """Base exception for invalid or malformed RUDP packets."""


class PacketCorruptedError(PacketError):
    """Raised when a packet fails CRC32 integrity verification."""


def monotonic_ms() -> int:
    """Return monotonic clock in milliseconds truncated to uint32."""
    return int(time.monotonic() * 1000) & 0xFFFFFFFF


@dataclass(slots=True)
class RUDPPacket:
    """Represents a single FieldRelay RUDP datagram (30B header + up to 1200B payload)."""

    pkt_type: PacketType
    transfer_id: int = 0
    seq_num: int = 0
    ack_num: int = 0
    window_size: int = INITIAL_WINDOW_SIZE
    priority: Priority = Priority.NORMAL
    flags: int = PacketFlags.NONE
    timestamp_ms: int = 0
    payload: bytes = b""
    magic: bytes = PROTOCOL_MAGIC
    version: int = PROTOCOL_VERSION
    payload_len: int = 0
    crc32: int = 0

    def pack(self) -> bytes:
        """Serialize header and payload into network-order bytes with trailing CRC32."""
        if self.magic != PROTOCOL_MAGIC:
            raise PacketError(f"Invalid magic: {self.magic!r}")
        if self.version != PROTOCOL_VERSION:
            raise PacketError(f"Unsupported protocol version: {self.version}")
        if len(self.payload) > MAX_PAYLOAD_SIZE:
            raise PacketError(
                f"Payload size {len(self.payload)} exceeds MAX_PAYLOAD_SIZE ({MAX_PAYLOAD_SIZE})"
            )

        self.payload_len = len(self.payload)
        pkt_type_val = int(self.pkt_type)
        priority_val = int(self.priority)
        flags_val = int(self.flags)
        ts_val = self.timestamp_ms & 0xFFFFFFFF

        header_zero = struct.pack(
            HEADER_FORMAT,
            self.magic,
            self.version,
            pkt_type_val,
            priority_val,
            flags_val,
            self.transfer_id & 0xFFFFFFFF,
            self.seq_num & 0xFFFFFFFF,
            self.ack_num & 0xFFFFFFFF,
            self.window_size & 0xFFFF,
            self.payload_len & 0xFFFF,
            ts_val,
            0,
        )
        crc = zlib.crc32(header_zero + self.payload) & 0xFFFFFFFF
        self.crc32 = crc

        header_final = struct.pack(
            HEADER_FORMAT,
            self.magic,
            self.version,
            pkt_type_val,
            priority_val,
            flags_val,
            self.transfer_id & 0xFFFFFFFF,
            self.seq_num & 0xFFFFFFFF,
            self.ack_num & 0xFFFFFFFF,
            self.window_size & 0xFFFF,
            self.payload_len & 0xFFFF,
            ts_val,
            crc,
        )
        return header_final + self.payload

    @classmethod
    def unpack(cls, raw: bytes) -> "RUDPPacket":
        """Deserialize bytes into RUDPPacket, verifying CRC32 and header fields."""
        if len(raw) < HEADER_SIZE:
            raise PacketError(f"Datagram too short: {len(raw)} < {HEADER_SIZE}")

        header_bytes = raw[:HEADER_SIZE]
        payload = raw[HEADER_SIZE:]

        (
            magic,
            version,
            pkt_type_val,
            priority_val,
            flags_val,
            transfer_id,
            seq_num,
            ack_num,
            window_size,
            payload_len,
            timestamp_ms,
            received_crc,
        ) = struct.unpack(HEADER_FORMAT, header_bytes)

        # Verify CRC32 first so any single-bit flip anywhere in header or payload
        # raises PacketCorruptedError reliably.
        header_zero = struct.pack(
            HEADER_FORMAT,
            magic,
            version,
            pkt_type_val,
            priority_val,
            flags_val,
            transfer_id,
            seq_num,
            ack_num,
            window_size,
            payload_len,
            timestamp_ms,
            0,
        )
        computed_crc = zlib.crc32(header_zero + payload) & 0xFFFFFFFF
        if computed_crc != received_crc:
            raise PacketCorruptedError(
                f"CRC32 mismatch: expected 0x{received_crc:08X}, got 0x{computed_crc:08X}"
            )

        if magic != PROTOCOL_MAGIC:
            raise PacketError(f"Invalid magic: {magic!r}")
        if version != PROTOCOL_VERSION:
            raise PacketError(f"Unsupported protocol version: {version}")
        if payload_len != len(payload):
            raise PacketError(
                f"Payload length mismatch: header={payload_len}, actual={len(payload)}"
            )

        try:
            pkt_type = PacketType(pkt_type_val)
        except ValueError as exc:
            raise PacketError(f"Unknown PacketType: 0x{pkt_type_val:02X}") from exc

        try:
            priority = Priority(priority_val)
        except ValueError as exc:
            raise PacketError(f"Invalid Priority: {priority_val}") from exc

        return cls(
            magic=magic,
            version=version,
            pkt_type=pkt_type,
            priority=priority,
            flags=flags_val,
            transfer_id=transfer_id,
            seq_num=seq_num,
            ack_num=ack_num,
            window_size=window_size,
            payload_len=payload_len,
            timestamp_ms=timestamp_ms,
            crc32=received_crc,
            payload=payload,
        )


def pack_nack_payload(seq_nums: Iterable[int]) -> bytes:
    """Encode missing sequence numbers as packed uint32 (!I) array up to MAX_PAYLOAD_SIZE."""
    max_items = MAX_PAYLOAD_SIZE // 4
    items = [int(seq) & 0xFFFFFFFF for seq in seq_nums][:max_items]
    if not items:
        return b""
    return struct.pack(f"!{len(items)}I", *items)


def unpack_nack_payload(payload: bytes) -> list[int]:
    """Decode packed uint32 (!I) sequence numbers from a NACK payload."""
    if not payload:
        return []
    if len(payload) % 4 != 0:
        raise PacketError(f"Invalid NACK payload length {len(payload)} (not multiple of 4)")
    count = len(payload) // 4
    return list(struct.unpack(f"!{count}I", payload))


def pack_sack_payload(ack_num: int, sack_seqs: Iterable[int]) -> bytes:
    """Encode out-of-order received sequence numbers >= ack_num into a compact SACK bitmap."""
    offsets = sorted({seq - ack_num for seq in sack_seqs if seq >= ack_num})
    if not offsets:
        return b""
    max_offset = min(offsets[-1], MAX_PAYLOAD_SIZE * 8 - 1)
    byte_len = (max_offset // 8) + 1
    buf = bytearray(byte_len)
    for off in offsets:
        if off > max_offset:
            break
        buf[off // 8] |= 1 << (off % 8)
    return bytes(buf)


def unpack_sack_payload(ack_num: int, payload: bytes) -> list[int]:
    """Decode a SACK bitmap payload back into absolute sequence numbers >= ack_num."""
    result: list[int] = []
    for byte_idx, byte_val in enumerate(payload):
        if byte_val == 0:
            continue
        for bit_idx in range(8):
            if byte_val & (1 << bit_idx):
                result.append(ack_num + (byte_idx * 8) + bit_idx)
    return result
