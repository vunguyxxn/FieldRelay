"""Mode Launcher screen selecting Command Center (Server) or Field Station (Client)."""

from __future__ import annotations

from typing import Optional

import flet as ft

from ui.theme import (
    BG_CARD,
    BG_DEEP,
    BORDER_SUBTLE,
    COLOR_ACCENT,
    COLOR_NORMAL,
    COLOR_SUCCESS,
    TEXT_MUTED,
    TEXT_PRIMARY,
    apply_dark_theme,
    build_badge,
    get_local_lan_ip,
)


def build_launcher_view(page: ft.Page, initial_mode: Optional[str] = None) -> None:
    """Render the FieldRelay Mode Launcher or jump directly to server/client mode.

    Uses lazy imports for Server and Client shells so launching in `--mode client`
    never imports `sqlalchemy` or `pymysql`.
    """
    apply_dark_theme(page)

    def _open_server(_: object = None) -> None:
        from ui.server.server_app import CommandCenterView

        page.controls.clear()
        server_ui = CommandCenterView(
            page=page,
            on_back_to_launcher=lambda: build_launcher_view(page, initial_mode=None),
            auto_start=True,
        )
        page.add(server_ui.build())
        page.update()

    def _open_client(_: object = None) -> None:
        from ui.client.client_app import FieldStationView

        page.controls.clear()
        client_ui = FieldStationView(
            page=page,
            on_back_to_launcher=lambda: build_launcher_view(page, initial_mode=None),
        )
        page.add(client_ui.build())
        page.update()

    if initial_mode == "server":
        _open_server()
        return
    if initial_mode == "client":
        _open_client()
        return

    page.controls.clear()
    page.add(
        ft.Container(
            expand=True,
            bgcolor=BG_DEEP,
            alignment=ft.Alignment.CENTER,
            content=ft.Column(
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=24,
                controls=[
                    ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=6,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.CENTER,
                                spacing=10,
                                controls=[
                                    ft.Icon(ft.Icons.CELL_TOWER, color=COLOR_ACCENT, size=34),
                                    ft.Text("FieldRelay", size=32, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                    build_badge("Priority RUDP", COLOR_NORMAL),
                                ],
                            ),
                            ft.Text(
                                f"Cross-Platform Field Data Relay (Pure UDP SOCK_DGRAM) • Local LAN IP: {get_local_lan_ip()}",
                                size=13,
                                color=TEXT_MUTED,
                            ),
                        ],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.CENTER,
                        spacing=20,
                        controls=[
                            _mode_card(
                                title="Command Center (Server)",
                                subtitle="Receive missions over Priority RUDP, verify SHA-256, "
                                "inspect Fast Thumbnails, MySQL 7-table storage & Chaos Lab.",
                                icon=ft.Icons.DNS,
                                accent=COLOR_SUCCESS,
                                button_label="Launch Command Center",
                                on_click=_open_server,
                            ),
                            _mode_card(
                                title="Field Station (Client)",
                                subtitle="Discover Command Center on LAN, capture Webcam/Files, "
                                "encrypt AES-256-GCM & transmit without local MySQL.",
                                icon=ft.Icons.LAPTOP_MAC,
                                accent=COLOR_ACCENT,
                                button_label="Launch Field Station",
                                on_click=_open_client,
                            ),
                        ],
                    ),
                ],
            ),
        )
    )
    page.update()


def _mode_card(
    *,
    title: str,
    subtitle: str,
    icon: object,
    accent: str,
    button_label: str,
    on_click: object,
) -> ft.Container:
    return ft.Container(
        width=360,
        bgcolor=BG_CARD,
        border=ft.Border.all(1, BORDER_SUBTLE),
        border_radius=14,
        padding=24,
        content=ft.Column(
            spacing=14,
            controls=[
                ft.Icon(icon, size=40, color=accent),
                ft.Text(title, size=18, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                ft.Text(subtitle, size=13, color=TEXT_MUTED),
                ft.Button(
                    button_label,
                    icon=ft.Icons.ARROW_FORWARD,
                    bgcolor=accent,
                    color=TEXT_PRIMARY,
                    on_click=on_click,
                ),
            ],
        ),
    )
