"""Tests for scripts/preflight_check.py in both server and client modes."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from scripts.preflight_check import run_preflight

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_preflight_server_mode_passes() -> None:
    """run_preflight('server') must pass on configured Python 3.12 + MySQL + UDP ports."""
    assert run_preflight("server") == 0


def test_preflight_client_mode_passes_without_mysql() -> None:
    """Running preflight_check.py --mode client in a fresh process must not load MySQL libs."""
    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "preflight_check.py"),
            "--mode",
            "client",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "PREFLIGHT_RESULT=READY" in proc.stdout
    assert "Client No-MySQL Isolation" in proc.stdout
