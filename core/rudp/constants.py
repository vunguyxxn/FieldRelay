"""Protocol constants, packet types, priorities, flags, and tuning bounds for Priority RUDP."""

from __future__ import annotations

import struct
from enum import IntEnum, IntFlag

PROTOCOL_MAGIC: bytes = b"FR"
PROTOCOL_VERSION: int = 1

# !2sBBBBIIIHHII -> magic(2), version(1), pkt_type(1), priority(1), flags(1),
#                  transfer_id(4), seq_num(4), ack_num(4), window_size(2),
#                  payload_len(2), timestamp_ms(4), crc32(4) = 30 bytes
HEADER_FORMAT: str = "!2sBBBBIIIHHII"
HEADER_SIZE: int = 30
assert struct.calcsize(HEADER_FORMAT) == HEADER_SIZE

MAX_PAYLOAD_SIZE: int = 1200
MAX_DATAGRAM_SIZE: int = HEADER_SIZE + MAX_PAYLOAD_SIZE  # 1230 bytes

# Jacobson/Karels Dynamic RTO bounds (milliseconds)
DEFAULT_RTO_MS: float = 250.0
MIN_RTO_MS: float = 80.0
MAX_RTO_MS: float = 3000.0

# Selective Repeat & AIMD Window bounds (packets)
MIN_WINDOW_SIZE: int = 4
INITIAL_WINDOW_SIZE: int = 128
MAX_WINDOW_SIZE: int = 1024


class PacketType(IntEnum):
    """RUDP packet types (uint8)."""

    SYN = 0x01
    SYN_ACK = 0x02
    DATA = 0x03
    ACK = 0x04
    NACK = 0x05
    FIN = 0x06
    FIN_ACK = 0x07
    HEARTBEAT = 0x08
    DISPATCH = 0x09
    DISCOVERY_REQ = 0x0A
    DISCOVERY_RES = 0x0B
    RESUME_REQ = 0x0C
    RESUME_RES = 0x0D
    ERROR = 0x0E


class Priority(IntEnum):
    """Strict priority levels (lower value = higher priority)."""

    CRITICAL = 0  # Fast Thumbnail / Emergency
    HIGH = 1
    NORMAL = 2
    LOW = 3


class PacketFlags(IntFlag):
    """Control bitmask flags (uint8)."""

    NONE = 0x00
    ENCRYPTED = 0x01
    COMPRESSED = 0x02
    THUMBNAIL = 0x04
    RETRANSMIT = 0x08
    DISPATCH_FILE = 0x10
    HAS_SACK = 0x20
