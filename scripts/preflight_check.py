"""Cross-OS pre-demo readiness check for FieldRelay (Windows & macOS)."""

from __future__ import annotations

import argparse
import importlib
import socket
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import settings  # noqa: E402
from ui.theme import get_local_lan_ip  # noqa: E402

EXPECTED_TABLES = {
    "users",
    "stations",
    "missions",
    "mission_files",
    "transfer_sessions",
    "mission_messages",
    "audit_logs",
}
EXPECTED_SEED_USERS = {"admin", "commander", "field01"}


def _check_python_version() -> tuple[str, str]:
    ver = sys.version_info
    ver_str = f"{ver.major}.{ver.minor}.{ver.micro}"
    if (ver.major, ver.minor) in ((3, 11), (3, 12)):
        return "PASS", f"Python {ver_str}"
    if (ver.major, ver.minor) >= (3, 14):
        return "WARN", f"Python {ver_str} (3.11 or 3.12 recommended)"
    if (ver.major, ver.minor) >= (3, 10):
        return "PASS", f"Python {ver_str}"
    return "FAIL", f"Python {ver_str} (< 3.10 unsupported)"


def _check_imports(modules: list[str]) -> tuple[str, str]:
    missing: list[str] = []
    for mod in modules:
        try:
            importlib.import_module(mod)
        except Exception as exc:
            missing.append(f"{mod} ({exc})")
    if missing:
        return "FAIL", f"Missing/broken imports: {', '.join(missing)}"
    return "PASS", f"All {len(modules)} required modules imported cleanly"


def _check_udp_port_bind(port: int) -> tuple[str, str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("0.0.0.0", port))
        return "PASS", f"UDP 0.0.0.0:{port} available"
    except OSError as exc:
        return "FAIL", f"UDP 0.0.0.0:{port} unavailable ({exc})"
    finally:
        sock.close()


def run_preflight(mode: str = "server") -> int:
    """Run environment, network, and database readiness checks for the given mode."""
    results: list[tuple[str, str, str]] = []

    # 1. Python version
    st, msg = _check_python_version()
    results.append(("Python Version", st, msg))

    # 2. Mode-specific imports (Client NEVER imports database/sqlalchemy/pymysql)
    common_mods = [
        "flet",
        "cryptography",
        "bcrypt",
        "PIL",
        "cv2",
        "dotenv",
        "core.rudp.transport",
        "core.chaos.simulator",
        "services.client_service",
        "ui.client.client_app",
    ]
    if mode == "client":
        st, msg = _check_imports(common_mods)
        results.append(("Client Imports", st, msg))
        no_mysql = (
            "sqlalchemy" not in sys.modules
            and "pymysql" not in sys.modules
            and "database" not in sys.modules
        )
        results.append(
            (
                "Client No-MySQL Isolation",
                "PASS" if no_mysql else "FAIL",
                "No sqlalchemy/pymysql/database loaded"
                if no_mysql
                else "Unexpected MySQL/SQLAlchemy module loaded in client mode",
            )
        )
    else:
        server_mods = common_mods + [
            "sqlalchemy",
            "pymysql",
            "reportlab",
            "services.server_service",
            "services.report_service",
            "ui.server.server_app",
        ]
        st, msg = _check_imports(server_mods)
        results.append(("Server Imports", st, msg))

    # 3. LAN IP
    lan_ip = get_local_lan_ip()
    results.append(("Local LAN IPv4", "PASS", lan_ip))

    # 4. Server-only UDP ports & MySQL 7-table + seed checks
    if mode == "server":
        for label, port in (
            ("UDP RUDP Port", settings.rudp_port),
            ("UDP Discovery Port", settings.discovery_port),
            ("UDP Control Port", settings.rudp_port + 2),
        ):
            st, msg = _check_udp_port_bind(port)
            results.append((label, st, msg))

        from sqlalchemy import text
        from database.session import check_db_connection, engine

        if not check_db_connection():
            results.append(("MySQL Connection", "FAIL", f"Cannot connect to {settings.db_host}:{settings.db_port}"))
        else:
            results.append(("MySQL Connection", "PASS", f"Connected to {settings.db_host}:{settings.db_port}/{settings.db_name}"))
            with engine.connect() as conn:
                tables = {
                    row[0]
                    for row in conn.execute(
                        text(
                            "SELECT TABLE_NAME FROM information_schema.TABLES "
                            "WHERE TABLE_SCHEMA = :db"
                        ),
                        {"db": settings.db_name},
                    ).fetchall()
                }
                if EXPECTED_TABLES.issubset(tables):
                    results.append(("MySQL 7 Tables", "PASS", "All 7 tables present"))
                else:
                    missing_t = sorted(EXPECTED_TABLES - tables)
                    results.append(("MySQL 7 Tables", "FAIL", f"Missing tables: {missing_t}"))

                if "users" in tables:
                    users = {
                        row[0]
                        for row in conn.execute(text("SELECT username FROM users")).fetchall()
                    }
                    if EXPECTED_SEED_USERS.issubset(users):
                        results.append(("Seed Accounts", "PASS", "admin, commander, field01 present"))
                    else:
                        missing_u = sorted(EXPECTED_SEED_USERS - users)
                        results.append(("Seed Accounts", "FAIL", f"Missing seed users: {missing_u}"))

    print(f"\n=== FieldRelay Preflight Check (mode={mode}) ===")
    print(f"{'Check':<26} | {'Status':<6} | Details")
    print("-" * 80)
    has_fail = False
    for name, status, detail in results:
        if status == "FAIL":
            has_fail = True
        print(f"{name:<26} | [{status:<4}] | {detail}")
    print("-" * 80)
    print(f"PREFLIGHT_RESULT={'FAIL' if has_fail else 'READY'}\n")
    return 1 if has_fail else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="FieldRelay Pre-Demo Preflight Check")
    parser.add_argument(
        "--mode",
        choices=["server", "client"],
        default="server",
        help="Check readiness for server or client mode.",
    )
    args = parser.parse_args()
    return run_preflight(args.mode)


if __name__ == "__main__":
    raise SystemExit(main())
