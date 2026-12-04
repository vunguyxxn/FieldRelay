"""Selective Repeat sliding window and AIMD congestion control."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from core.rudp.constants import (
    INITIAL_WINDOW_SIZE,
    MAX_WINDOW_SIZE,
    MIN_WINDOW_SIZE,
)


@dataclass(slots=True)
class InFlightPacket:
    """Tracks a sent but unacknowledged RUDP datagram."""

    seq_num: int
    raw_bytes: bytes
    sent_at: float
    first_sent_at: float
    retransmit_count: int = 0
    acked: bool = False


class SelectiveRepeatWindow:
    """Manages in-flight packets, cumulative/SACK ACKs, NACK lookups, and AIMD."""

    def __init__(
        self,
        initial_window: int = INITIAL_WINDOW_SIZE,
        min_window: int = MIN_WINDOW_SIZE,
        max_window: int = MAX_WINDOW_SIZE,
        peer_window: int = MAX_WINDOW_SIZE,
        ssthresh: Optional[int] = None,
    ) -> None:
        self.min_window = min_window
        self.max_window = max_window
        self.cwnd: float = float(max(min_window, min(initial_window, max_window)))
        self.ssthresh: float = float(
            ssthresh if ssthresh is not None else max(min_window, max_window // 2)
        )
        self.peer_window: int = max(min_window, peer_window)
        self.send_base: int = 0
        self.next_seq: int = 0
        self.in_flight: dict[int, InFlightPacket] = {}
        self._sacked_above_base: set[int] = set()

    @property
    def effective_window(self) -> int:
        """Current usable window bounded by AIMD cwnd, peer advertised window, and min_window."""
        return max(self.min_window, min(int(self.cwnd), self.peer_window))

    def can_send(self) -> bool:
        """Return True if another packet can be placed in flight."""
        return len(self.in_flight) < self.effective_window

    def register_sent(self, seq_num: int, raw_bytes: bytes, now: float) -> InFlightPacket:
        """Record a newly transmitted packet in the in-flight map."""
        pkt = InFlightPacket(
            seq_num=seq_num,
            raw_bytes=raw_bytes,
            sent_at=now,
            first_sent_at=now,
        )
        self.in_flight[seq_num] = pkt
        if seq_num >= self.next_seq:
            self.next_seq = seq_num + 1
        return pkt

    def mark_retransmitted(self, seq_num: int, now: float) -> Optional[InFlightPacket]:
        """Increment retransmit counter and refresh sent_at timestamp."""
        pkt = self.in_flight.get(seq_num)
        if pkt is None:
            return None
        pkt.retransmit_count += 1
        pkt.sent_at = now
        return pkt

    def on_cumulative_ack(
        self, ack_num: int, sack_seqs: Iterable[int] = ()
    ) -> list[InFlightPacket]:
        """Process cumulative ACK (< ack_num) and optional SACK sequence numbers.

        Advances send_base continuously and returns newly acknowledged packets.
        """
        newly_acked: list[InFlightPacket] = []

        # 1. Acknowledge all in-flight packets strictly below ack_num
        to_remove = [seq for seq in self.in_flight if seq < ack_num]
        for seq in sorted(to_remove):
            pkt = self.in_flight.pop(seq)
            pkt.acked = True
            newly_acked.append(pkt)

        # 2. Acknowledge SACKed packets >= ack_num
        for seq in sack_seqs:
            if seq >= ack_num:
                self._sacked_above_base.add(seq)
                pkt = self.in_flight.pop(seq, None)
                if pkt is not None:
                    pkt.acked = True
                    newly_acked.append(pkt)

        # 3. Advance send_base past ack_num and any contiguous SACKed packets
        if ack_num > self.send_base:
            self.send_base = ack_num
        self._sacked_above_base = {s for s in self._sacked_above_base if s >= self.send_base}
        while self.send_base in self._sacked_above_base:
            self._sacked_above_base.discard(self.send_base)
            self.send_base += 1

        return newly_acked

    def get_nack_packets(self, missing_seqs: Iterable[int]) -> list[InFlightPacket]:
        """Return only the in-flight packets matching the requested missing sequence numbers."""
        result: list[InFlightPacket] = []
        seen: set[int] = set()
        for seq in missing_seqs:
            if seq in seen:
                continue
            seen.add(seq)
            pkt = self.in_flight.get(seq)
            if pkt is not None:
                result.append(pkt)
        return result

    def get_timed_out_packets(self, now: float, rto_sec: float) -> list[InFlightPacket]:
        """Return all in-flight packets whose elapsed time since sent_at >= rto_sec."""
        return [
            pkt
            for pkt in sorted(self.in_flight.values(), key=lambda p: p.seq_num)
            if (now - pkt.sent_at) >= rto_sec
        ]

    def on_clean_rtt(self, acked_count: int = 1) -> int:
        """Slow Start when cwnd < ssthresh, then AIMD additive increase (+1)."""
        if self.cwnd < self.ssthresh:
            inc = float(max(1, acked_count))
            self.cwnd = min(float(self.max_window), self.cwnd + inc)
        else:
            self.cwnd = min(float(self.max_window), self.cwnd + 1.0)
        return self.effective_window

    def on_loss_event(self) -> int:
        """AIMD multiplicative decrease (* 0.7, floor min_window) on loss or timeout."""
        reduced = float(max(self.min_window, int(self.cwnd * 0.7)))
        self.ssthresh = reduced
        self.cwnd = reduced
        return self.effective_window
