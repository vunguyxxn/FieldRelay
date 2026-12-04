"""Strict Priority Scheduler (P0..P3) with per-transfer round-robin fairness."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Optional

from core.rudp.constants import Priority


@dataclass(slots=True)
class ScheduledItem:
    """An item dequeued from the PriorityScheduler."""

    transfer_id: int
    priority: Priority
    item: Any


class PriorityScheduler:
    """4-level strict priority queue (P0=CRITICAL .. P3=LOW).

    Higher priority queues always preempt lower priority queues without dropping
    or cancelling lower-priority items. Within the same priority level, active
    transfer_ids are served round-robin.
    """

    def __init__(self) -> None:
        self._active_transfers: dict[Priority, deque[int]] = {
            p: deque() for p in Priority
        }
        self._queues: dict[Priority, dict[int, deque[Any]]] = {
            p: {} for p in Priority
        }
        self._total_count: int = 0

    def enqueue(self, transfer_id: int, priority: Priority, item: Any) -> None:
        """Enqueue an item under the given transfer_id and priority."""
        prio = Priority(priority)
        per_transfer = self._queues[prio]
        if transfer_id not in per_transfer:
            per_transfer[transfer_id] = deque()
            self._active_transfers[prio].append(transfer_id)
        per_transfer[transfer_id].append(item)
        self._total_count += 1

    def requeue_front(self, transfer_id: int, priority: Priority, item: Any) -> None:
        """Re-insert a deferred item at the front of its transfer queue to preserve order."""
        prio = Priority(priority)
        per_transfer = self._queues[prio]
        if transfer_id not in per_transfer:
            per_transfer[transfer_id] = deque()
            self._active_transfers[prio].append(transfer_id)
        per_transfer[transfer_id].appendleft(item)
        self._total_count += 1

    def dequeue(self) -> Optional[ScheduledItem]:
        """Pop the next item from the highest non-empty priority level."""
        for prio in (Priority.CRITICAL, Priority.HIGH, Priority.NORMAL, Priority.LOW):
            active = self._active_transfers[prio]
            if not active:
                continue
            transfer_id = active.popleft()
            q = self._queues[prio][transfer_id]
            item = q.popleft()
            self._total_count -= 1
            if q:
                active.append(transfer_id)
            else:
                del self._queues[prio][transfer_id]
            return ScheduledItem(transfer_id=transfer_id, priority=prio, item=item)
        return None

    def remove_transfer(self, transfer_id: int) -> None:
        """Discard queued chunks from an ended attempt before reusing its ID."""
        for priority, queues in self._queues.items():
            old = queues.pop(transfer_id, None)
            if old is not None:
                self._total_count -= len(old)
                self._active_transfers[priority] = deque(
                    tid for tid in self._active_transfers[priority] if tid != transfer_id
                )

    def pending_count(self, priority: Optional[Priority] = None) -> int:
        """Return number of queued items overall or for a specific priority."""
        if priority is None:
            return self._total_count
        prio = Priority(priority)
        return sum(len(q) for q in self._queues[prio].values())

    def is_empty(self) -> bool:
        """Return True when no items are queued across all priority levels."""
        return self._total_count == 0

    def __len__(self) -> int:
        return self._total_count
