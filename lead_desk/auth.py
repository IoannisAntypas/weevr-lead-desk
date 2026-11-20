"""Password check and session timeout. No Streamlit import."""

from __future__ import annotations

import bcrypt


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def authenticate(email: str, password: str, users: list[dict]) -> dict | None:
    """Return the matching user, or None. Does not say which field was wrong."""
    wanted = (email or "").strip().lower()
    if not wanted or not password:
        return None
    for user in users:
        if (user.get("email") or "").strip().lower() != wanted:
            continue
        if verify_password(password, user.get("password_hash") or ""):
            return {
                "email": user["email"].strip(),
                "name": (user.get("name") or user["email"]).strip(),
                "role": (user.get("role") or "sales").strip() or "sales",
            }
        return None
    return None


def session_is_expired(last_seen: float, now: float, timeout_minutes: int) -> bool:
    """Idle timeout. A timeout of 0 or less never expires."""
    if timeout_minutes <= 0:
        return False
    return (now - last_seen) > timeout_minutes * 60
