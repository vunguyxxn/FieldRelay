"""100% Offline Incident Map plotting Mission coordinates by Priority."""

from __future__ import annotations

from typing import Any, Optional

import flet as ft

from services.server_service import CommandCenterService
from ui.theme import (
    BG_CARD,
    BG_DEEP,
    BG_SURFACE,
    BORDER_SUBTLE,
    COLOR_ACCENT,
    COLOR_CRITICAL,
    COLOR_HIGH,
    COLOR_LOW,
    COLOR_NORMAL,
    TEXT_MUTED,
    TEXT_PRIMARY,
    build_badge,
    priority_color,
    status_color,
)

MAP_WIDTH: float = 720.0
MAP_HEIGHT: float = 440.0
MAP_PAD: float = 36.0


class MapView:
    """Offline coordinate grid map for visualizing Mission incidents."""

    def __init__(
        self,
        service: CommandCenterService,
        page: Optional[ft.Page] = None,
    ) -> None:
        self.service = service
        self.page = page
        self.selected_code: Optional[str] = None
        self._stack = ft.Stack(width=MAP_WIDTH, height=MAP_HEIGHT)
        self._detail_panel = ft.Column(
            spacing=8,
            controls=[ft.Text("Click an incident marker on the map to inspect.", color=TEXT_MUTED)],
        )

        self.root = ft.Column(
            expand=True,
            spacing=14,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Column(
                            spacing=2,
                            controls=[
                                ft.Text("Offline Incident Map", size=20, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                ft.Text("100% offline coordinate grid (works without internet on LAN)", size=12, color=TEXT_MUTED),
                            ],
                        ),
                        ft.Row(
                            spacing=8,
                            controls=[
                                build_badge("CRITICAL", COLOR_CRITICAL),
                                build_badge("HIGH", COLOR_HIGH),
                                build_badge("NORMAL", COLOR_NORMAL),
                                build_badge("LOW", COLOR_LOW),
                            ],
                        ),
                    ],
                ),
                ft.Row(
                    spacing=14,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                    controls=[
                        ft.Container(
                            width=MAP_WIDTH,
                            height=MAP_HEIGHT,
                            bgcolor=BG_DEEP,
                            border=ft.Border.all(1, BORDER_SUBTLE),
                            border_radius=12,
                            content=self._stack,
                        ),
                        ft.Container(
                            expand=True,
                            bgcolor=BG_CARD,
                            border=ft.Border.all(1, BORDER_SUBTLE),
                            border_radius=12,
                            padding=16,
                            content=self._detail_panel,
                        ),
                    ],
                ),
            ],
        )

    def build(self) -> ft.Control:
        return self.root

    def _select_marker(self, mission: dict[str, Any]) -> None:
        self.selected_code = mission["mission_code"]
        self._detail_panel.controls = [
            ft.Text(mission["mission_code"], size=13, weight=ft.FontWeight.BOLD, color=COLOR_ACCENT),
            ft.Text(mission["title"], size=16, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
            ft.Row(
                spacing=6,
                controls=[
                    build_badge(mission["priority"], priority_color(mission["priority"])),
                    build_badge(mission["status"], status_color(mission["status"])),
                ],
            ),
            ft.Text(f"Location: {mission.get('location') or 'N/A'}", size=12, color=TEXT_MUTED),
            ft.Text(
                f"Coordinates: ({mission['latitude']:.6f}, {mission['longitude']:.6f})",
                size=12,
                color=TEXT_PRIMARY,
            ),
            ft.Text(mission.get("description") or "", size=12, color=TEXT_MUTED),
        ]
        if self.page is not None:
            self.page.update()

    def refresh(self, update_ui: bool = True) -> None:
        """Plot all missions with valid (latitude, longitude) onto the offline grid."""
        missions = [
            m
            for m in self.service.list_missions(limit=150)
            if m.get("latitude") is not None and m.get("longitude") is not None
        ]

        controls: list[ft.Control] = []
        # Grid lines (4x4)
        for i in range(1, 4):
            controls.append(
                ft.Container(
                    left=0,
                    top=i * (MAP_HEIGHT / 4),
                    width=MAP_WIDTH,
                    height=1,
                    bgcolor=BG_SURFACE,
                )
            )
            controls.append(
                ft.Container(
                    left=i * (MAP_WIDTH / 4),
                    top=0,
                    width=1,
                    height=MAP_HEIGHT,
                    bgcolor=BG_SURFACE,
                )
            )

        if not missions:
            controls.append(
                ft.Container(
                    left=MAP_WIDTH / 2 - 140,
                    top=MAP_HEIGHT / 2 - 12,
                    content=ft.Text("No missions with GPS coordinates yet.", color=TEXT_MUTED, size=13),
                )
            )
        else:
            lats = [float(m["latitude"]) for m in missions]
            lons = [float(m["longitude"]) for m in missions]
            min_lat, max_lat = min(lats), max(lats)
            min_lon, max_lon = min(lons), max(lons)
            span_lat = max(0.01, max_lat - min_lat)
            span_lon = max(0.01, max_lon - min_lon)

            usable_w = MAP_WIDTH - 2 * MAP_PAD
            usable_h = MAP_HEIGHT - 2 * MAP_PAD

            for m in missions:
                lat = float(m["latitude"])
                lon = float(m["longitude"])
                if max_lon == min_lon:
                    x = MAP_WIDTH / 2
                else:
                    x = MAP_PAD + ((lon - min_lon) / span_lon) * usable_w
                if max_lat == min_lat:
                    y = MAP_HEIGHT / 2
                else:
                    y = MAP_PAD + (1.0 - (lat - min_lat) / span_lat) * usable_h

                color = priority_color(m["priority"])
                controls.append(
                    ft.Container(
                        left=max(8.0, min(MAP_WIDTH - 36.0, x - 12)),
                        top=max(8.0, min(MAP_HEIGHT - 36.0, y - 12)),
                        width=24,
                        height=24,
                        border_radius=12,
                        bgcolor=color,
                        border=ft.Border.all(2, TEXT_PRIMARY),
                        tooltip=f"{m['mission_code']}: {m['title']} ({m['priority']})",
                        on_click=lambda _, mission=m: self._select_marker(mission),
                    )
                )

        self._stack.controls = controls
        if update_ui and self.page is not None:
            self.page.update()
