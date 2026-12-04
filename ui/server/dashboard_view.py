"""Live Dashboard view displaying real MySQL KPIs, recent transfers, and Chaos status."""

from __future__ import annotations

import threading
from typing import Optional

import flet as ft

from config.settings import settings
from services.report_service import export_missions_csv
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
    build_badge,
    build_kpi_card,
    status_color,
)


class DashboardView:
    """Live Command Center Dashboard backed by real MySQL and ChaosStats."""

    def __init__(
        self,
        service: CommandCenterService,
        page: Optional[ft.Page] = None,
    ) -> None:
        self.service = service
        self.page = page

        self._total_missions_txt = ft.Text("0", size=24, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY)
        self._pending_review_txt = ft.Text("0", size=24, weight=ft.FontWeight.BOLD, color=COLOR_HIGH)
        self._online_stations_txt = ft.Text("0", size=24, weight=ft.FontWeight.BOLD, color=COLOR_SUCCESS)
        self._verified_files_txt = ft.Text("0", size=24, weight=ft.FontWeight.BOLD, color=COLOR_ACCENT)
        self._avg_perf_txt = ft.Text("0 ms / 0 KB/s", size=18, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY)

        self._chaos_status_text = ft.Text("Chaos Simulator: DISABLED", size=13, color=TEXT_MUTED)
        self._chaos_badge = build_badge("CLEAN", COLOR_SUCCESS)
        self._transfer_rows: list[ft.DataRow] = []

        self._transfers_table = ft.DataTable(
            border=ft.Border.all(1, BORDER_SUBTLE),
            border_radius=10,
            heading_row_color=BG_SURFACE,
            columns=[
                ft.DataColumn(ft.Text("Mission", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("File", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("Role", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("Sent", color=TEXT_MUTED, size=12), numeric=True),
                ft.DataColumn(ft.Text("Retx", color=TEXT_MUTED, size=12), numeric=True),
                ft.DataColumn(ft.Text("OOO", color=TEXT_MUTED, size=12), numeric=True),
                ft.DataColumn(ft.Text("RTT (ms)", color=TEXT_MUTED, size=12), numeric=True),
                ft.DataColumn(ft.Text("Speed (KB/s)", color=TEXT_MUTED, size=12), numeric=True),
                ft.DataColumn(ft.Text("Result", color=TEXT_MUTED, size=12)),
            ],
            rows=self._transfer_rows,
        )

        self._export_csv_status = ft.Text("", size=11, color=COLOR_ACCENT)

        self.root = ft.Column(
            expand=True,
            spacing=16,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text("Live Command Center Overview", size=20, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                        ft.Row(
                            spacing=8,
                            controls=[
                                self._export_csv_status,
                                ft.Button(
                                    "Export CSV",
                                    icon=ft.Icons.DOWNLOAD,
                                    bgcolor=COLOR_NORMAL,
                                    color=TEXT_PRIMARY,
                                    on_click=self._on_export_csv,
                                ),
                            ],
                        ),
                    ],
                ),
                ft.Row(
                    spacing=12,
                    controls=[
                        build_kpi_card("Total Missions", self._total_missions_txt, ft.Icons.FOLDER_SPECIAL, COLOR_NORMAL),
                        build_kpi_card("Pending Review", self._pending_review_txt, ft.Icons.RATE_REVIEW, COLOR_HIGH),
                        build_kpi_card("Online Stations", self._online_stations_txt, ft.Icons.ROUTER, COLOR_SUCCESS),
                        build_kpi_card("Verified Files", self._verified_files_txt, ft.Icons.VERIFIED_USER, COLOR_ACCENT),
                        build_kpi_card("Avg RTT / Speed", self._avg_perf_txt, ft.Icons.SPEED, COLOR_ACCENT),
                    ],
                ),
                ft.Container(
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=14,
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Row(
                                spacing=10,
                                controls=[
                                    ft.Icon(ft.Icons.SCIENCE, color=COLOR_ACCENT, size=20),
                                    self._chaos_status_text,
                                ],
                            ),
                            self._chaos_badge,
                        ],
                    ),
                ),
                ft.Container(
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=16,
                    content=ft.Column(
                        spacing=10,
                        controls=[
                            ft.Text("Recent RUDP Transfer Sessions (MySQL)", size=15, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                            ft.Row(scroll=ft.ScrollMode.AUTO, controls=[self._transfers_table]),
                        ],
                    ),
                ),
            ],
        )

    def build(self) -> ft.Control:
        return self.root

    def _on_export_csv(self, e: ft.ControlEvent) -> None:
        self._export_csv_status.value = "Exporting CSV..."
        self._export_csv_status.color = COLOR_ACCENT
        if self.page is not None:
            self.page.update()

        def _worker() -> None:
            try:
                csv_path = export_missions_csv(
                    output_dir=settings.exports_dir,
                    exported_by_user_id=1,
                )
                self._export_csv_status.value = f"Exported: {csv_path}"
                self._export_csv_status.color = COLOR_SUCCESS
            except Exception as exc:
                self._export_csv_status.value = f"CSV Error: {exc}"
                self._export_csv_status.color = COLOR_CRITICAL
            if self.page is not None:
                self.page.update()

        threading.Thread(target=_worker, daemon=True).start()

    def refresh(self, update_ui: bool = True) -> None:
        """Query live stats from CommandCenterService (MySQL) and ChaosSimulator."""
        missions = self.service.list_missions(limit=50)
        stations = self.service.list_stations()

        total_missions = len(missions)
        pending_count = sum(1 for m in missions if m["status"] == "PENDING_REVIEW")
        online_count = sum(1 for s in stations if s["status"] in ("ONLINE", "TRANSFERRING"))

        verified_files = 0
        rtts: list[float] = []
        speeds: list[float] = []
        new_rows: list[ft.DataRow] = []

        for m in missions[:15]:
            detail = self.service.get_mission_detail(m["mission_code"])
            if detail is None:
                continue
            for f in detail["files"]:
                if f["is_verified"]:
                    verified_files += 1
                for ts in f["transfer_sessions"]:
                    if ts["avg_rtt_ms"] > 0:
                        rtts.append(ts["avg_rtt_ms"])
                    if ts["avg_speed_kbps"] > 0:
                        speeds.append(ts["avg_speed_kbps"])
                    if len(new_rows) < 12:
                        new_rows.append(
                            ft.DataRow(
                                cells=[
                                    ft.DataCell(ft.Text(m["mission_code"], size=12, color=TEXT_PRIMARY)),
                                    ft.DataCell(ft.Text(f["original_name"], size=12, color=TEXT_PRIMARY)),
                                    ft.DataCell(ft.Text(f["file_role"], size=12, color=TEXT_MUTED)),
                                    ft.DataCell(ft.Text(str(ts["packets_sent"]), size=12)),
                                    ft.DataCell(ft.Text(str(ts["packets_retransmitted"]), size=12)),
                                    ft.DataCell(ft.Text(str(ts["packets_out_of_order"]), size=12)),
                                    ft.DataCell(ft.Text(f"{ts['avg_rtt_ms']:.1f}", size=12)),
                                    ft.DataCell(ft.Text(f"{ts['avg_speed_kbps']:.1f}", size=12)),
                                    ft.DataCell(build_badge(ts["result"], status_color(ts["result"]))),
                                ]
                            )
                        )

        avg_rtt = sum(rtts) / len(rtts) if rtts else 0.0
        avg_spd = sum(speeds) / len(speeds) if speeds else 0.0

        self._total_missions_txt.value = str(total_missions)
        self._pending_review_txt.value = str(pending_count)
        self._online_stations_txt.value = str(online_count)
        self._verified_files_txt.value = str(verified_files)
        self._avg_perf_txt.value = f"{avg_rtt:.1f} ms / {avg_spd:.0f} KB/s"
        self._transfers_table.rows = new_rows

        cfg = self.service.chaos_config.snapshot()
        cstats = self.service.chaos_stats.snapshot()
        if cfg.enabled:
            self._chaos_status_text.value = (
                f"Chaos ACTIVE — Loss {cfg.loss_pct:.0f}% | Reorder {cfg.reorder_pct:.0f}% | "
                f"Latency {cfg.latency_ms:.0f}ms | Jitter {cfg.jitter_ms:.0f}ms | Corrupt {cfg.corrupt_pct:.0f}% "
                f"(Dropped: {cstats['dropped_packets']}, Corrupted: {cstats['corrupted_packets']})"
            )
            self._chaos_badge.bgcolor = COLOR_CRITICAL
            self._chaos_badge.content.value = "CHAOS ON"
        else:
            self._chaos_status_text.value = (
                f"Chaos Simulator: DISABLED (Clean LAN) — Total tracked: {cstats['total_packets']}"
            )
            self._chaos_badge.bgcolor = COLOR_SUCCESS
            self._chaos_badge.content.value = "CLEAN"

        if update_ui and self.page is not None:
            self.page.update()
