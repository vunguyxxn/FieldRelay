"""Field Station Connect & Auth view (LAN UDP Broadcast Discovery + Manual IP)."""

from __future__ import annotations

import platform
import threading
from typing import Any, Callable, Optional

import flet as ft

from config.settings import settings
from core.security.crypto import derive_key_from_passphrase
from services.client_service import FieldStationService
from ui.theme import (
    BG_CARD,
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


class ConnectView:
    """LAN Auto-Discovery, Manual IP fallback, and Pure UDP Station Authentication."""

    def __init__(
        self,
        service: FieldStationService,
        page: Optional[ft.Page] = None,
        on_connected: Optional[Callable[[dict[str, Any]], None]] = None,
    ) -> None:
        self.service = service
        self.page = page
        self.on_connected = on_connected

        is_mac = platform.system() == "Darwin"
        default_code = "ST-MAC-01" if is_mac else "ST-WIN-01"
        default_name = "Field Station macOS 01" if is_mac else "Field Station Windows 01"

        self.server_ip_field = ft.TextField(label="Server IP", value="127.0.0.1", width=200, dense=True)
        self.rudp_port_field = ft.TextField(label="RUDP Port", value=str(settings.rudp_port), width=120, dense=True)
        self.ctrl_port_field = ft.TextField(label="Control Port", value=str(settings.rudp_port + 2), width=120, dense=True)
        self.disc_port_field = ft.TextField(label="Discovery Port", value=str(settings.discovery_port), width=120, dense=True)

        self.username_field = ft.TextField(label="Username", value="field01", width=180, dense=True)
        self.password_field = ft.TextField(
            label="Password",
            value="Field@123",
            password=True,
            can_reveal_password=True,
            width=200,
            dense=True,
        )
        self.station_code_field = ft.TextField(label="Station Code", value=default_code, width=160, dense=True)
        self.station_name_field = ft.TextField(label="Station Name", value=default_name, width=220, dense=True)
        self.aes_passphrase_field = ft.TextField(
            label="Optional AES-256-GCM Passphrase",
            password=True,
            can_reveal_password=True,
            width=260,
            dense=True,
        )

        self._status_text = ft.Text("Status: Disconnected", size=13, color=TEXT_MUTED)
        self._status_badge = build_badge("OFFLINE", COLOR_CRITICAL)
        self._discovered_col = ft.Column(spacing=8)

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
                                ft.Text("Connect & Authenticate Station", size=20, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                ft.Text("Pure UDP SOCK_DGRAM — No local MySQL required", size=12, color=TEXT_MUTED),
                            ],
                        ),
                        self._status_badge,
                    ],
                ),
                ft.Container(
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=16,
                    content=ft.Column(
                        spacing=10,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text("1. LAN Auto-Discovery (UDP Broadcast)", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                    ft.Row(
                                        spacing=8,
                                        controls=[
                                            self.disc_port_field,
                                            ft.Button(
                                                "Auto-Discover LAN Servers",
                                                icon=ft.Icons.WIFI_FIND,
                                                bgcolor=COLOR_NORMAL,
                                                color=TEXT_PRIMARY,
                                                on_click=self._on_discover_click,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            self._discovered_col,
                        ],
                    ),
                ),
                ft.Container(
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=16,
                    content=ft.Column(
                        spacing=12,
                        controls=[
                            ft.Text("2. Server Endpoint & Station Credentials", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                            ft.Row(
                                wrap=True,
                                spacing=10,
                                controls=[
                                    self.server_ip_field,
                                    self.rudp_port_field,
                                    self.ctrl_port_field,
                                ],
                            ),
                            ft.Row(
                                wrap=True,
                                spacing=10,
                                controls=[
                                    self.username_field,
                                    self.password_field,
                                    self.station_code_field,
                                    self.station_name_field,
                                ],
                            ),
                            ft.Row(
                                wrap=True,
                                spacing=10,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    self.aes_passphrase_field,
                                    ft.Button(
                                        "Connect & Authenticate",
                                        icon=ft.Icons.LOGIN,
                                        bgcolor=COLOR_SUCCESS,
                                        color=TEXT_PRIMARY,
                                        on_click=self._on_connect_click,
                                    ),
                                    ft.Button(
                                        "Disconnect",
                                        icon=ft.Icons.LOGOUT,
                                        bgcolor=BG_SURFACE,
                                        color=TEXT_PRIMARY,
                                        on_click=self._on_disconnect_click,
                                    ),
                                ],
                            ),
                            self._status_text,
                        ],
                    ),
                ),
            ],
        )

    def build(self) -> ft.Control:
        return self.root

    def _on_discover_click(self, e: ft.ControlEvent) -> None:
        self._discovered_col.controls = [
            ft.Text("Scanning LAN via UDP Broadcast...", size=12, color=COLOR_ACCENT)
        ]
        if self.page is not None:
            self.page.update()

        def _scan() -> None:
            try:
                dport = int(self.disc_port_field.value or settings.discovery_port)
                servers = self.service.discover_lan_servers(discovery_port=dport, timeout=1.2)
                if not servers:
                    self._discovered_col.controls = [
                        ft.Text("No servers responded to UDP Broadcast. Enter IP manually below.", size=12, color=TEXT_MUTED)
                    ]
                else:
                    cards: list[ft.Control] = []
                    for srv in servers:
                        cards.append(
                            ft.Container(
                                bgcolor=BG_SURFACE,
                                border=ft.Border.all(1, COLOR_ACCENT),
                                border_radius=8,
                                padding=10,
                                on_click=lambda _, s=srv: self._select_discovered(s),
                                content=ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Text(
                                            f"{srv.server_name} ({srv.host}) • RUDP:{srv.rudp_port} Ctrl:{srv.control_port}",
                                            size=12,
                                            color=TEXT_PRIMARY,
                                        ),
                                        build_badge("SELECT", COLOR_NORMAL),
                                    ],
                                ),
                            )
                        )
                    self._discovered_col.controls = cards
            except Exception as exc:
                self._discovered_col.controls = [
                    ft.Text(f"Discovery error: {exc}", size=12, color=COLOR_CRITICAL)
                ]
            if self.page is not None:
                self.page.update()

        threading.Thread(target=_scan, daemon=True).start()

    def _select_discovered(self, srv: Any) -> None:
        self.server_ip_field.value = srv.host
        self.rudp_port_field.value = str(srv.rudp_port)
        self.ctrl_port_field.value = str(srv.control_port)
        if self.page is not None:
            self.page.update()

    def _on_connect_click(self, e: ft.ControlEvent) -> None:
        self._status_text.value = "Connecting over Pure UDP..."
        self._status_text.color = COLOR_ACCENT
        if self.page is not None:
            self.page.update()

        def _connect() -> None:
            try:
                passphrase = (self.aes_passphrase_field.value or "").strip()
                if passphrase:
                    self.service.aes_key = derive_key_from_passphrase(
                        passphrase, b"FieldRelaySalt2026"
                    )

                res = self.service.connect_and_authenticate(
                    server_host=(self.server_ip_field.value or "127.0.0.1").strip(),
                    rudp_port=int(self.rudp_port_field.value or settings.rudp_port),
                    control_port=int(self.ctrl_port_field.value or (settings.rudp_port + 2)),
                    username=(self.username_field.value or "").strip(),
                    password=self.password_field.value or "",
                    station_code=(self.station_code_field.value or "ST-WIN-01").strip(),
                    station_name=(self.station_name_field.value or "Field Station").strip(),
                )
                if res.get("ok"):
                    self._status_badge.bgcolor = COLOR_SUCCESS
                    self._status_badge.content.value = "ONLINE"
                    self._status_text.value = (
                        f"Authenticated as {self.username_field.value} (role={res.get('role')}, "
                        f"AES={'ON' if self.service.aes_key else 'OFF'})"
                    )
                    self._status_text.color = COLOR_SUCCESS
                    if self.on_connected is not None:
                        self.on_connected(res)
                else:
                    self._status_badge.bgcolor = COLOR_CRITICAL
                    self._status_badge.content.value = "AUTH FAILED"
                    self._status_text.value = f"Authentication rejected: {res.get('error', 'Unknown error')}"
                    self._status_text.color = COLOR_CRITICAL
            except Exception as exc:
                self._status_badge.bgcolor = COLOR_CRITICAL
                self._status_badge.content.value = "ERROR"
                self._status_text.value = f"Connection failed: {exc}"
                self._status_text.color = COLOR_CRITICAL
            if self.page is not None:
                self.page.update()

        threading.Thread(target=_connect, daemon=True).start()

    def _on_disconnect_click(self, e: ft.ControlEvent) -> None:
        self.service.stop()
        self._status_badge.bgcolor = COLOR_CRITICAL
        self._status_badge.content.value = "OFFLINE"
        self._status_text.value = "Status: Disconnected"
        self._status_text.color = TEXT_MUTED
        if self.page is not None:
            self.page.update()
