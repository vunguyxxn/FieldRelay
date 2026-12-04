"""Jacobson/Karels Dynamic RTO estimator with Karn's Algorithm and exponential backoff."""

from __future__ import annotations

from core.rudp.constants import DEFAULT_RTO_MS, MAX_RTO_MS, MIN_RTO_MS


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class RTTEstimator:
    """Estimates Smoothed RTT (SRTT), RTTVAR, and Retransmission Timeout (RTO)."""

    ALPHA: float = 1.0 / 8.0
    BETA: float = 1.0 / 4.0

    def __init__(
        self,
        initial_rto_ms: float = DEFAULT_RTO_MS,
        min_rto_ms: float = MIN_RTO_MS,
        max_rto_ms: float = MAX_RTO_MS,
    ) -> None:
        self.min_rto_ms = min_rto_ms
        self.max_rto_ms = max_rto_ms
        self.srtt_ms: float = 0.0
        self.rttvar_ms: float = 0.0
        self.rto_ms: float = _clamp(initial_rto_ms, min_rto_ms, max_rto_ms)
        self._sample_count: int = 0
        self._rtt_sum_ms: float = 0.0

    def on_rtt_sample(self, rtt_ms: float, is_retransmit: bool = False) -> float:
        """Update SRTT/RTTVAR/RTO from a measured RTT sample.

        Applies Karn's Algorithm: samples from retransmitted packets are ignored
        to avoid RTT ambiguity.
        """
        if is_retransmit or rtt_ms < 0:
            return self.rto_ms

        if self._sample_count == 0:
            self.srtt_ms = rtt_ms
            self.rttvar_ms = rtt_ms / 2.0
        else:
            self.rttvar_ms = (1.0 - self.BETA) * self.rttvar_ms + self.BETA * abs(
                self.srtt_ms - rtt_ms
            )
            self.srtt_ms = (1.0 - self.ALPHA) * self.srtt_ms + self.ALPHA * rtt_ms

        self._sample_count += 1
        self._rtt_sum_ms += rtt_ms
        self.rto_ms = _clamp(
            self.srtt_ms + 4.0 * self.rttvar_ms,
            self.min_rto_ms,
            self.max_rto_ms,
        )
        return self.rto_ms

    def on_timeout(self) -> float:
        """Double RTO on consecutive timeout (exponential backoff), clamped to max_rto_ms."""
        self.rto_ms = _clamp(self.rto_ms * 2.0, self.min_rto_ms, self.max_rto_ms)
        return self.rto_ms

    @property
    def rto_seconds(self) -> float:
        """Current RTO in seconds."""
        return self.rto_ms / 1000.0

    @property
    def avg_rtt_ms(self) -> float:
        """Average measured RTT in milliseconds (0.0 if no samples yet)."""
        if self._sample_count == 0:
            return 0.0
        return self._rtt_sum_ms / self._sample_count

    @property
    def sample_count(self) -> int:
        """Number of valid (non-retransmit) RTT samples recorded."""
        return self._sample_count
