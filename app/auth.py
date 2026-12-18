from __future__ import annotations

import time
from collections import deque
from urllib.parse import urlsplit

from fastapi import Request

from app.services.ldap_auth import AuthenticatedUser


class LoginRequired(Exception):
    def __init__(self, next_url: str):
        self.next_url = next_url


class LoginThrottle:
    """In-process limiter for failed logins per (client IP, username)."""

    def __init__(
        self,
        *,
        max_failures: int = 5,
        window_seconds: float = 5 * 60,
        cooldown_seconds: float = 5 * 60,
    ):
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.cooldown_seconds = cooldown_seconds
        self._failures: dict[tuple[str, str], deque[float]] = {}
        self._locked_until: dict[tuple[str, str], float] = {}

    def is_limited(self, key: tuple[str, str]) -> bool:
        now = time.monotonic()
        until = self._locked_until.get(key)
        if until is None:
            return False
        if now < until:
            return True
        self._locked_until.pop(key, None)
        self._failures.pop(key, None)
        return False

    def record_failure(self, key: tuple[str, str]) -> None:
        now = time.monotonic()
        entries = self._failures.get(key)
        if entries is None:
            if len(self._failures) > 10_000:
                self._prune(now)
            entries = self._failures[key] = deque()
        entries.append(now)
        while entries and now - entries[0] > self.window_seconds:
            entries.popleft()
        if len(entries) >= self.max_failures:
            self._locked_until[key] = now + self.cooldown_seconds
            self._failures.pop(key, None)

    def reset(self, key: tuple[str, str]) -> None:
        self._failures.pop(key, None)
        self._locked_until.pop(key, None)

    def _prune(self, now: float) -> None:
        stale = [
            key
            for key, entries in self._failures.items()
            if not entries or now - entries[-1] > self.window_seconds
        ]
        for key in stale:
            self._failures.pop(key, None)


def safe_next_url(value: str | None, default: str = "/reports") -> str:
    if not value or not value.startswith("/") or value.startswith("//"):
        return default
    if "\\" in value or any(ord(ch) < 0x20 for ch in value):
        return default
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        return default
    return value


def get_current_user(request: Request) -> AuthenticatedUser | None:
    if not getattr(request.app.state, "auth_enabled", False):
        return None
    username = request.session.get("username")
    if not username:
        return None
    return AuthenticatedUser(
        username=username,
        display_name=request.session.get("display_name") or username,
        dn=request.session.get("dn", ""),
    )


def require_user(request: Request) -> AuthenticatedUser | None:
    if not getattr(request.app.state, "auth_enabled", False):
        return None
    user = get_current_user(request)
    if user is None:
        target = request.url.path
        if request.url.query:
            target = f"{target}?{request.url.query}"
        raise LoginRequired(target)
    request.state.user = user
    return user
