"""Idempotent database initialization script using PyMySQL (cross-OS)."""

from __future__ import annotations

import sys
from pathlib import Path

import pymysql

# Ensure project root is on sys.path when invoked as `python scripts/init_db.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import settings  # noqa: E402


def _split_sql_statements(sql_text: str) -> list[str]:
    """Split a SQL script into executable statements, stripping line comments."""
    lines = []
    for line in sql_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        lines.append(line)
    cleaned = "\n".join(lines)
    return [stmt.strip() for stmt in cleaned.split(";") if stmt.strip()]


def init_database() -> None:
    """Create the target database if missing and apply schema.sql + seed.sql."""
    conn = pymysql.connect(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password,
        charset="utf8mb4",
        autocommit=False,
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{settings.db_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
            cursor.execute(f"USE `{settings.db_name}`")

            schema_sql = settings.schema_path.read_text(encoding="utf-8")
            for stmt in _split_sql_statements(schema_sql):
                cursor.execute(stmt)

            seed_sql = settings.seed_path.read_text(encoding="utf-8")
            for stmt in _split_sql_statements(seed_sql):
                cursor.execute(stmt)

        conn.commit()
        print(
            f"[init_db] Database '{settings.db_name}' initialized successfully "
            f"on {settings.db_host}:{settings.db_port}."
        )
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    init_database()
