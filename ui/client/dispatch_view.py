"""Field Station Two-Way Dispatch Chat & File Receiver view over Pure UDP."""

from __future__ import annotations

import os
import platform
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import flet as ft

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


class DispatchView:
    """Displays incoming COMMAND_CENTER dispatches/files and sends FIELD_STATION replies."""

    def __init__(
        self,
        service: FieldStationService,
        page: Optional[ft.Page] = None,
    ) -> None:
        self.service = service
        self.page = page

        self.mission_code_field = ft.TextField(label="Active Mission Code", width=240, dense=True)
        self.message_input = ft.TextField(label="Reply to Command Center...", expand=True, dense=True)
        self._messages_col = ft.Column(spacing=8, scroll=ft.ScrollMode.AUTO, expand=True)
        self._files_col = ft.Column(spacing=6)
        self._status_text = ft.Text("", size=12, color=TEXT_MUTED)

        self.root = ft.Column(
            expand=True,
            spacing=14,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Column(
                            spacing=2,
                            controls=[
                                ft.Text("Two-Way Dispatch Chat & Files", size=20, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                ft.Text("Realtime UDP command channel & dispatch files from Command Center", size=12, color=TEXT_MUTED),
                            ],
                        ),
                        self.mission_code_field,
                    ],
                ),
                ft.Container(
                    expand=True,
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=14,
                    content=self._messages_col,
                ),
                ft.Container(
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=12,
                    content=ft.Column(
                        spacing=6,
                        controls=[
                            ft.Text("Received Dispatch Files (Server → Client)", size=13, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                            self._files_col,
                        ],
                    ),
                ),
                ft.Row(
                    spacing=10,
                    controls=[
                        self.message_input,
                        ft.Button(
                            "Send Reply",
                            icon=ft.Icons.SEND,
                            bgcolor=COLOR_NORMAL,
                            color=TEXT_PRIMARY,
                            on_click=self._on_send_click,
                        ),
                    ],
                ),
                self._status_text,
            ],
        )

    def build(self) -> ft.Control:
        return self.root

    def set_active_mission(self, mission_code: str) -> None:
        self.mission_code_field.value = mission_code
        if self.page is not None:
            self.page.update()

    def append_message(self, mission_code: str, sender_role: str, content: str) -> None:
        """Append an incoming or outgoing dispatch message to the chat log."""
        if not (self.mission_code_field.value or "").strip():
            self.mission_code_field.value = mission_code
        is_cmd = sender_role == "COMMAND_CENTER"
        ts = datetime.now().strftime("%H:%M:%S")
        self._messages_col.controls.append(
            ft.Container(
                bgcolor=BG_SURFACE,
                border=ft.Border.all(1, COLOR_ACCENT if is_cmd else BORDER_SUBTLE),
                border_radius=8,
                padding=10,
                content=ft.Column(
                    spacing=2,
                    controls=[
                        ft.Text(
                            f"[{mission_code}] {sender_role} • {ts}",
                            size=11,
                            color=COLOR_ACCENT if is_cmd else TEXT_MUTED,
                        ),
                        ft.Text(content, size=13, color=TEXT_PRIMARY),
                    ],
                ),
            )
        )
        if self.page is not None:
            self.page.update()

    def append_dispatch_file(
        self, mission_code: str, file_path: Path, verified: bool, sha256: str
    ) -> None:
        """Display a dispatch file received from Command Center with an Open File button."""
        target = Path(file_path)

        def _open(_: Any) -> None:
            if not target.exists():
                return
            try:
                sys_name = platform.system()
                if sys_name == "Windows":
                    os.startfile(str(target))  # type: ignore[attr-defined]
                elif sys_name == "Darwin":
                    subprocess.Popen(["open", str(target)])
                else:
                    subprocess.Popen(["xdg-open", str(target)])
            except OSError:
                pass

        badge = (
            build_badge("SHA-256 VERIFIED", COLOR_SUCCESS)
            if verified
            else build_badge("UNVERIFIED", COLOR_CRITICAL)
        )
        self._files_col.controls.append(
            ft.Container(
                bgcolor=BG_SURFACE,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=8,
                padding=8,
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text(
                            f"[{mission_code or 'DISPATCH'}] {target.name}",
                            size=12,
                            color=TEXT_PRIMARY,
                        ),
                        ft.Row(
                            spacing=6,
                            controls=[
                                badge,
                                ft.Button(
                                    "Open File",
                                    icon=ft.Icons.OPEN_IN_NEW,
                                    bgcolor=BG_CARD,
                                    color=TEXT_PRIMARY,
                                    on_click=_open,
                                ),
                            ],
                        ),
                    ],
                ),
            )
        )
        if self.page is not None:
            self.page.update()

    def _on_send_click(self, e: ft.ControlEvent) -> None:
        code = (self.mission_code_field.value or "").strip()
        txt = (self.message_input.value or "").strip()
        if not code or not txt:
            self._status_text.value = "Mission code and message content are required."
            self._status_text.color = COLOR_CRITICAL
            if self.page is not None:
                self.page.update()
            return
        if not self.service.session_token:
            self._status_text.value = "Not authenticated. Connect to Command Center first."
            self._status_text.color = COLOR_CRITICAL
            if self.page is not None:
                self.page.update()
            return

        ok = self.service.send_dispatch_message(code, txt)
        if ok:
            self.append_message(code, "FIELD_STATION", txt)
            self.message_input.value = ""
            self._status_text.value = ""
        else:
            self._status_text.value = "Failed to deliver dispatch message."
            self._status_text.color = COLOR_CRITICAL
        if self.page is not None:
            self.page.update()
