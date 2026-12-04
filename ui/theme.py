"""Dark Command Center palette, badge builders, and LAN IP helper (Flet 1.1.4)."""

from __future__ import annotations

import socket
from typing import Any

import flet as ft

# Core Dark Command Center Palette
BG_DEEP: str = "#0B1120"
BG_SURFACE: str = "#111827"
BG_CARD: str = "#1E293B"
BORDER_SUBTLE: str = "#334155"
TEXT_PRIMARY: str = "#F8FAFC"
TEXT_MUTED: str = "#94A3B8"

COLOR_CRITICAL: str = "#EF4444"
COLOR_HIGH: str = "#F59E0B"
COLOR_NORMAL: str = "#3B82F6"
COLOR_LOW: str = "#64748B"
COLOR_SUCCESS: str = "#10B981"
COLOR_ACCENT: str = "#38BDF8"

_PRIORITY_COLORS: dict[str, str] = {
    "CRITICAL": COLOR_CRITICAL,
    "HIGH": COLOR_HIGH,
    "NORMAL": COLOR_NORMAL,
    "LOW": COLOR_LOW,
}

_STATUS_COLORS: dict[str, str] = {
    "ONLINE": COLOR_SUCCESS,
    "COMPLETED": COLOR_SUCCESS,
    "APPROVED": COLOR_SUCCESS,
    "VERIFIED": COLOR_SUCCESS,
    "PENDING_REVIEW": COLOR_HIGH,
    "TRANSFERRING": COLOR_ACCENT,
    "RECEIVING": COLOR_ACCENT,
    "DISPATCHED": COLOR_NORMAL,
    "REJECTED": COLOR_CRITICAL,
    "FAILED": COLOR_CRITICAL,
    "HASH_MISMATCH": COLOR_CRITICAL,
    "OFFLINE": COLOR_LOW,
    "PAUSED": COLOR_HIGH,
}


def get_local_lan_ip() -> str:
    """Return the host's primary LAN IPv4 address using a non-sending UDP socket."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        return str(ip) if ip else "127.0.0.1"
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def priority_color(priority: str) -> str:
    return _PRIORITY_COLORS.get(priority.upper(), COLOR_NORMAL)


def status_color(status: str) -> str:
    return _STATUS_COLORS.get(status.upper(), COLOR_LOW)


def build_badge(label: str, color_hex: str) -> ft.Container:
    """Create a compact pill badge with subtle tinted background and crisp border."""
    return ft.Container(
        content=ft.Text(
            label,
            size=11,
            weight=ft.FontWeight.W_600,
            color=TEXT_PRIMARY,
        ),
        bgcolor=color_hex,
        padding=ft.Padding.symmetric(horizontal=8, vertical=3),
        border_radius=6,
    )


def build_kpi_card(
    title: str,
    value_text: ft.Text,
    icon: Any,
    accent_color: str = COLOR_ACCENT,
) -> ft.Container:
    """Build a dark glass-style KPI card for the Command Center Dashboard."""
    return ft.Container(
        expand=True,
        bgcolor=BG_CARD,
        border=ft.Border.all(1, BORDER_SUBTLE),
        border_radius=12,
        padding=16,
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Column(
                    spacing=4,
                    controls=[
                        ft.Text(title, size=12, color=TEXT_MUTED),
                        value_text,
                    ],
                ),
                ft.Container(
                    width=42,
                    height=42,
                    border_radius=10,
                    bgcolor=BG_SURFACE,
                    border=ft.Border.all(1, accent_color),
                    alignment=ft.Alignment.CENTER,
                    content=ft.Icon(icon, color=accent_color, size=20),
                ),
            ],
        ),
    )


def apply_dark_theme(page: ft.Page) -> None:
    """Configure Dark Command Center window sizing and theme."""
    page.title = "FieldRelay — Priority RUDP Command Center"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = BG_DEEP
    page.padding = 0
    page.window.width = 1360
    page.window.height = 820
    page.window.min_width = 1100
    page.window.min_height = 680
