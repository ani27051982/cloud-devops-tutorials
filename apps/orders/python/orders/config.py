"""Configuration from environment variables, with the same names and defaults in every language.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _str(key: str, default: str) -> str:
    return os.environ.get(key) or default


def _int(key: str, default: int) -> int:
    try:
        return int(os.environ.get(key, ""))
    except ValueError:
        return default


def _float(key: str, default: float) -> float:
    """A non-negative number of seconds; anything else falls back to the default (like Go)."""
    try:
        value = float(os.environ.get(key, ""))
    except ValueError:
        return default
    return value if value >= 0 else default


@dataclass(frozen=True)
class Config:
    port: int = 8080                # PORT
    version: str = "dev"            # APP_VERSION
    greeting: str = "hello"         # GREETING
    startup_delay: float = 0.0      # STARTUP_DELAY_SECONDS: readiness stays 503 this long
    drain_delay: float = 0.0        # DRAIN_DELAY_SECONDS: keep serving after SIGTERM this long
    shutdown_grace: float = 10.0    # SHUTDOWN_GRACE_SECONDS: max wait for in-flight requests
    database_url: str = ""          # DATABASE_URL: read but not used, this version stores in memory

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            port=_int("PORT", 8080),
            version=_str("APP_VERSION", "dev"),
            greeting=_str("GREETING", "hello"),
            startup_delay=_float("STARTUP_DELAY_SECONDS", 0.0),
            drain_delay=_float("DRAIN_DELAY_SECONDS", 0.0),
            shutdown_grace=_float("SHUTDOWN_GRACE_SECONDS", 10.0),
            database_url=os.environ.get("DATABASE_URL", ""),
        )
