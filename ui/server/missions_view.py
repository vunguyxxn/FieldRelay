"""Missions Review view: filters, Fast Thumbnail First preview, SHA-256, and Dispatch Chat."""

from __future__ import annotations

from pathlib import Path
import os
import platform
import subprocess
import threading
from functools import wraps
from typing import Any, Optional

import flet as ft

from config.settings import settings
from services.media import is_image_file
from services.report_service import export_mission_pdf
from services.server_service import CommandCenterService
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
    priority_color,
    status_color,
)


def _serialized(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._render_lock:
            return method(self, *args, **kwargs)
    return wrapped


class MissionsView:
    """Mission queue, Fast Thumbnail -> Original media preview, approval, and 2-way chat."""

    def __init__(
        self,
        service: CommandCenterService,
        page: Optional[ft.Page] = None,
    ) -> None:
        self.service = service
        self.page = page
        self.selected_mission_code: Optional[str] = None
        self._show_original: bool = False
        self._render_lock = threading.RLock()
        self._detail_signature = None
        self._list_signature = None
        self._forms: dict[str, dict[str, Any]] = {}
        self._data_col = ft.Column(spacing=12)
        self._mounted_mission = None

        self._priority_dd = ft.Dropdown(
            label="Priority",
            width=150,
            value="ALL",
            options=[
                ft.dropdown.Option("ALL"),
                ft.dropdown.Option("CRITICAL"),
                ft.dropdown.Option("HIGH"),
                ft.dropdown.Option("NORMAL"),
                ft.dropdown.Option("LOW"),
            ],
            on_select=lambda _: self.refresh(update_ui=True),
        )
        self._status_dd = ft.Dropdown(
            label="Status",
            width=170,
            value="ALL",
            options=[
                ft.dropdown.Option("ALL"),
                ft.dropdown.Option("RECEIVING"),
                ft.dropdown.Option("PENDING_REVIEW"),
                ft.dropdown.Option("APPROVED"),
                ft.dropdown.Option("DISPATCHED"),
                ft.dropdown.Option("REJECTED"),
                ft.dropdown.Option("FAILED"),
            ],
            on_select=lambda _: self.refresh(update_ui=True),
        )
        self._search_field = ft.TextField(
            label="Search code / title / location",
            expand=True,
            dense=True,
            on_change=lambda _: self.refresh(update_ui=True),
        )

        self._mission_list_col = ft.Column(spacing=8, scroll=ft.ScrollMode.AUTO, expand=True)
        self._detail_col = ft.Column(spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)

        self.root = ft.Column(
            expand=True,
            spacing=12,
            controls=[
                ft.Row(
                    spacing=10,
                    controls=[
                        self._priority_dd,
                        self._status_dd,
                        self._search_field,
                        ft.Button(
                            "Refresh",
                            icon=ft.Icons.REFRESH,
                            bgcolor=BG_CARD,
                            color=TEXT_PRIMARY,
                            on_click=lambda _: self.refresh(update_ui=True),
                        ),
                    ],
                ),
                ft.Row(
                    expand=True,
                    spacing=14,
                    controls=[
                        ft.Container(
                            width=360,
                            bgcolor=BG_CARD,
                            border=ft.Border.all(1, BORDER_SUBTLE),
                            border_radius=12,
                            padding=12,
                            content=self._mission_list_col,
                        ),
                        ft.Container(
                            expand=True,
                            bgcolor=BG_CARD,
                            border=ft.Border.all(1, BORDER_SUBTLE),
                            border_radius=12,
                            padding=16,
                            content=self._detail_col,
                        ),
                    ],
                ),
            ],
        )

    def build(self) -> ft.Control:
        return self.root

    @_serialized
    def _select_mission(self, mission_code: str) -> None:
        self.selected_mission_code = mission_code
        if self.selected_mission_code != self._mounted_mission:
            self._show_original = False
        self._render_detail()
        if self.page is not None:
            self.page.update()

    @_serialized
    def _toggle_original(self, show_orig: bool) -> None:
        self._show_original = show_orig
        self._render_detail()
        if self.page is not None:
            self.page.update()

    def _resolve_file_path(self, file_info: dict[str, Any]) -> Optional[Path]:
        stored_rel = str(file_info.get("stored_path", ""))
        if stored_rel:
            sub_candidate = self.service.output_dir / stored_rel
            if sub_candidate.is_file():
                return sub_candidate
        candidate = self.service.output_dir / str(file_info.get("original_name", ""))
        if candidate.is_file():
            return candidate
        if stored_rel:
            stored = Path(stored_rel)
            if stored.is_file():
                return stored
        return None

    @_serialized
    def _render_detail(self) -> None:
        detail_controls: list[ft.Control] = []
        if not self.selected_mission_code:
            detail_controls.append(
                ft.Text("Select a mission from the queue to inspect files, SHA-256, and chat.", color=TEXT_MUTED)
            )
            self._detail_col.controls = detail_controls
            return

        code = self.selected_mission_code
        detail = self.service.get_mission_detail(self.selected_mission_code)
        if detail is None:
            detail_controls.append(ft.Text("Mission not found.", color=COLOR_CRITICAL))
            self._detail_col.controls = detail_controls
            return

        signature = (code, self._show_original, repr(detail))
        if signature == self._detail_signature:
            return
        self._detail_signature = signature
        form = self._forms.setdefault(code, {})

        # Header
        detail_controls.append(
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Column(
                        spacing=2,
                        controls=[
                            ft.Text(detail["title"], size=18, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                            ft.Text(
                                f"{detail['mission_code']} • {detail['category']} • {detail.get('location') or 'N/A'}",
                                size=12,
                                color=TEXT_MUTED,
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=6,
                        controls=[
                            build_badge(detail["priority"], priority_color(detail["priority"])),
                            build_badge(detail["status"], status_color(detail["status"])),
                        ],
                    ),
                ],
            )
        )

        if detail.get("description"):
            detail_controls.append(
                ft.Text(detail["description"], size=13, color=TEXT_PRIMARY)
            )

        # Media Preview (Fast Thumbnail First -> Original)
        thumbs = [f for f in detail["files"] if f["file_role"] == "THUMBNAIL"]
        originals = [f for f in detail["files"] if f["file_role"] == "ORIGINAL"]
        image_originals = [f for f in originals if is_image_file(Path(f["original_name"]))]

        preview_target = None
        if self._show_original and image_originals:
            preview_target = image_originals[0]
        elif thumbs:
            preview_target = thumbs[0]
        elif image_originals:
            preview_target = image_originals[0]

        if preview_target is not None:
            img_path = self._resolve_file_path(preview_target)
            if img_path is not None:
                detail_controls.append(
                    ft.Container(
                        bgcolor=BG_SURFACE,
                        border=ft.Border.all(1, BORDER_SUBTLE),
                        border_radius=10,
                        padding=10,
                        content=ft.Column(
                            spacing=8,
                            controls=[
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Text(
                                            f"Media Preview ({preview_target['file_role']}: {preview_target['original_name']})",
                                            size=12,
                                            color=COLOR_ACCENT,
                                        ),
                                        ft.Row(
                                            spacing=6,
                                            controls=[
                                                ft.Button(
                                                    "Thumbnail (P0)",
                                                    bgcolor=BG_CARD,
                                                    color=TEXT_PRIMARY,
                                                    on_click=lambda _: self._toggle_original(False),
                                                ),
                                                ft.Button(
                                                    "View Original",
                                                    bgcolor=COLOR_NORMAL,
                                                    color=TEXT_PRIMARY,
                                                    on_click=lambda _: self._toggle_original(True),
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                                ft.Image(
                                    src=str(img_path),
                                    height=220,
                                    fit=ft.BoxFit.CONTAIN,
                                ),
                            ],
                        ),
                    )
                )

        # Files & RUDP Metrics + SHA-256 Verified badges
        file_cards: list[ft.Control] = []
        for f in detail["files"]:
            ts_list = f.get("transfer_sessions", [])
            ts = ts_list[0] if ts_list else {}
            sha_badge = (
                build_badge("SHA-256 VERIFIED", COLOR_SUCCESS)
                if f["is_verified"]
                else build_badge("UNVERIFIED", COLOR_CRITICAL)
            )
            resolved_path = self._resolve_file_path(f)

            def _open_file(_: Any, p: Optional[Path] = resolved_path) -> None:
                if p is None or not p.exists():
                    return
                try:
                    sys_name = platform.system()
                    if sys_name == "Windows":
                        os.startfile(str(p))  # type: ignore[attr-defined]
                    elif sys_name == "Darwin":
                        subprocess.Popen(["open", str(p)])
                    else:
                        subprocess.Popen(["xdg-open", str(p)])
                except OSError:
                    pass

            file_cards.append(
                ft.Container(
                    bgcolor=BG_SURFACE,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=8,
                    padding=10,
                    content=ft.Column(
                        spacing=4,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        f"[{f['file_role']}] {f['original_name']} ({f['file_size']} B)",
                                        size=12,
                                        weight=ft.FontWeight.W_600,
                                        color=TEXT_PRIMARY,
                                    ),
                                    ft.Row(
                                        spacing=6,
                                        controls=[
                                            ft.Button(
                                                "Open / Play",
                                                icon=ft.Icons.PLAY_CIRCLE_OUTLINE,
                                                bgcolor=BG_CARD,
                                                color=TEXT_PRIMARY,
                                                on_click=_open_file,
                                            ),
                                            sha_badge,
                                        ],
                                    ),
                                ],
                            ),
                            ft.Text(
                                f"Sent: {ts.get('packets_sent', 0)} | Retx: {ts.get('packets_retransmitted', 0)} | "
                                f"OOO: {ts.get('packets_out_of_order', 0)} | Corrupt: {ts.get('packets_corrupted', 0)} | "
                                f"RTT: {ts.get('avg_rtt_ms', 0.0):.1f}ms | Speed: {ts.get('avg_speed_kbps', 0.0):.1f} KB/s",
                                size=11,
                                color=TEXT_MUTED,
                            ),
                        ],
                    ),
                )
            )
        if file_cards:
            detail_controls.append(
                ft.Text("Attached Files & RUDP Integrity", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY)
            )
            detail_controls.extend(file_cards)

        # Commander Review Actions
        data_controls = detail_controls
        detail_controls = []
        note_field = form.setdefault("note", ft.TextField(
            label="Command Note", value=detail.get("command_note") or "",
            expand=True, dense=True,
        ))

        def _do_status(new_status: str) -> None:
            if self.selected_mission_code:
                self.service.update_mission_status(
                    code,
                    new_status,
                    command_note=note_field.value,
                    actor_user_id=1,
                )
                self.refresh(update_ui=True)

        export_status = form.setdefault("export_status", ft.Text("", size=11, color=COLOR_ACCENT))

        def _do_export_pdf(_: Any) -> None:
            if not code:
                return
            export_status.value = "Exporting PDF..."
            export_status.color = COLOR_ACCENT
            if self.page is not None:
                self.page.update()

            def _worker() -> None:
                try:
                    pdf_path = export_mission_pdf(
                        mission_code=code,
                        output_dir=settings.exports_dir,
                        uploads_dir=self.service.output_dir,
                        exported_by_user_id=1,
                    )
                    export_status.value = f"Exported PDF: {pdf_path}"
                    export_status.color = COLOR_SUCCESS
                except Exception as exc:
                    export_status.value = f"Export PDF error: {exc}"
                    export_status.color = COLOR_CRITICAL
                if self.page is not None:
                    self.page.update()

            threading.Thread(target=_worker, daemon=True).start()

        detail_controls.append(
            ft.Container(
                bgcolor=BG_SURFACE,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=10,
                padding=10,
                content=ft.Column(
                    spacing=8,
                    controls=[
                        ft.Text("Commander Decision & Reporting", size=13, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                        note_field,
                        ft.Row(
                            spacing=8,
                            wrap=True,
                            controls=[
                                ft.Button(
                                    "APPROVE",
                                    icon=ft.Icons.CHECK,
                                    bgcolor=COLOR_SUCCESS,
                                    color=TEXT_PRIMARY,
                                    on_click=lambda _: _do_status("APPROVED"),
                                ),
                                ft.Button(
                                    "DISPATCHED",
                                    icon=ft.Icons.SEND,
                                    bgcolor=COLOR_NORMAL,
                                    color=TEXT_PRIMARY,
                                    on_click=lambda _: _do_status("DISPATCHED"),
                                ),
                                ft.Button(
                                    "REJECT",
                                    icon=ft.Icons.CLOSE,
                                    bgcolor=COLOR_CRITICAL,
                                    color=TEXT_PRIMARY,
                                    on_click=lambda _: _do_status("REJECTED"),
                                ),
                                ft.Button(
                                    "Export PDF",
                                    icon=ft.Icons.PICTURE_AS_PDF,
                                    bgcolor=BG_CARD,
                                    color=TEXT_PRIMARY,
                                    on_click=_do_export_pdf,
                                ),
                            ],
                        ),
                        export_status,
                    ],
                ),
            )
        )

        # Two-Way Dispatch Chat
        chat_controls: list[ft.Control] = []
        for msg in detail["messages"]:
            is_cmd = msg["sender_role"] == "COMMAND_CENTER"
            chat_controls.append(
                ft.Container(
                    bgcolor=BG_CARD if is_cmd else BG_SURFACE,
                    border=ft.Border.all(1, COLOR_NORMAL if is_cmd else BORDER_SUBTLE),
                    border_radius=8,
                    padding=8,
                    content=ft.Column(
                        spacing=2,
                        controls=[
                            ft.Text(
                                f"{msg['sender_role']} • {msg['created_at'][:19]}",
                                size=10,
                                color=COLOR_ACCENT if is_cmd else TEXT_MUTED,
                            ),
                            ft.Text(msg["content"], size=12, color=TEXT_PRIMARY),
                        ],
                    ),
                )
            )
        if not chat_controls:
            chat_controls.append(ft.Text("No dispatch messages yet.", size=12, color=TEXT_MUTED))

        chat_input = form.setdefault("chat", ft.TextField(label="Send command dispatch to Field Station...", expand=True, dense=True))
        dispatch_file_field = form.setdefault("path", ft.TextField(label="Dispatch file path (Server → Client)", expand=True, dense=True))
        dispatch_file_status = form.setdefault("dispatch_status", ft.Text("", size=11, color=COLOR_ACCENT))
        history = form.setdefault("history", ft.Column(spacing=6))
        history.controls = chat_controls

        def _send_chat(_: Any) -> None:
            txt = (chat_input.value or "").strip()
            if txt and self.selected_mission_code:
                self.service.send_dispatch(
                    mission_code=code,
                    sender_user_id=1,
                    content=txt,
                )
                chat_input.value = ""
                self._render_detail()
                if self.page is not None:
                    self.page.update()

        def _send_dispatch_file(_: Any) -> None:
            raw_path = (dispatch_file_field.value or "").strip()
            if not raw_path or not code:
                dispatch_file_status.value = "Provide a valid file path and select a mission."
                dispatch_file_status.color = COLOR_CRITICAL
                if self.page is not None:
                    self.page.update()
                return
            dispatch_file_status.value = "Sending dispatch file via Pure UDP..."
            dispatch_file_status.color = COLOR_ACCENT
            if self.page is not None:
                self.page.update()

            def _worker() -> None:
                try:
                    m = self.service.send_dispatch_file(
                        mission_code=code,
                        sender_user_id=1,
                        file_path=Path(raw_path),
                    )
                    dispatch_file_status.value = (
                        f"Sent {Path(raw_path).name} ({m.result}, verified={m.verified})"
                    )
                    dispatch_file_status.color = COLOR_SUCCESS if m.verified else COLOR_CRITICAL
                    self._render_detail()
                except Exception as exc:
                    dispatch_file_status.value = f"Dispatch file error: {exc}"
                    dispatch_file_status.color = COLOR_CRITICAL
                if self.page is not None:
                    self.page.update()

            threading.Thread(target=_worker, daemon=True).start()

        detail_controls.append(
            ft.Container(
                bgcolor=BG_SURFACE,
                border=ft.Border.all(1, BORDER_SUBTLE),
                border_radius=10,
                padding=10,
                content=ft.Column(
                    spacing=8,
                    controls=[
                        ft.Text("Two-Way Dispatch Chat & File Push", size=13, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                        history,
                        ft.Row(
                            spacing=8,
                            controls=[
                                chat_input,
                                ft.Button(
                                    "Send",
                                    icon=ft.Icons.SEND,
                                    bgcolor=COLOR_NORMAL,
                                    color=TEXT_PRIMARY,
                                    on_click=_send_chat,
                                ),
                            ],
                        ),
                        ft.Row(
                            spacing=8,
                            controls=[
                                dispatch_file_field,
                                ft.Button(
                                    "Send Dispatch File",
                                    icon=ft.Icons.UPLOAD_FILE,
                                    bgcolor=COLOR_ACCENT,
                                    color=TEXT_PRIMARY,
                                    on_click=_send_dispatch_file,
                                ),
                            ],
                        ),
                        dispatch_file_status,
                    ],
                ),
            )
        )

        if "panels" not in form:
            form["panels"] = detail_controls
        self._data_col.controls = data_controls
        if self._mounted_mission != code:
            self._detail_col.controls = [self._data_col, *form["panels"]]
            self._mounted_mission = code

    @_serialized
    def refresh(self, update_ui: bool = True) -> None:
        """Reload mission list from MySQL applying current filters."""
        prio = None if self._priority_dd.value in (None, "ALL") else str(self._priority_dd.value)
        stat = None if self._status_dd.value in (None, "ALL") else str(self._status_dd.value)
        query = (self._search_field.value or "").strip().lower()

        missions = self.service.list_missions(status=stat, priority=prio, limit=100)
        if query:
            missions = [
                m
                for m in missions
                if query in m["mission_code"].lower()
                or query in m["title"].lower()
                or query in (m.get("location") or "").lower()
            ]

        list_controls: list[ft.Control] = []
        if not missions:
            list_controls.append(
                ft.Text("No missions match current filter.", size=12, color=TEXT_MUTED)
            )
        else:
            for m in missions:
                code = m["mission_code"]
                is_sel = code == self.selected_mission_code
                list_controls.append(
                    ft.Container(
                        bgcolor=BG_SURFACE,
                        border=ft.Border.all(1.5 if is_sel else 1, COLOR_ACCENT if is_sel else BORDER_SUBTLE),
                        border_radius=10,
                        padding=10,
                        on_click=lambda _, mc=code: self._select_mission(mc),
                        content=ft.Column(
                            spacing=4,
                            controls=[
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Text(code, size=12, weight=ft.FontWeight.BOLD, color=COLOR_ACCENT),
                                        build_badge(m["priority"], priority_color(m["priority"])),
                                    ],
                                ),
                                ft.Text(m["title"], size=13, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Text(m.get("location") or "No location", size=11, color=TEXT_MUTED),
                                        build_badge(m["status"], status_color(m["status"])),
                                    ],
                                ),
                            ],
                        ),
                    )
                )

        signature = (self.selected_mission_code, repr(missions))
        if signature != self._list_signature:
            self._mission_list_col.controls = list_controls
            self._list_signature = signature
        self._render_detail()
        if update_ui and self.page is not None:
            self.page.update()
