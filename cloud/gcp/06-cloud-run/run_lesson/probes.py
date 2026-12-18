"""Replay a Cloud Run probe against a running container: poll every period, pass on the first 2xx.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request


def status(url: str, timeout: float) -> int:
    """HTTP status, or 0 when nothing answered."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (OSError, urllib.error.URLError):
        return 0


def run(probe: dict, base_url: str, *, get=status, sleep=time.sleep, period: float | None = None) -> tuple[bool, list[int]]:
    """(passed, statuses). Cloud Run counts 200-399 as success; `period` overrides periodSeconds for fast tests."""
    every = probe.get("periodSeconds", 10) if period is None else period
    threshold, timeout = probe.get("failureThreshold", 3), probe.get("timeoutSeconds", 1)
    sleep(probe.get("initialDelaySeconds", 0))
    seen: list[int] = []
    while len(seen) < threshold:
        code = get(base_url.rstrip("/") + probe["httpGet"]["path"], timeout)
        seen.append(code)
        if 200 <= code < 400:
            return True, seen
        if len(seen) < threshold:
            sleep(every)
    return False, seen
