"""Mission Package Composer view: Files, Webcam Capture, Metadata, Priority & AES."""

from __future__ import annotations

import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

import flet as ft

from services.client_service import FieldStationService
from services.media import capture_webcam_photo, is_image_file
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


class ComposerView:
    """Compose and transmit Mission Packages in a non-blocking background thread."""

    def __init__(
        self,
        service: FieldStationService,
        page: Optional[ft.Page] = None,
        on_package_started: Optional[Callable[[str], None]] = None,
        on_file_queued: Optional[Callable[..., None]] = None,
        on_progress: Optional[Callable[[str, int, int, float], None]] = None,
        on_package_finished: Optional[Callable[[dict[str, Any]], None]] = None,
        on_file_finished: Optional[Callable[[Any], None]] = None,
    ) -> None:
        self.service = service
        self.page = page
        self.on_package_started = on_package_started
        self.on_file_queued = on_file_queued
        self.on_progress = on_progress
        self.on_package_finished = on_package_finished
        self.on_file_finished = on_file_finished

        self.attached_files: list[Path] = []
        self._active_cancel_event: Optional[threading.Event] = None

        self.title_field = ft.TextField(label="Mission Title", value="Field Incident Report", expand=True, dense=True)
        self.category_dd = ft.Dropdown(
            label="Category",
            width=180,
            value="RESCUE",
            options=[
                ft.dropdown.Option("RESCUE"),
                ft.dropdown.Option("SURVEY"),
                ft.dropdown.Option("INFRASTRUCTURE"),
                ft.dropdown.Option("INCIDENT"),
                ft.dropdown.Option("MEDIA"),
            ],
        )
        self.priority_dd = ft.Dropdown(
            label="Priority",
            width=160,
            value="HIGH",
            options=[
                ft.dropdown.Option("CRITICAL"),
                ft.dropdown.Option("HIGH"),
                ft.dropdown.Option("NORMAL"),
                ft.dropdown.Option("LOW"),
            ],
        )
        self.location_field = ft.TextField(label="Location", value="Sector A-01", width=220, dense=True)
        self.lat_field = ft.TextField(label="Latitude", value="10.776889", width=140, dense=True)
        self.lon_field = ft.TextField(label="Longitude", value="106.700806", width=140, dense=True)
        self.desc_field = ft.TextField(label="Description", multiline=True, min_lines=2, max_lines=3)

        self.aes_switch = ft.Switch(label="AES-256-GCM Encryption", value=False, active_color=COLOR_SUCCESS)
        self.thumb_switch = ft.Switch(label="Fast Thumbnail First (P0)", value=True, active_color=COLOR_ACCENT)
        self.compress_switch = ft.Switch(label="Smart Compression (zlib)", value=True, active_color=COLOR_NORMAL)

        self.manual_path_field = ft.TextField(
            label="Add file or folder path (fallback)",
            expand=True,
            dense=True,
        )
        self._files_col = ft.Column(spacing=6)
        self._status_text = ft.Text("Ready to compose mission package.", size=12, color=TEXT_MUTED)

        self._file_picker: Optional[ft.FilePicker] = None
        if self.page is not None:
            try:
                self._file_picker = ft.FilePicker()
                self.page.services.append(self._file_picker)
            except Exception:
                self._file_picker = None

        self.root = ft.Column(
            expand=True,
            spacing=14,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Text("Mission Package Composer", size=20, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                ft.Container(
                    bgcolor=BG_CARD,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=12,
                    padding=16,
                    content=ft.Column(
                        spacing=10,
                        controls=[
                            ft.Text("1. Attachments & Live Webcam", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                            ft.Row(
                                spacing=10,
                                controls=[
                                    ft.Button(
                                        "Pick Files",
                                        icon=ft.Icons.ATTACH_FILE,
                                        bgcolor=COLOR_NORMAL,
                                        color=TEXT_PRIMARY,
                                        on_click=self._on_pick_files_click,
                                    ),
                                    ft.Button(
                                        "Pick Folder",
                                        icon=ft.Icons.FOLDER_OPEN,
                                        bgcolor=BG_SURFACE,
                                        color=TEXT_PRIMARY,
                                        on_click=self._on_pick_folder_click,
                                    ),
                                    ft.Button(
                                        "Capture Webcam Photo",
                                        icon=ft.Icons.CAMERA_ALT,
                                        bgcolor=COLOR_ACCENT,
                                        color=TEXT_PRIMARY,
                                        on_click=self._on_webcam_click,
                                    ),
                                    self.manual_path_field,
                                    ft.Button(
                                        "Add Path",
                                        icon=ft.Icons.ADD,
                                        bgcolor=BG_SURFACE,
                                        color=TEXT_PRIMARY,
                                        on_click=self._on_add_manual_path,
                                    ),
                                ],
                            ),
                            self._files_col,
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
                            ft.Text("2. Mission Metadata & Priority RUDP Options", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                            ft.Row(spacing=10, controls=[self.title_field, self.category_dd, self.priority_dd]),
                            ft.Row(spacing=10, controls=[self.location_field, self.lat_field, self.lon_field]),
                            self.desc_field,
                            ft.Row(spacing=20, controls=[self.aes_switch, self.thumb_switch, self.compress_switch]),
                            ft.Row(
                                spacing=12,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Button(
                                        "Send Mission Package (Priority RUDP)",
                                        icon=ft.Icons.ROCKET_LAUNCH,
                                        bgcolor=COLOR_SUCCESS,
                                        color=TEXT_PRIMARY,
                                        on_click=self._on_send_click,
                                    ),
                                    self._status_text,
                                ],
                            ),
                        ],
                    ),
                ),
            ],
        )

    def build(self) -> ft.Control:
        return self.root

    def add_file(self, path: Path) -> bool:
        """Add an existing file to the attachment list."""
        p = Path(path)
        if not p.is_file():
            self._status_text.value = f"File not found: {p}"
            self._status_text.color = COLOR_CRITICAL
            return False
        if p not in self.attached_files:
            self.attached_files.append(p)
        self._render_files()
        return True

    def add_folder(self, folder_path: Path) -> int:
        """Scan up to 2 levels inside folder_path and attach non-hidden regular files."""
        root = Path(folder_path)
        if not root.is_dir():
            self._status_text.value = f"Folder not found: {root}"
            self._status_text.color = COLOR_CRITICAL
            return 0
        added = 0
        for item in sorted(root.iterdir()):
            if item.name.startswith("."):
                continue
            if item.is_file():
                if self.add_file(item):
                    added += 1
            elif item.is_dir():
                for sub_item in sorted(item.iterdir()):
                    if not sub_item.name.startswith(".") and sub_item.is_file():
                        if self.add_file(sub_item):
                            added += 1
        self._status_text.value = f"Attached {added} file(s) from folder {root.name}."
        self._status_text.color = COLOR_SUCCESS if added > 0 else TEXT_MUTED
        return added

    def remove_file(self, path: Path) -> None:
        """Remove a file from the attachment list."""
        self.attached_files = [f for f in self.attached_files if f != path]
        self._render_files()
        if self.page is not None:
            self.page.update()

    def _render_files(self) -> None:
        self._files_col.controls.clear()
        if not self.attached_files:
            self._files_col.controls.append(
                ft.Text("No files attached yet.", size=12, color=TEXT_MUTED)
            )
            return
        for f in self.attached_files:
            size_kb = f.stat().st_size / 1024.0
            role_tag = "IMAGE (Thumb P0 + Orig)" if is_image_file(f) else "FILE"
            self._files_col.controls.append(
                ft.Container(
                    bgcolor=BG_SURFACE,
                    border=ft.Border.all(1, BORDER_SUBTLE),
                    border_radius=8,
                    padding=8,
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Row(
                                spacing=8,
                                controls=[
                                    build_badge(role_tag, COLOR_ACCENT if is_image_file(f) else COLOR_NORMAL),
                                    ft.Text(f"{f.name} ({size_kb:.1f} KB)", size=12, color=TEXT_PRIMARY),
                                ],
                            ),
                            ft.IconButton(
                                icon=ft.Icons.DELETE_OUTLINE,
                                icon_color=COLOR_CRITICAL,
                                tooltip="Remove",
                                on_click=lambda _, target=f: self.remove_file(target),
                            ),
                        ],
                    ),
                )
            )

    async def _on_pick_files_click(self, e: ft.ControlEvent) -> None:
        if self._file_picker is None:
            self._status_text.value = "Native file picker unavailable; use Add Path."
        else:
            try:
                files = await self._file_picker.pick_files(allow_multiple=True)
                for selected in files or []:
                    if selected.path:
                        self.add_file(Path(selected.path))
                self._status_text.value = f"Attached {len(files)} selected file(s)." if files else "File selection cancelled."
            except Exception as exc:
                self._status_text.value = f"FilePicker unavailable ({exc}); use Add Path."
                self._status_text.color = COLOR_CRITICAL
        if self.page is not None:
            self.page.update()

    async def _on_pick_folder_click(self, e: ft.ControlEvent) -> None:
        if self._file_picker is None:
            self._status_text.value = "Native folder picker unavailable; use Add Path."
        else:
            try:
                directory = await self._file_picker.get_directory_path(dialog_title="Select Folder")
                if directory:
                    self.add_folder(Path(directory))
                else:
                    self._status_text.value = "Folder selection cancelled."
            except Exception as exc:
                self._status_text.value = f"Folder picker unavailable ({exc}); use Add Path."
                self._status_text.color = COLOR_CRITICAL
        if self.page is not None:
            self.page.update()

    def _on_picker_result(self, e: Any) -> None:
        dir_path = getattr(e, "path", None)
        if dir_path and Path(dir_path).is_dir():
            self.add_folder(Path(dir_path))
        files = getattr(e, "files", None) or []
        for f in files:
            if getattr(f, "path", None):
                self.add_file(Path(f.path))
        if self.page is not None:
            self.page.update()

    def _on_add_manual_path(self, e: ft.ControlEvent) -> None:
        raw = (self.manual_path_field.value or "").strip()
        if raw:
            p = Path(raw)
            ok = (self.add_folder(p) > 0) if p.is_dir() else self.add_file(p)
            if ok:
                self.manual_path_field.value = ""
            if self.page is not None:
                self.page.update()

    def capture_webcam_to_list(self, camera_index: int = 0) -> tuple[bool, str]:
        """Attempt webcam capture with graceful fallback and attach photo on success."""
        out_dir = Path(tempfile.gettempdir()) / "fieldrelay_webcam"
        out_path = out_dir / f"cam_{uuid.uuid4().hex[:8]}.jpg"
        ok, msg = capture_webcam_photo(out_path, camera_index=camera_index)
        if ok:
            self.add_file(out_path)
            self._status_text.value = f"Captured webcam photo: {out_path.name}"
            self._status_text.color = COLOR_SUCCESS
        else:
            self._status_text.value = msg
            self._status_text.color = COLOR_CRITICAL
        return ok, msg

    def _on_webcam_click(self, e: ft.ControlEvent) -> None:
        self.capture_webcam_to_list(camera_index=0)
        if self.page is not None:
            self.page.update()

    def _on_send_click(self, e: ft.ControlEvent) -> None:
        if not self.service.session_token:
            self._status_text.value = "Please connect & authenticate in the Connect tab first."
            self._status_text.color = COLOR_CRITICAL
            if self.page is not None:
                self.page.update()
            return
        if not self.attached_files:
            self._status_text.value = "Please attach at least one file."
            self._status_text.color = COLOR_CRITICAL
            if self.page is not None:
                self.page.update()
            return

        files_copy = list(self.attached_files)
        title = (self.title_field.value or "Field Mission").strip()
        category = str(self.category_dd.value or "INCIDENT")
        priority = str(self.priority_dd.value or "NORMAL")
        location = (self.location_field.value or "").strip() or None
        desc = (self.desc_field.value or "").strip() or None
        encrypted = bool(self.aes_switch.value)
        fast_thumb = bool(self.thumb_switch.value)
        auto_compress = bool(self.compress_switch.value)

        try:
            lat = float(self.lat_field.value) if (self.lat_field.value or "").strip() else None
            lon = float(self.lon_field.value) if (self.lon_field.value or "").strip() else None
        except ValueError:
            self._status_text.value = "Invalid latitude or longitude format."
            self._status_text.color = COLOR_CRITICAL
            if self.page is not None:
                self.page.update()
            return

        cancel_ev = threading.Event()
        self._active_cancel_event = cancel_ev
        self._status_text.value = "Transmitting Mission Package over Priority RUDP..."
        self._status_text.color = COLOR_ACCENT
        if self.on_package_started is not None:
            self.on_package_started(title)
        if self.page is not None:
            self.page.update()

        def _worker() -> None:
            try:
                res = self.service.send_mission_package(
                    files=files_copy,
                    title=title,
                    category=category,
                    location=location,
                    latitude=lat,
                    longitude=lon,
                    priority=priority,
                    description=desc,
                    encrypted=encrypted,
                    fast_thumbnail_first=fast_thumb,
                    auto_compress=auto_compress,
                    on_progress=self.on_progress,
                    cancel_event=cancel_ev,
                    on_file_queued=self.on_file_queued,
                    on_file_finished=self.on_file_finished,
                )
                if res.get("all_verified"):
                    self._status_text.value = f"Mission {res['mission_code']} sent & SHA-256 VERIFIED!"
                    self._status_text.color = COLOR_SUCCESS
                else:
                    self._status_text.value = f"Mission {res['mission_code']} finished (paused or unverified)."
                    self._status_text.color = COLOR_CRITICAL
                if self.on_package_finished is not None:
                    self.on_package_finished(res)
            except Exception as exc:
                self._status_text.value = f"Transfer error: {exc}"
                self._status_text.color = COLOR_CRITICAL
            if self.page is not None:
                self.page.update()

        threading.Thread(target=_worker, name="ClientSendMissionThread", daemon=True).start()
