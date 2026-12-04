"""Command Center Server main Flet application shell (5 tabs + Top Status Bar)."""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

import flet as ft

from database.session import check_db_connection
from services.server_service import CommandCenterService
from ui.server.dashboard_view import DashboardView
from ui.server.map_view import MapView
from ui.server.missions_view import MissionsView
from ui.server.network_lab_view import NetworkLabView
from ui.server.stations_view import StationsView
from ui.theme import (
    BG_CARD,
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
    get_local_lan_ip,
)


class CommandCenterView:
    """Main Dark Command Center UI hosting 5 views and managing CommandCenterService."""

    def __init__(
        self,
        *,
        page: Optional[ft.Page] = None,
        service: Optional[CommandCenterService] = None,
        on_back_to_launcher: Optional[Callable[[], None]] = None,
        auto_start: bool = False,
    ) -> None:
        self.page = page
        self.service = service if service is not None else CommandCenterService()
        self.on_back_to_launcher = on_back_to_launcher

        self.dashboard_view = DashboardView(self.service, page=self.page)
        self.missions_view = MissionsView(self.service, page=self.page)
        self.map_view = MapView(self.service, page=self.page)
        self.stations_view = StationsView(self.service, page=self.page)
        self.network_lab_view = NetworkLabView(self.service, page=self.page)

        self._views = [
            self.dashboard_view,
            self.missions_view,
            self.map_view,
            self.stations_view,
            self.network_lab_view,
        ]
        self._active_index: int = 0
        self._server_running: bool = False
        self._refresh_running: bool = False
        self._refresh_thread: Optional[threading.Thread] = None
        self._refresh_stop = threading.Event()

        self._lan_ip_text = ft.Text(f"LAN IP: {get_local_lan_ip()}", size=12, weight=ft.FontWeight.W_600, color=COLOR_ACCENT)
        self._ports_text = ft.Text(
            f"UDP {self.service.rudp_port} / {self.service.discovery_port} / {self.service.control_port}",
            size=12,
            color=TEXT_MUTED,
        )
        self._mysql_badge = build_badge("MySQL: CHECKING", COLOR_NORMAL)
        self._server_toggle_btn = ft.Button(
            "Start Server",
            icon=ft.Icons.PLAY_ARROW,
            bgcolor=COLOR_SUCCESS,
            color=TEXT_PRIMARY,
            on_click=self._on_toggle_server,
        )

        self._content_host = ft.Container(
            expand=True,
            padding=18,
            bgcolor=BG_DEEP,
            content=self.dashboard_view.build(),
        )

        self._nav_rail = ft.NavigationRail(
            selected_index=0,
            label_type=ft.NavigationRailLabelType.ALL,
            min_width=96,
            bgcolor=BG_SURFACE,
            on_change=self._on_nav_change,
            destinations=[
                ft.NavigationRailDestination(icon=ft.Icons.DASHBOARD, label="Dashboard"),
                ft.NavigationRailDestination(icon=ft.Icons.ASSIGNMENT, label="Missions"),
                ft.NavigationRailDestination(icon=ft.Icons.MAP, label="Incident Map"),
                ft.NavigationRailDestination(icon=ft.Icons.ROUTER, label="Stations"),
                ft.NavigationRailDestination(icon=ft.Icons.SCIENCE, label="Network Lab"),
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
                            ft.Icon(ft.Icons.CELL_TOWER, color=COLOR_ACCENT, size=24),
                            ft.Text("FieldRelay Command Center", size=17, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                            build_badge("PURE UDP", COLOR_NORMAL),
                        ],
                    ),
                    ft.Row(
                        spacing=12,
                        controls=[
                            self._lan_ip_text,
                            self._ports_text,
                            self._mysql_badge,
                            self._server_toggle_btn,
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

        if auto_start:
            self.start_server()

    def build(self) -> ft.Control:
        self._refresh_mysql_badge()
        self.dashboard_view.refresh(update_ui=False)
        return self.root

    def _refresh_mysql_badge(self) -> None:
        ok = check_db_connection()
        self._mysql_badge.bgcolor = COLOR_SUCCESS if ok else COLOR_CRITICAL
        self._mysql_badge.content.value = "MySQL: OK" if ok else "MySQL: OFFLINE"

    def start_server(self) -> None:
        if not self._server_running:
            self.service.start()
            self._server_running = True
            self._ports_text.value = (
                f"UDP {self.service.rudp_port} / {self.service.discovery_port} / {self.service.control_port}"
            )
            self._server_toggle_btn.content = "Stop Server"
            self._server_toggle_btn.icon = ft.Icons.STOP
            self._server_toggle_btn.bgcolor = COLOR_CRITICAL
            self._start_bg_refresh()
            if self.page is not None:
                self.page.update()

    def stop_server(self) -> None:
        self._refresh_running = False
        self._refresh_stop.set()
        if self._refresh_thread is not None and self._refresh_thread.is_alive():
            self._refresh_thread.join(timeout=2.0)
            self._refresh_thread = None
        if self._server_running:
            self.service.stop()
            self._server_running = False
            self._server_toggle_btn.content = "Start Server"
            self._server_toggle_btn.icon = ft.Icons.PLAY_ARROW
            self._server_toggle_btn.bgcolor = COLOR_SUCCESS
            if self.page is not None:
                self.page.update()

    def _start_bg_refresh(self) -> None:
        if self._refresh_running:
            return
        self._refresh_running = True
        self._refresh_stop = threading.Event()
        self._refresh_thread = threading.Thread(
            target=self._bg_refresh_loop, args=(self._refresh_stop,),
            name="ServerUIRefreshThread", daemon=True
        )
        self._refresh_thread.start()

    def _bg_refresh_loop(self, stop_event: threading.Event) -> None:
        while not stop_event.wait(1.5):
            try:
                self._refresh_mysql_badge()
                self._views[self._active_index].refresh(update_ui=True)
            except Exception:
                pass

    def _on_toggle_server(self, e: ft.ControlEvent) -> None:
        if self._server_running:
            self.stop_server()
        else:
            self.start_server()

    def _on_nav_change(self, e: ft.ControlEvent) -> None:
        idx = int(e.control.selected_index or 0)
        self.select_tab(idx)

    def select_tab(self, index: int) -> None:
        self._active_index = max(0, min(len(self._views) - 1, index))
        self._nav_rail.selected_index = self._active_index
        view = self._views[self._active_index]
        self._content_host.content = view.build()
        view.refresh(update_ui=False)
        if self.page is not None:
            self.page.update()

    def _on_back_click(self, e: ft.ControlEvent) -> None:
        self.stop_server()
        if self.on_back_to_launcher is not None:
            self.on_back_to_launcher()

    def _on_window_close(self, e: ft.ControlEvent) -> None:
        self.stop_server()
