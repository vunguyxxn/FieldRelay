"""Network Lab view for realtime ChaosConfig control and ChaosStats monitoring."""

from __future__ import annotations

from collections import deque
from typing import Optional

import flet as ft

from services.server_service import CommandCenterService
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
    build_kpi_card,
)


class NetworkLabView:
    """Realtime Network Chaos Simulator controls bound directly to CommandCenterService."""

    def __init__(
        self,
        service: CommandCenterService,
        page: Optional[ft.Page] = None,
    ) -> None:
        self.service = service
        self.page = page

        snap = self.service.chaos_config.snapshot()
        self._enabled_switch = ft.Switch(
            label="Enable Network Chaos Simulator",
            value=snap.enabled,
            active_color=COLOR_CRITICAL,
            on_change=self._on_toggle_change,
        )

        self._loss_val = ft.Text(f"{snap.loss_pct:.0f}%", color=COLOR_CRITICAL, weight=ft.FontWeight.BOLD)
        self._reorder_val = ft.Text(f"{snap.reorder_pct:.0f}%", color=COLOR_HIGH, weight=ft.FontWeight.BOLD)
        self._latency_val = ft.Text(f"{snap.latency_ms:.0f} ms", color=COLOR_NORMAL, weight=ft.FontWeight.BOLD)
        self._jitter_val = ft.Text(f"{snap.jitter_ms:.0f} ms", color=COLOR_ACCENT, weight=ft.FontWeight.BOLD)
        self._corrupt_val = ft.Text(f"{snap.corrupt_pct:.0f}%", color=COLOR_CRITICAL, weight=ft.FontWeight.BOLD)

        self.loss_slider = ft.Slider(
            min=0, max=50, divisions=50, value=snap.loss_pct,
            active_color=COLOR_CRITICAL, on_change=self._on_slider_change,
        )
        self.reorder_slider = ft.Slider(
            min=0, max=50, divisions=50, value=snap.reorder_pct,
            active_color=COLOR_HIGH, on_change=self._on_slider_change,
        )
        self.latency_slider = ft.Slider(
            min=0, max=500, divisions=50, value=snap.latency_ms,
            active_color=COLOR_NORMAL, on_change=self._on_slider_change,
        )
        self.jitter_slider = ft.Slider(
            min=0, max=500, divisions=50, value=snap.jitter_ms,
            active_color=COLOR_ACCENT, on_change=self._on_slider_change,
        )
        self.corrupt_slider = ft.Slider(
            min=0, max=20, divisions=20, value=snap.corrupt_pct,
            active_color=COLOR_CRITICAL, on_change=self._on_slider_change,
        )

        self._stat_total = ft.Text("0", size=22, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY)
        self._stat_dropped = ft.Text("0", size=22, weight=ft.FontWeight.BOLD, color=COLOR_CRITICAL)
        self._stat_reordered = ft.Text("0", size=22, weight=ft.FontWeight.BOLD, color=COLOR_HIGH)
        self._stat_corrupted = ft.Text("0", size=22, weight=ft.FontWeight.BOLD, color=COLOR_CRITICAL)
        self._stat_delayed = ft.Text("0", size=22, weight=ft.FontWeight.BOLD, color=COLOR_ACCENT)

        self._history: deque[tuple[int, int, int]] = deque(maxlen=24)
        self._prev_snapshot: dict[str, int] = self.service.chaos_stats.snapshot()
        self._chart_row = ft.Row(
            spacing=4,
            height=110,
            vertical_alignment=ft.CrossAxisAlignment.END,
        )

        self.root = ft.Column(
            expand=True,
            spacing=16,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Column(
                            spacing=2,
                            controls=[
                                ft.Text("Network Lab — Chaos Simulator", size=20, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                ft.Text("Realtime UDP impairment injection (no Admin/Root required)", size=12, color=TEXT_MUTED),
                            ],
                        ),
                        self._enabled_switch,
                    ],
                ),
                ft.Row(
                    spacing=10,
                    controls=[
                        ft.Button(
                            "Preset: Clean (0%)",
                            icon=ft.Icons.CHECK_CIRCLE,
                            bgcolor=COLOR_SUCCESS,
                            color=TEXT_PRIMARY,
                            on_click=lambda _: self.apply_preset("clean"),
                        ),
                        ft.Button(
                            "Preset: Weak Wi-Fi (10/15/30)",
                            icon=ft.Icons.WIFI_TETHERING_ERROR,
                            bgcolor=COLOR_HIGH,
                            color=TEXT_PRIMARY,
                            on_click=lambda _: self.apply_preset("weak"),
                        ),
                        ft.Button(
                            "Preset: Extreme (25/30/80/5)",
                            icon=ft.Icons.WARNING_AMBER,
                            bgcolor=COLOR_CRITICAL,
                            color=TEXT_PRIMARY,
                            on_click=lambda _: self.apply_preset("extreme"),
                        ),
                        ft.Button(
                            "Reset Stats",
                            icon=ft.Icons.REFRESH,
                            bgcolor=BG_SURFACE,
                            color=TEXT_PRIMARY,
                            on_click=self._on_reset_stats,
                        ),
                    ],
                ),
                ft.Container(
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=18,
                    content=ft.Column(
                        spacing=12,
                        controls=[
                            self._slider_row("Packet Loss (0–50%)", self.loss_slider, self._loss_val),
                            self._slider_row("Out-of-Order / Reorder (0–50%)", self.reorder_slider, self._reorder_val),
                            self._slider_row("Base Latency (0–500 ms)", self.latency_slider, self._latency_val),
                            self._slider_row("Jitter (0–500 ms)", self.jitter_slider, self._jitter_val),
                            self._slider_row("Bit Corruption (0–20%)", self.corrupt_slider, self._corrupt_val),
                        ],
                    ),
                ),
                ft.Text("Live Chaos Packet Counters", size=15, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                ft.Row(
                    spacing=12,
                    controls=[
                        build_kpi_card("Total Packets", self._stat_total, ft.Icons.ALL_INCLUSIVE, COLOR_NORMAL),
                        build_kpi_card("Dropped", self._stat_dropped, ft.Icons.DELETE_FOREVER, COLOR_CRITICAL),
                        build_kpi_card("Reordered", self._stat_reordered, ft.Icons.SHUFFLE, COLOR_HIGH),
                        build_kpi_card("Corrupted", self._stat_corrupted, ft.Icons.BUG_REPORT, COLOR_CRITICAL),
                        build_kpi_card("Delayed", self._stat_delayed, ft.Icons.TIMER, COLOR_ACCENT),
                    ],
                ),
                ft.Container(
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=16,
                    content=ft.Column(
                        spacing=8,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        "Live Telemetry Chart (Last 24 Ticks)",
                                        size=14,
                                        weight=ft.FontWeight.W_600,
                                        color=TEXT_PRIMARY,
                                    ),
                                    ft.Row(
                                        spacing=12,
                                        controls=[
                                            ft.Text("■ Throughput/Pkts", size=11, color=COLOR_ACCENT),
                                            ft.Text("■ Reordered", size=11, color=COLOR_HIGH),
                                            ft.Text("■ Dropped/Corrupt", size=11, color=COLOR_CRITICAL),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Container(
                                bgcolor=BG_SURFACE,
                                border=ft.Border.all(1, BORDER_SUBTLE),
                                border_radius=8,
                                padding=10,
                                content=self._chart_row,
                            ),
                        ],
                    ),
                ),
            ],
        )

    @staticmethod
    def _slider_row(label: str, slider: ft.Slider, val_text: ft.Text) -> ft.Column:
        return ft.Column(
            spacing=2,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text(label, size=13, color=TEXT_PRIMARY),
                        val_text,
                    ],
                ),
                slider,
            ],
        )

    def build(self) -> ft.Control:
        return self.root

    def _sync_config_from_controls(self) -> None:
        self.service.chaos_config.update(
            enabled=bool(self._enabled_switch.value),
            loss_pct=float(self.loss_slider.value or 0.0),
            reorder_pct=float(self.reorder_slider.value or 0.0),
            latency_ms=float(self.latency_slider.value or 0.0),
            jitter_ms=float(self.jitter_slider.value or 0.0),
            corrupt_pct=float(self.corrupt_slider.value or 0.0),
        )
        self._update_labels()

    def _update_labels(self) -> None:
        snap = self.service.chaos_config.snapshot()
        self._loss_val.value = f"{snap.loss_pct:.0f}%"
        self._reorder_val.value = f"{snap.reorder_pct:.0f}%"
        self._latency_val.value = f"{snap.latency_ms:.0f} ms"
        self._jitter_val.value = f"{snap.jitter_ms:.0f} ms"
        self._corrupt_val.value = f"{snap.corrupt_pct:.0f}%"

    def _on_toggle_change(self, e: ft.ControlEvent) -> None:
        self._sync_config_from_controls()
        if self.page is not None:
            self.page.update()

    def _on_slider_change(self, e: ft.ControlEvent) -> None:
        self._sync_config_from_controls()
        if self.page is not None:
            self.page.update()

    def apply_preset(self, preset_name: str) -> None:
        """Apply a predefined chaos profile and update ChaosConfig immediately."""
        presets = {
            "clean": (False, 0.0, 0.0, 0.0, 0.0, 0.0),
            "weak": (True, 10.0, 15.0, 0.0, 30.0, 0.0),
            "extreme": (True, 25.0, 30.0, 0.0, 80.0, 5.0),
        }
        enabled, loss, reorder, latency, jitter, corrupt = presets[preset_name]
        self._enabled_switch.value = enabled
        self.loss_slider.value = loss
        self.reorder_slider.value = reorder
        self.latency_slider.value = latency
        self.jitter_slider.value = jitter
        self.corrupt_slider.value = corrupt
        self._sync_config_from_controls()
        if self.page is not None:
            self.page.update()

    def _on_reset_stats(self, e: ft.ControlEvent) -> None:
        self.service.chaos_stats.reset()
        self._history.clear()
        self._prev_snapshot = self.service.chaos_stats.snapshot()
        self.refresh(update_ui=True)

    def _render_chart(self) -> None:
        bars: list[ft.Control] = []
        max_val = max((max(p, r, d) for p, r, d in self._history), default=1)
        max_val = max(1, max_val)
        for pkts, reord, drop_corr in self._history:
            h_pkt = max(4.0, (pkts / max_val) * 90.0) if pkts > 0 else 4.0
            h_reord = max(2.0, (reord / max_val) * 90.0) if reord > 0 else 2.0
            h_drop = max(2.0, (drop_corr / max_val) * 90.0) if drop_corr > 0 else 2.0
            bars.append(
                ft.Row(
                    spacing=1,
                    vertical_alignment=ft.CrossAxisAlignment.END,
                    controls=[
                        ft.Container(width=6, height=h_pkt, bgcolor=COLOR_ACCENT, border_radius=2),
                        ft.Container(width=4, height=h_reord, bgcolor=COLOR_HIGH, border_radius=2),
                        ft.Container(width=4, height=h_drop, bgcolor=COLOR_CRITICAL, border_radius=2),
                    ],
                )
            )
        if not bars:
            bars.append(ft.Text("Waiting for packet telemetry...", size=11, color=TEXT_MUTED))
        self._chart_row.controls = bars

    def refresh(self, update_ui: bool = True) -> None:
        """Refresh live ChaosStats counters and Live Telemetry Chart."""
        s = self.service.chaos_stats.snapshot()
        self._stat_total.value = str(s["total_packets"])
        self._stat_dropped.value = str(s["dropped_packets"])
        self._stat_reordered.value = str(s["reordered_packets"])
        self._stat_corrupted.value = str(s["corrupted_packets"])
        self._stat_delayed.value = str(s["delayed_packets"])

        dp = max(0, s["total_packets"] - self._prev_snapshot.get("total_packets", 0))
        dr = max(0, s["reordered_packets"] - self._prev_snapshot.get("reordered_packets", 0))
        dd = max(
            0,
            (s["dropped_packets"] + s["corrupted_packets"])
            - (
                self._prev_snapshot.get("dropped_packets", 0)
                + self._prev_snapshot.get("corrupted_packets", 0)
            ),
        )
        self._prev_snapshot = s
        self._history.append((dp, dr, dd))
        self._render_chart()

        if update_ui and self.page is not None:
            self.page.update()
