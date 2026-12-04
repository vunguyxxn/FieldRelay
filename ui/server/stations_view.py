"""Field Stations status table and MySQL Audit Logs viewer."""

from __future__ import annotations

from typing import Optional

import flet as ft

from services.server_service import CommandCenterService
from ui.theme import (
    BG_CARD,
    BG_SURFACE,
    BORDER_SUBTLE,
    TEXT_MUTED,
    TEXT_PRIMARY,
    build_badge,
    status_color,
)


class StationsView:
    """Displays registered Field Stations and recent MySQL audit logs."""

    def __init__(
        self,
        service: CommandCenterService,
        page: Optional[ft.Page] = None,
    ) -> None:
        self.service = service
        self.page = page

        self._stations_table = ft.DataTable(
            border=ft.Border.all(1, BORDER_SUBTLE),
            border_radius=10,
            heading_row_color=BG_SURFACE,
            columns=[
                ft.DataColumn(ft.Text("Station Code", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("Name", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("OS Platform", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("Last IP", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("Status", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("Last Seen", color=TEXT_MUTED, size=12)),
            ],
            rows=[],
        )

        self._audit_table = ft.DataTable(
            border=ft.Border.all(1, BORDER_SUBTLE),
            border_radius=10,
            heading_row_color=BG_SURFACE,
            columns=[
                ft.DataColumn(ft.Text("Timestamp", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("Action", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("User ID", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("Station ID", color=TEXT_MUTED, size=12)),
                ft.DataColumn(ft.Text("Detail", color=TEXT_MUTED, size=12)),
            ],
            rows=[],
        )

        self.root = ft.Column(
            expand=True,
            spacing=16,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Text("Field Stations & Audit Logs", size=20, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                ft.Container(
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=16,
                    content=ft.Column(
                        spacing=10,
                        controls=[
                            ft.Text("Registered Field Stations", size=15, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                            ft.Row(scroll=ft.ScrollMode.AUTO, controls=[self._stations_table]),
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
                            ft.Text("Recent Security & System Audit Logs (MySQL)", size=15, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                            ft.Row(scroll=ft.ScrollMode.AUTO, controls=[self._audit_table]),
                        ],
                    ),
                ),
            ],
        )

    def build(self) -> ft.Control:
        return self.root

    def refresh(self, update_ui: bool = True) -> None:
        stations = self.service.list_stations()
        self._stations_table.rows = [
            ft.DataRow(
                cells=[
                    ft.DataCell(ft.Text(s["station_code"], size=12, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY)),
                    ft.DataCell(ft.Text(s["station_name"], size=12, color=TEXT_PRIMARY)),
                    ft.DataCell(ft.Text(s["os_platform"], size=12, color=TEXT_MUTED)),
                    ft.DataCell(ft.Text(s.get("last_ip") or "-", size=12, color=TEXT_MUTED)),
                    ft.DataCell(build_badge(s["status"], status_color(s["status"]))),
                    ft.DataCell(ft.Text((s.get("last_seen_at") or "-")[:19], size=12, color=TEXT_MUTED)),
                ]
            )
            for s in stations
        ]

        audits = self.service.list_audit_logs(limit=30)
        self._audit_table.rows = [
            ft.DataRow(
                cells=[
                    ft.DataCell(ft.Text(a["created_at"][:19], size=12, color=TEXT_MUTED)),
                    ft.DataCell(ft.Text(a["action"], size=12, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY)),
                    ft.DataCell(ft.Text(str(a["user_id"] or "-"), size=12, color=TEXT_MUTED)),
                    ft.DataCell(ft.Text(str(a["station_id"] or "-"), size=12, color=TEXT_MUTED)),
                    ft.DataCell(ft.Text(a.get("detail") or "", size=12, color=TEXT_MUTED)),
                ]
            )
            for a in audits
        ]

        if update_ui and self.page is not None:
            self.page.update()
