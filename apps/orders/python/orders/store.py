"""In-memory order storage (the Python version has no PostgreSQL store; see ../contract.md).

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone


def _now() -> str:
    """RFC 3339 in UTC with a Z, like Go's time.Time in JSON."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class MemoryStore:
    kind = "memory"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next = 0
        self._orders: dict[int, dict] = {}

    def create(self, item: str, quantity: int) -> dict:
        with self._lock:
            self._next += 1
            order = {"id": self._next, "item": item, "quantity": quantity, "createdAt": _now()}
            self._orders[order["id"]] = order
            return dict(order)

    def get(self, order_id: int) -> dict | None:
        with self._lock:
            order = self._orders.get(order_id)
            return dict(order) if order else None

    def list(self) -> list[dict]:
        with self._lock:
            return [dict(self._orders[k]) for k in sorted(self._orders)]

    def ping(self) -> bool:
        return True
