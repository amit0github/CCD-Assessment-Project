"""In-memory login limit for the single-process EC2 deployment."""

from collections import deque
from contextlib import contextmanager
from math import ceil
from threading import Lock
from time import monotonic

from fastapi import HTTPException

WINDOW_SECONDS = 60
MAX_ATTEMPTS = 5


class LoginLimiter:
    def __init__(self):
        self._lock = Lock()
        self._attempts: dict[str, deque[float]] = {}
        self._next_cleanup = 0.0

    @contextmanager
    def attempt(self, address: str):
        # Reserve capacity before Argon2 runs so concurrent requests count towards the limit.
        with self._lock:
            now = monotonic()
            if now >= self._next_cleanup:
                self._attempts = {
                    key: entries
                    for key, entries in self._attempts.items()
                    if entries and now - entries[-1] < WINDOW_SECONDS
                }
                self._next_cleanup = now + WINDOW_SECONDS
            attempts = self._attempts.setdefault(address, deque())
            while attempts and now - attempts[0] >= WINDOW_SECONDS:
                attempts.popleft()
            if len(attempts) >= MAX_ATTEMPTS:
                retry_after = ceil(WINDOW_SECONDS - (now - attempts[0]))
                raise HTTPException(
                    status_code=429,
                    detail="Too many login attempts",
                    headers={"Retry-After": str(retry_after)},
                )
            attempts.append(now)
        yield
        # Only successful verification reaches this point. Keep unrelated failures.
        with self._lock:
            if now in attempts:
                attempts.remove(now)
