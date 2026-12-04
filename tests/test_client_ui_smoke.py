"""Headless smoke tests for Phase 06 Field Station Client UI (Flet 1.1.4, No MySQL)."""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

from core.rudp.constants import Priority
from core.rudp.transport import TransferMetrics
from services.client_service import FieldStationService
from ui.client.client_app import FieldStationView


def test_client_ui_imports_never_load_mysql_or_sqlalchemy() -> None:
    """Importing app, ui.launcher, and ui.client.client_app must not load SQLAlchemy/PyMySQL."""
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, app, ui.launcher, ui.client.client_app; "
                "assert 'sqlalchemy' not in sys.modules; "
                "assert 'pymysql' not in sys.modules; "
                "assert 'database' not in sys.modules; "
                "print('SUBPROCESS_NO_MYSQL_OK')"
            ),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "SUBPROCESS_NO_MYSQL_OK" in proc.stdout


def test_client_ui_four_views_composer_queue_and_dispatch(tmp_path: Path) -> None:
    """Instantiate FieldStationView headlessly and exercise all 4 tabs."""
    svc = FieldStationService(heartbeat_interval_sec=60.0)
    try:
        ui = FieldStationView(page=None, service=svc)
        assert ui.build() is not None

        for idx in range(4):
            ui.select_tab(idx)

        # 1. ComposerView: attach/remove files + webcam graceful fallback
        sample_file = tmp_path / "field_photo.jpg"
        sample_file.write_bytes(b"\xff\xd8\xff\xe0test-jpeg")
        assert ui.composer_view.add_file(sample_file) is True
        assert sample_file in ui.composer_view.attached_files

        ok, msg = ui.composer_view.capture_webcam_to_list(camera_index=99)
        assert ok is False
        assert len(msg) > 0

        ui.composer_view.remove_file(sample_file)
        assert sample_file not in ui.composer_view.attached_files

        # 2. QueueView: progress, verified badge, and Client Chaos sliders
        uid = str(uuid.uuid4())
        ui.queue_view.register_item(
            transfer_uid=uid,
            file_name="field_photo.jpg",
            file_role="ORIGINAL",
            total_chunks=10,
            file_path=sample_file,
            priority=Priority.HIGH,
            encrypted=True,
        )
        ui.queue_view.update_progress(uid, 5, 10, 512.0)
        assert ui.queue_view._entries[uid].progress_bar.value == 0.5

        ui.queue_view.mark_finished(
            TransferMetrics(
                transfer_uid=uid,
                file_path=str(sample_file),
                output_path="",
                file_size=1024,
                priority=int(Priority.HIGH),
                packets_sent=10,
                avg_rtt_ms=12.5,
                avg_speed_kbps=600.0,
                verified=True,
                result="COMPLETED",
            )
        )
        assert ui.queue_view._entries[uid].status_badge.content.value == "SHA-256 VERIFIED"

        ui.queue_view.chaos_switch.value = True
        ui.queue_view.loss_slider.value = 15.0
        ui.queue_view._sync_chaos()
        snap = svc.chaos_config.snapshot()
        assert snap.enabled is True
        assert snap.loss_pct == 15.0

        # 3. DispatchView: incoming COMMAND_CENTER dispatch via service callback
        before_count = len(ui.dispatch_view._messages_col.controls)
        assert svc.on_dispatch_received is not None
        svc.on_dispatch_received("MSN-CLIENT-001", "Proceed to extraction zone.")
        assert len(ui.dispatch_view._messages_col.controls) == before_count + 1
    finally:
        ui.stop()
