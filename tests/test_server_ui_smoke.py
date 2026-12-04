"""Headless smoke tests for Phase 05 Command Center Server UI (Flet 1.1.4)."""

from __future__ import annotations

import ipaddress
import uuid
from decimal import Decimal
from pathlib import Path

from PIL import Image
from sqlalchemy import delete

import app
import ui.launcher
from database.models import AuditLog, Mission, Station
from database.repositories.mission_repo import MissionRepository
from database.repositories.station_repo import StationRepository
from database.repositories.user_repo import UserRepository
from database.session import get_session
from services.server_service import CommandCenterService
from ui.server.server_app import CommandCenterView
from ui.theme import get_local_lan_ip


def test_get_local_lan_ip_valid_ipv4() -> None:
    """get_local_lan_ip() must return a valid IPv4 address string."""
    ip_str = get_local_lan_ip()
    addr = ipaddress.IPv4Address(ip_str)
    assert addr.version == 4


def test_app_cli_parser_and_launcher_imports() -> None:
    """Verify app.py CLI argument parsing and launcher module import."""
    assert app.parse_args([]).mode is None
    assert app.parse_args(["--mode", "server"]).mode == "server"
    assert app.parse_args(["--mode", "client"]).mode == "client"
    assert callable(ui.launcher.build_launcher_view)


def test_server_ui_all_five_views_and_network_lab_chaos_binding(tmp_path: Path) -> None:
    """Instantiate CommandCenterView headlessly, switch all 5 tabs, and verify ChaosConfig binding."""
    suffix = uuid.uuid4().hex[:6].upper()
    station_code = f"ST-UI-{suffix}"
    mission_code = f"MSN-UI-{suffix}"

    out_dir = tmp_path / "server_uploads"
    out_dir.mkdir(parents=True, exist_ok=True)
    thumb_file = out_dir / f"thumb_{suffix}.jpg"
    Image.new("RGB", (160, 120), (40, 100, 180)).save(thumb_file, format="JPEG")

    svc = CommandCenterService(
        host="127.0.0.1",
        rudp_port=0,
        discovery_port=0,
        control_port=0,
        output_dir=out_dir,
        checkpoint_dir=tmp_path / "checkpoints",
    )

    try:
        ui_shell = CommandCenterView(page=None, service=svc, auto_start=False)
        root_ctrl = ui_shell.build()
        assert root_ctrl is not None

        # Switch across all 5 tabs cleanly when DB has existing or empty state
        for idx in range(5):
            ui_shell.select_tab(idx)

        # Verify NetworkLabView presets & sliders update real ChaosConfig
        lab = ui_shell.network_lab_view
        lab.apply_preset("extreme")
        snap = svc.chaos_config.snapshot()
        assert snap.enabled is True
        assert snap.loss_pct == 25.0
        assert snap.reorder_pct == 30.0
        assert snap.jitter_ms == 80.0
        assert snap.corrupt_pct == 5.0

        lab.loss_slider.value = 12.0
        lab.latency_slider.value = 120.0
        lab._sync_config_from_controls()
        snap2 = svc.chaos_config.snapshot()
        assert snap2.loss_pct == 12.0
        assert snap2.latency_ms == 120.0

        lab.apply_preset("clean")
        assert svc.chaos_config.snapshot().enabled is False

        # Insert real mission with GPS coords, thumbnail file, and message into MySQL
        with get_session() as db:
            user = UserRepository.get_by_username(db, "field01")
            assert user is not None
            station = StationRepository.upsert_station(
                db,
                station_code=station_code,
                station_name="UI Smoke Station",
                os_platform="Windows 11",
                last_ip="127.0.0.1",
                status="ONLINE",
            )
            mission = MissionRepository.create_mission(
                db,
                mission_code=mission_code,
                station_id=station.id,
                user_id=user.id,
                title="UI Smoke Incident",
                category="RESCUE",
                location="District 1",
                latitude=Decimal("10.776900"),
                longitude=Decimal("106.700900"),
                priority="CRITICAL",
                status="PENDING_REVIEW",
                description="Smoke test mission",
            )
            MissionRepository.add_file(
                db,
                mission_id=mission.id,
                original_name=thumb_file.name,
                stored_path=f"server_uploads/{thumb_file.name}",
                file_size=thumb_file.stat().st_size,
                sha256_expected="a" * 64,
                file_role="THUMBNAIL",
                mime_type="image/jpeg",
                total_chunks=1,
            )
            MissionRepository.add_message(
                db,
                mission_id=mission.id,
                sender_user_id=user.id,
                sender_role="FIELD_STATION",
                content="Smoke test chat message",
            )

        # Refresh MissionsView and MapView with real MySQL data
        ui_shell.missions_view.refresh(update_ui=False)
        ui_shell.missions_view._select_mission(mission_code)
        assert len(ui_shell.missions_view._detail_col.controls) > 0

        ui_shell.map_view.refresh(update_ui=False)
        assert len(ui_shell.map_view._stack.controls) >= 7  # 6 grid lines + >=1 marker

        ui_shell.stations_view.refresh(update_ui=False)
        ui_shell.dashboard_view.refresh(update_ui=False)
        ui_shell.stop_server()
    finally:
        with get_session() as db:
            db.execute(delete(Mission).where(Mission.mission_code == mission_code))
            db.execute(delete(AuditLog).where(AuditLog.detail.like(f"%{mission_code}%")))
            db.execute(delete(Station).where(Station.station_code == station_code))
