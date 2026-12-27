"""Run a Container App's probes the way the platform does, against any HTTP endpoint.

Author: Animesh Kumar Dubey

Container Apps (Kubernetes underneath) runs the startup probe first; liveness and
readiness start only after it succeeds. A probe "fails" after failureThreshold
consecutive failures. These helpers replay that logic so the same YAML can be tried
against the container running locally.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

DEFAULTS = {"periodSeconds": 10, "failureThreshold": 3, "successThreshold": 1, "timeoutSeconds": 1,
            "initialDelaySeconds": 0}


@dataclass(frozen=True)
class Probe:
    kind: str
    path: str
    port: int
    period: float
    failure_threshold: int
    timeout: float
    initial_delay: float

    @property
    def budget(self) -> float:
        """Seconds of failures this probe tolerates before it acts."""
        return self.initial_delay + self.period * self.failure_threshold


def probes(container: dict) -> dict[str, Probe]:
    out = {}
    for pr in container.get("probes", []):
        p = DEFAULTS | pr
        out[pr["type"]] = Probe(pr["type"], p["httpGet"]["path"], int(p["httpGet"]["port"]),
                                float(p["periodSeconds"]), int(p["failureThreshold"]),
                                float(p["timeoutSeconds"]), float(p["initialDelaySeconds"]))
    return out


def http_status(url: str, timeout: float) -> int:
    """The HTTP status, or 0 when nothing answered (refused, reset, timed out)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (OSError, urllib.error.URLError):
        return 0


def ok(status: int) -> bool:
    return 200 <= status < 400  # the Kubernetes rule for httpGet probes


def run(probe: Probe, base_url: str, *, get: Callable[[str, float], int] = http_status,
        sleep: Callable[[float], None] = time.sleep, scale: float = 1.0) -> tuple[bool, int, list[int]]:
    """Probe until one success or failureThreshold failures in a row.

    Returns (passed, attempts, statuses). `scale` shrinks the period for fast tests.
    """
    sleep(probe.initial_delay * scale)
    statuses: list[int] = []
    failures = 0
    while True:
        status = get(base_url.rstrip("/") + probe.path, probe.timeout)
        statuses.append(status)
        if ok(status):
            return True, len(statuses), statuses
        failures += 1
        if failures >= probe.failure_threshold:
            return False, len(statuses), statuses
        sleep(probe.period * scale)


def summary(app: dict) -> dict:
    """The numbers the YAML commits to: start budget, drain budget, scale range."""
    tpl = app["properties"]["template"]
    c = tpl["containers"][0]
    env = {e["name"]: e.get("value") for e in c.get("env", [])}
    pr = probes(c)
    rule = (tpl.get("scale", {}).get("rules") or [{}])[0]
    return {
        "startup_budget_s": pr["Startup"].budget if "Startup" in pr else None,
        "liveness_restart_after_s": pr["Liveness"].budget if "Liveness" in pr else None,
        "readiness_out_after_s": pr["Readiness"].budget if "Readiness" in pr else None,
        "drain_s": int(env.get("DRAIN_DELAY_SECONDS") or 0) + int(env.get("SHUTDOWN_GRACE_SECONDS") or 10),
        "termination_grace_s": tpl.get("terminationGracePeriodSeconds", 30),
        "replicas": [tpl.get("scale", {}).get("minReplicas", 0), tpl.get("scale", {}).get("maxReplicas", 10)],
        "scale_rule": rule.get("name"),
        "concurrent_requests_per_replica": int(rule.get("http", {}).get("metadata", {}).get("concurrentRequests", 10)),
    }


def replicas_for(concurrent: int, per_replica: int, lo: int, hi: int) -> int:
    """KEDA's HTTP scaler: ceil(concurrent / target), clamped to [min, max].

    ``concurrent`` is the platform's measure: the requests of the last 15 s divided by 15.
    """
    need = -(-concurrent // per_replica)
    return max(lo, min(hi, need))
