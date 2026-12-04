"""Field Station Client main Flet application shell (4 tabs, Pure UDP, NO MySQL)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

import flet as ft

from core.rudp.constants import Priority
from services.client_service import FieldStationService
from ui.client.composer_view import ComposerView
from ui.client.connect_view import ConnectView
from ui.client.dispatch_view import DispatchView
from ui.client.queue_view import QueueView
from ui.theme import (
    BG_DEEP,
    BG_SURFACE,
    BORDER_SUBTLE,
    COLOR_ACCENT,
    COLOR_CRITICAL,
    COLOR_NORMAL,
    COLOR_SUCCESS,
    TEXT_MUTED,
    TEXT_PRIMARY,
    build_badge,
)


class FieldStationView:
    """Main Dark Field Station UI hosting 4 views and managing FieldStationService."""

    def __init__(
        self,
        *,
        page: Optional[ft.Page] = None,
        service: Optional[FieldStationService] = None,
        on_back_to_launcher: Optional[Callable[[], None]] = None,
    ) -> None:
        self.page = page
        self.service = service if service is not None else FieldStationService()
        self.on_back_to_launcher = on_back_to_launcher

        self.connect_view = ConnectView(
            self.service, page=self.page, on_connected=self._on_station_connected
        )
        self.queue_view = QueueView(self.service, page=self.page)
        self.dispatch_view = DispatchView(self.service, page=self.page)
        self.composer_view = ComposerView(
            self.service,
            page=self.page,
            on_file_queued=self._on_file_queued,
            on_progress=self.queue_view.update_progress,
            on_package_finished=self._on_package_finished,
            on_file_finished=self.queue_view.mark_finished,
        )

        self.service.on_dispatch_received = self._on_incoming_dispatch
        self.service.on_dispatch_file_received = self._on_incoming_dispatch_file

        self._views = [
            self.connect_view,
            self.composer_view,
            self.queue_view,
            self.dispatch_view,
        ]
        self._active_index: int = 0

        self._station_label = ft.Text("Station: Not Connected", size=12, color=TEXT_MUTED)
        self._server_label = ft.Text("Server: -", size=12, color=COLOR_ACCENT)
        self._conn_badge = build_badge("OFFLINE", COLOR_CRITICAL)

        self._content_host = ft.Container(
            expand=True,
            padding=18,
            bgcolor=BG_DEEP,
            content=self.connect_view.build(),
        )

        self._nav_rail = ft.NavigationRail(
            selected_index=0,
            label_type=ft.NavigationRailLabelType.ALL,
            min_width=96,
            bgcolor=BG_SURFACE,
            on_change=self._on_nav_change,
            destinations=[
                ft.NavigationRailDestination(icon=ft.Icons.WIFI, label="Connect"),
                ft.NavigationRailDestination(icon=ft.Icons.ADD_PHOTO_ALTERNATE, label="Composer"),
                ft.NavigationRailDestination(icon=ft.Icons.SWAP_VERT, label="Queue"),
                ft.NavigationRailDestination(icon=ft.Icons.CHAT, label="Dispatch"),
            ],
        )

        top_bar = ft.Container(
            height=58,
            bgcolor=BG_SURFACE,
            border=ft.Border.only(bottom=ft.BorderSide(1, BORDER_SUBTLE)),
            padding=ft.Padding.symmetric(horizontal=16, vertical=8),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(
                        spacing=12,
                        controls=[
                            ft.Icon(ft.Icons.LAPTOP_MAC, color=COLOR_ACCENT, size=24),
                            ft.Text("FieldRelay Field Station", size=17, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                            build_badge("PURE UDP • NO MYSQL", COLOR_NORMAL),
                        ],
                    ),
                    ft.Row(
                        spacing=12,
                        controls=[
                            self._station_label,
                            self._server_label,
                            self._conn_badge,
                        ],
                    ),
                ],
            ),
        )

        sidebar = ft.Container(
            width=104,
            bgcolor=BG_SURFACE,
            border=ft.Border.only(right=ft.BorderSide(1, BORDER_SUBTLE)),
            content=ft.Column(
                expand=True,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(expand=True, content=self._nav_rail),
                    ft.Container(
                        padding=8,
                        content=ft.IconButton(
                            icon=ft.Icons.ARROW_BACK,
                            tooltip="Back to Launcher",
                            icon_color=TEXT_MUTED,
                            on_click=self._on_back_click,
                        ),
                    ),
                ],
            ),
        )

        self.root = ft.Column(
            expand=True,
            spacing=0,
            controls=[
                top_bar,
                ft.Row(
                    expand=True,
                    spacing=0,
                    controls=[sidebar, self._content_host],
                ),
            ],
        )

        if self.page is not None:
            self.page.on_close = self._on_window_close

    def build(self) -> ft.Control:
        return self.root

    def _on_station_connected(self, auth_res: dict[str, Any]) -> None:
        self._station_label.value = f"Station: {self.service.station_code or '-'}"
        self._server_label.value = f"Server: {self.service.server_host}:{self.service.rudp_port}"
        self._conn_badge.bgcolor = COLOR_SUCCESS
        self._conn_badge.content.value = "ONLINE"
        if self.page is not None:
            self.page.update()

    def _on_file_queued(
        self,
        transfer_uid: str,
        file_name: str,
        file_role: str,
        total_chunks: int,
        file_path: Path,
        priority: Priority,
        encrypted: bool,
    ) -> None:
        self.queue_view.register_item(
            transfer_uid=transfer_uid,
            file_name=file_name,
            file_role=file_role,
            total_chunks=total_chunks,
            file_path=file_path,
            priority=priority,
            encrypted=encrypted,
            cancel_event=self.service.get_transfer_context(transfer_uid).get("cancel_event"),
        )

    def _on_package_finished(self, res: dict[str, Any]) -> None:
        code = res.get("mission_code")
        if code:
            self.dispatch_view.set_active_mission(str(code))

    def _on_incoming_dispatch(self, mission_code: str, content: str) -> None:
        self.dispatch_view.append_message(mission_code, "COMMAND_CENTER", content)

    def _on_incoming_dispatch_file(
        self, mission_code: str, file_path: Path, verified: bool, sha256: str
    ) -> None:
        self.dispatch_view.append_dispatch_file(mission_code, file_path, verified, sha256)

    def _on_nav_change(self, e: ft.ControlEvent) -> None:
        idx = int(e.control.selected_index or 0)
        self.select_tab(idx)

    def select_tab(self, index: int) -> None:
        self._active_index = max(0, min(len(self._views) - 1, index))
        self._nav_rail.selected_index = self._active_index
        self._content_host.content = self._views[self._active_index].build()
        if self.page is not None:
            self.page.update()

    def stop(self) -> None:
        self.service.stop()

    def _on_back_click(self, e: ft.ControlEvent) -> None:
        self.stop()
        if self.on_back_to_launcher is not None:
            self.on_back_to_launcher()

    def _on_window_close(self, e: ft.ControlEvent) -> None:
        self.stop()
