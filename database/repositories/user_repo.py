"""User repository for authentication and account management."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.security.auth import hash_password, verify_password
from database.models import User


class UserRepository:
    """Data access methods for the users table."""

    @staticmethod
    def create(
        session: Session,
        *,
        username: str,
        password: str,
        full_name: str,
        role: str = "FIELD_AGENT",
        is_active: bool = True,
    ) -> User:
        """Create a new user with a bcrypt-hashed password."""
        user = User(
            username=username.strip(),
            password_hash=hash_password(password),
            full_name=full_name.strip(),
            role=role,
            is_active=is_active,
        )
        session.add(user)
        session.flush()
        return user

    @staticmethod
    def get_by_username(session: Session, username: str) -> Optional[User]:
        """Fetch a user by unique username."""
        stmt = select(User).where(User.username == username.strip())
        return session.scalar(stmt)

    @staticmethod
    def authenticate(session: Session, username: str, password: str) -> Optional[User]:
        """Verify credentials and return active User on success, else None."""
        user = UserRepository.get_by_username(session, username)
        if user is None or not user.is_active:
            return None
        if not verify_password(password, user.password_hash):
            return None
        return user
