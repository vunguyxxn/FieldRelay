"""Application settings and cross-OS path utilities for FieldRelay."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

BASE_DIR: Path = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

_FORBIDDEN_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_filename(name: str, replacement: str = "_") -> str:
    """Sanitize a filename for safe storage on both Windows and macOS.

    Replaces forbidden characters (< > : " / \\ | ? * and control chars),
    strips leading/trailing whitespace and trailing dots, and guards against
    empty names or Windows reserved device names.
    """
    if not name:
        return "unnamed_file"

    cleaned = _FORBIDDEN_FILENAME_CHARS_RE.sub(replacement, name)
    cleaned = cleaned.strip().rstrip(".")

    if not cleaned or cleaned in {".", ".."}:
        return "unnamed_file"

    while ".." in cleaned:
        cleaned = cleaned.replace("..", replacement)

    stem = Path(cleaned).stem.upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"

    return cleaned


def _resolve_path(env_value: str, default_rel: str) -> Path:
    raw = Path(env_value or default_rel)
    return raw if raw.is_absolute() else (BASE_DIR / raw)


@dataclass(frozen=True)
class Settings:
    """Immutable runtime configuration loaded from environment variables."""

    base_dir: Path
    db_host: str
    db_port: int
    db_user: str
    db_password: str
    db_name: str
    rudp_port: int
    discovery_port: int
    storage_root: Path
    server_uploads_dir: Path
    checkpoints_dir: Path
    exports_dir: Path
    schema_path: Path
    seed_path: Path
    max_file_size_mb: int = 2048
    transfer_timeout_sec: int = 3600
    transfer_stall_timeout_sec: int = 90

    @property
    def database_url(self) -> str:
        """Build SQLAlchemy PyMySQL connection URL."""
        user = quote_plus(self.db_user)
        password = quote_plus(self.db_password)
        auth = f"{user}:{password}" if self.db_password else user
        return (
            f"mysql+pymysql://{auth}@{self.db_host}:{self.db_port}/{self.db_name}"
            "?charset=utf8mb4"
        )


def load_settings() -> Settings:
    """Load settings from environment variables and ensure runtime directories exist."""
    storage_root = _resolve_path(os.getenv("STORAGE_ROOT", "storage"), "storage")
    return Settings(
        base_dir=BASE_DIR,
        db_host=os.getenv("DB_HOST", "127.0.0.1"),
        db_port=int(os.getenv("DB_PORT", "3306")),
        db_user=os.getenv("DB_USER", "root"),
        db_password=os.getenv("DB_PASSWORD", ""),
        db_name=os.getenv("DB_NAME", "fieldrelay"),
        rudp_port=int(os.getenv("RUDP_PORT", "9900")),
        discovery_port=int(os.getenv("DISCOVERY_PORT", "9901")),
        storage_root=storage_root,
        server_uploads_dir=storage_root / "server_uploads",
        checkpoints_dir=storage_root / "checkpoints",
        exports_dir=storage_root / "exports",
        schema_path=BASE_DIR / "database" / "schema.sql",
        seed_path=BASE_DIR / "database" / "seed.sql",
        max_file_size_mb=int(os.getenv("MAX_FILE_SIZE_MB", "2048")),
        transfer_timeout_sec=int(os.getenv("TRANSFER_TIMEOUT_SEC", "3600")),
        transfer_stall_timeout_sec=int(os.getenv("TRANSFER_STALL_TIMEOUT_SEC", "90")),
    )


settings: Settings = load_settings()
