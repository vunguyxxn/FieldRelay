"""Live Transfer Queue view with ProgressBar, Pause/Resume, and Client Chaos sliders."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import flet as ft

from core.rudp.constants import Priority
from core.rudp.transport import TransferMetrics
from services.client_service import FieldStationService
from ui.theme import (
    BG_CARD,
    BG_SURFACE,
    BORDER_SUBTLE,
    COLOR_ACCENT,
    COLOR_CRITICAL,
    COLOR_HIGH,
    COLOR_NORMAL,
    COLOR_SUCCESS,
    TEXT_MUTED,
    TEXT_PRIMARY,
    build_badge,
    priority_color,
)


@dataclass
class _QueueEntry:
    transfer_uid: str
    file_name: str
    file_role: str
    total_chunks: int
    file_path: Path
    priority: Priority
    encrypted: bool
    progress_bar: ft.ProgressBar
    stats_text: ft.Text
    status_badge: ft.Container
    cancel_event: Optional[threading.Event] = None
    state: str = "TRANSFERRING"
    speed_kbps: float = 0.0


class QueueView:
    """Displays live Priority RUDP transfers, Pause/Resume controls, and Client Chaos."""

    def __init__(
        self,
        service: FieldStationService,
        page: Optional[ft.Page] = None,
    ) -> None:
        self.service = service
        self.page = page
        self._entries: dict[str, _QueueEntry] = {}
        self._last_ui_update: float = 0.0
        self._state_lock = threading.RLock()
        self._summary = ft.Text("No transfers queued.", size=12, color=COLOR_ACCENT)
        self._overall_progress = ft.ProgressBar(value=0.0, color=COLOR_SUCCESS)
        self._list_col = ft.Column(spacing=10)

        snap = self.service.chaos_config.snapshot()
        self.chaos_switch = ft.Switch(
            label="Client Outbound Chaos",
            value=snap.enabled,
            active_color=COLOR_CRITICAL,
            on_change=lambda _: self._sync_chaos(),
        )
        self.loss_slider = ft.Slider(min=0, max=50, divisions=50, value=snap.loss_pct, on_change=lambda _: self._sync_chaos())
        self.reorder_slider = ft.Slider(min=0, max=50, divisions=50, value=snap.reorder_pct, on_change=lambda _: self._sync_chaos())
        self.jitter_slider = ft.Slider(min=0, max=500, divisions=50, value=snap.jitter_ms, on_change=lambda _: self._sync_chaos())
        self.corrupt_slider = ft.Slider(min=0, max=20, divisions=20, value=snap.corrupt_pct, on_change=lambda _: self._sync_chaos())
        self._chaos_label = ft.Text("Chaos: OFF", size=12, color=TEXT_MUTED)

        self.root = ft.Column(
            expand=True,
            spacing=14,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Text("Live Transfer Queue (Priority RUDP)", size=20, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                self._summary,
                self._overall_progress,
                ft.Container(
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=14,
                    content=ft.Column(
                        spacing=8,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[self.chaos_switch, self._chaos_label],
                            ),
                            ft.Row(
                                spacing=10,
                                controls=[
                                    ft.Column(expand=True, controls=[ft.Text("Loss %", size=11, color=TEXT_MUTED), self.loss_slider]),
                                    ft.Column(expand=True, controls=[ft.Text("Reorder %", size=11, color=TEXT_MUTED), self.reorder_slider]),
                                    ft.Column(expand=True, controls=[ft.Text("Jitter ms", size=11, color=TEXT_MUTED), self.jitter_slider]),
                                    ft.Column(expand=True, controls=[ft.Text("Corrupt %", size=11, color=TEXT_MUTED), self.corrupt_slider]),
                                ],
                            ),
                        ],
                    ),
                ),
                ft.Container(
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=14,
                    content=self._list_col,
                ),
            ],
        )
        self._render_empty_if_needed()

    def build(self) -> ft.Control:
        return self.root

    def _sync_chaos(self) -> None:
        self.service.chaos_config.update(
            enabled=bool(self.chaos_switch.value),
            loss_pct=float(self.loss_slider.value or 0.0),
            reorder_pct=float(self.reorder_slider.value or 0.0),
            jitter_ms=float(self.jitter_slider.value or 0.0),
            corrupt_pct=float(self.corrupt_slider.value or 0.0),
        )
        s = self.service.chaos_config.snapshot()
        self._chaos_label.value = (
            f"ACTIVE: Loss {s.loss_pct:.0f}% | Reorder {s.reorder_pct:.0f}% | "
            f"Jitter {s.jitter_ms:.0f}ms | Corrupt {s.corrupt_pct:.0f}%"
            if s.enabled
            else "Chaos: OFF"
        )
        if self.page is not None:
            self.page.update()

    def _render_empty_if_needed(self) -> None:
        if not self._entries:
            self._list_col.controls = [
                ft.Text("No transfers queued yet. Compose a Mission Package to begin.", size=12, color=TEXT_MUTED)
            ]

    def register_item(
        self,
        transfer_uid: str,
        file_name: str,
        file_role: str,
        total_chunks: int,
        file_path: Path,
        priority: Priority,
        encrypted: bool,
        cancel_event: Optional[threading.Event] = None,
    ) -> None:
        """Add a newly queued transfer item to the Live Queue UI."""
        pb = ft.ProgressBar(value=0.0, color=COLOR_ACCENT, bgcolor=BG_SURFACE)
        stats_txt = ft.Text(f"0 / {total_chunks} chunks • 0.0 KB/s", size=11, color=TEXT_MUTED)
        badge = build_badge("TRANSFERRING", COLOR_ACCENT)

        entry = _QueueEntry(
            transfer_uid=transfer_uid,
            file_name=file_name,
            file_role=file_role,
            total_chunks=total_chunks,
            file_path=file_path,
            priority=priority,
            encrypted=encrypted,
            progress_bar=pb,
            stats_text=stats_txt,
            status_badge=badge,
            cancel_event=cancel_event,
        )
        self._entries[transfer_uid] = entry
        self._refresh_summary()
        self._rebuild_list()

    def _rebuild_list(self) -> None:
        if not self._entries:
            self._render_empty_if_needed()
            return

        cards: list[ft.Control] = []
        for entry in reversed(list(self._entries.values())):
            cards.append(
                ft.Container(
                    bgcolor=BG_SURFACE,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=10,
                    padding=12,
                    content=ft.Column(
                        spacing=6,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Row(
                                        spacing=8,
                                        controls=[
                                            build_badge(entry.priority.name, priority_color(entry.priority.name)),
                                            ft.Text(f"[{entry.file_role}] {entry.file_name}", size=13, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                        ],
                                    ),
                                    entry.status_badge,
                                ],
                            ),
                            entry.progress_bar,
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    entry.stats_text,
                                    ft.Row(
                                        spacing=6,
                                        controls=[
                                            ft.Button(
                                                "Pause / Disconnect",
                                                icon=ft.Icons.PAUSE,
                                                bgcolor=COLOR_HIGH,
                                                color=TEXT_PRIMARY,
                                                on_click=lambda _, uid=entry.transfer_uid: self.pause_transfer(uid),
                                            ),
                                            ft.Button(
                                                "Resume Checkpoint",
                                                icon=ft.Icons.PLAY_ARROW,
                                                bgcolor=COLOR_NORMAL,
                                                color=TEXT_PRIMARY,
                                                on_click=lambda _, uid=entry.transfer_uid: self.resume_transfer(uid),
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                        ],
                    ),
                )
            )
        self._list_col.controls = cards
        if self.page is not None:
            self.page.update()

    def _refresh_summary(self) -> None:
        entries = list(self._entries.values())
        sizes = [entry.file_path.stat().st_size if entry.file_path.exists() else entry.total_chunks * 1200 for entry in entries]
        total = sum(sizes)
        done = sum(size * float(entry.progress_bar.value or 0) for size, entry in zip(sizes, entries))
        verified = sum(entry.state == "COMPLETED" for entry in entries)
        self._overall_progress.value = done / total if total else (1.0 if entries else 0.0)
        speed = sum(entry.speed_kbps for entry in entries if entry.state in {"TRANSFERRING", "RESUMING"})
        eta = f"{(total - done) / (speed * 1024):.0f}s" if speed > 0 and total > done else "--"
        suffix = " • All files SHA-256 VERIFIED" if entries and verified == len(entries) else ""
        self._summary.value = f"Overall {self._overall_progress.value * 100:.1f}% • Verified {verified}/{len(entries)} • ETA {eta}{suffix}"

    def update_progress(
        self, transfer_uid: str, done_chunks: int, total_chunks: int, speed_kbps: float
    ) -> None:
        """Throttled progress update (~10-15 Hz) safe for background threads."""
        entry = self._entries.get(transfer_uid)
        if entry is None:
            return
        entry.speed_kbps = max(0.0, speed_kbps)
        if entry.state in {"PAUSED", "PAUSING"}:
            return
        ratio = (done_chunks / total_chunks) if total_chunks > 0 else 1.0
        entry.progress_bar.value = max(0.0, min(1.0, ratio))
        entry.stats_text.value = f"{done_chunks} / {total_chunks} chunks • {speed_kbps:.1f} KB/s"

        self._refresh_summary()
        now = time.monotonic()
        if (now - self._last_ui_update) >= 0.08 or done_chunks >= total_chunks:
            self._last_ui_update = now
            if self.page is not None:
                self.page.update()

    def mark_finished(self, metrics: TransferMetrics) -> None:
        """Update badge and final metrics (SHA-256 VERIFIED / PAUSED / FAILED)."""
        entry = self._entries.get(metrics.transfer_uid)
        if entry is None:
            return
        entry.state = "COMPLETED" if metrics.verified else metrics.result
        entry.speed_kbps = 0.0
        if metrics.verified:
            entry.progress_bar.value = 1.0
            entry.progress_bar.color = COLOR_SUCCESS
            entry.status_badge.bgcolor = COLOR_SUCCESS
            entry.status_badge.content.value = "SHA-256 VERIFIED"
        elif metrics.result == "PAUSED":
            entry.status_badge.bgcolor = COLOR_HIGH
            entry.status_badge.content.value = "PAUSED"
        else:
            entry.status_badge.bgcolor = COLOR_CRITICAL
            entry.status_badge.content.value = metrics.result

        self._refresh_summary()
        entry.stats_text.value = (
            f"Result: {metrics.result} • Sent: {metrics.packets_sent} | Retx: {metrics.packets_retransmitted} | "
            f"RTT: {metrics.avg_rtt_ms:.1f}ms | Speed: {metrics.avg_speed_kbps:.1f} KB/s"
        )
        if self.page is not None:
            self.page.update()

    def pause_transfer(self, transfer_uid: str) -> None:
        entry = self._entries.get(transfer_uid)
        if entry is not None and entry.cancel_event is not None and entry.state in {"TRANSFERRING", "RESUMING"}:
            entry.state = "PAUSING"
            entry.speed_kbps = 0.0
            entry.cancel_event.set()
            entry.status_badge.bgcolor = COLOR_HIGH
            entry.status_badge.content.value = "PAUSING..."
            if self.page is not None:
                self.page.update()

    def resume_transfer(self, transfer_uid: str) -> None:
        entry = self._entries.get(transfer_uid)
        if entry is None or entry.state not in {"PAUSED", "FAILED", "ERROR", "TIMEOUT"}:
            return
        entry.state = "RESUMING"
        cancel_ev = threading.Event()
        entry.cancel_event = cancel_ev
        entry.status_badge.bgcolor = COLOR_ACCENT
        entry.status_badge.content.value = "RESUMING"
        if self.page is not None:
            self.page.update()

        def _worker() -> None:
            try:
                m = self.service.resume_file_transfer(
                    file_path=entry.file_path,
                    transfer_uid=entry.transfer_uid,
                    priority=entry.priority,
                    encrypted=entry.encrypted,
                    on_progress=self.update_progress,
                    cancel_event=cancel_ev,
                )
                self.mark_finished(m)
            except Exception as exc:
                entry.state = "ERROR"
                entry.status_badge.bgcolor = COLOR_CRITICAL
                entry.status_badge.content.value = "ERROR"
                entry.stats_text.value = f"Resume error: {exc}"
                if self.page is not None:
                    self.page.update()

        threading.Thread(target=_worker, name="ClientResumeThread", daemon=True).start()
