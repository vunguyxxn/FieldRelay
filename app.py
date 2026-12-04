"""FieldRelay Desktop Application Entry Point (Windows & macOS)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import flet as ft

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ui.launcher import build_launcher_view  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FieldRelay — Priority RUDP Command Center")
    parser.add_argument(
        "--mode",
        choices=["server", "client"],
        default=None,
        help="Optional startup mode (server or client). Omit to open Mode Launcher.",
    )
    return parser.parse_args(argv)


def main(page: ft.Page, initial_mode: str | None = None) -> None:
    build_launcher_view(page, initial_mode=initial_mode)


if __name__ == "__main__":
    args = parse_args()
    ft.run(lambda page: main(page, initial_mode=args.mode))
