"""Pytest configuration and shared fixtures for FieldRelay tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database.session import SessionLocal  # noqa: E402


@pytest.fixture()
def db_session():
    """Provide a SQLAlchemy session that rolls back or cleans up after test."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
