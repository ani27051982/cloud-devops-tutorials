"""Static checks for a Cloud Run service YAML against the orders container's contract.

Author: Animesh Kumar Dubey

Cloud Run's contract: listen on $PORT (Cloud Run sets it from containerPort and it may
not be set by hand); after SIGTERM the instance has 10 seconds before SIGKILL; requests
are routed once the startup probe passes (TCP on the port when none is given).
"""

from __future__ import annotations

import re

from . import container

SIGTERM_GRACE = 10
STARTUP_SECONDS = 30  # the slowest start the orders service needs
CALLER_TIMEOUT = 60
DEFAULT_SA = re.compile(r"(-compute@developer\.gserviceaccount\.com)$")
SECRETISH = re.compile(r"(PASSWORD|SECRET|TOKEN|KEY|DATABASE_URL)$")
# memory above the key needs at least the value in CPUs
MEMORY_NEEDS_CPU = [(24, 8), (16, 6), (8, 4), (4, 2), (1, 1), (0.5, 0.5)]


def gib(mem: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(Mi|Gi)", mem)
    if not m:
        raise ValueError(f"memory must be Mi or Gi: {mem}")
    return float(m.group(1)) / (1024 if m.group(2) == "Mi" else 1)


def vcpus(cpu: str) -> float:
    """"1", "0.5" or the thousandths that `gcloud run services describe` prints: "1000m"."""
    return float(cpu[:-1]) / 1000 if cpu.endswith("m") else float(cpu)


def probe_budget(p: dict) -> float:
    return p.get("initialDelaySeconds", 0) + p.get("periodSeconds", 10) * p.get("failureThreshold", 3)


def check_service(svc: dict) -> list[str]:
    out = []
    tmpl = svc["spec"]["template"]
    ann = tmpl.get("metadata", {}).get("annotations", {})
    spec = tmpl["spec"]
    c = container(svc)
    env = {e["name"]: e for e in c.get("env", [])}
    port = c.get("ports", [{}])[0].get("containerPort", 8080)

    if svc["metadata"].get("annotations", {}).get("run.googleapis.com/ingress", "all") == "all":
        out.append("CR001 ingress all: put the API behind the load balancer (internal-and-cloud-load-balancing)")
    if not spec.get("serviceAccountName") or DEFAULT_SA.search(spec["serviceAccountName"]):
        out.append("CR002 runs as the default compute service account; set serviceAccountName")
    image = c["image"]
    if image.endswith(":latest") or ("@sha256:" not in image and ":" not in image.rsplit("/", 1)[-1]):
        out.append("CR003 image not pinned: a new revision may start a different build")
    if "PORT" in env:
        out.append("CR004 PORT is set by Cloud Run from containerPort; setting it is refused")
    for kind in ("startupProbe", "livenessProbe"):
        p = c.get(kind)
        if p and p.get("httpGet", {}).get("port", port) != port:
            out.append(f"CR005 {kind} port is not containerPort {port}")
    start = c.get("startupProbe")
    if not start:
        out.append("CR006 no startup probe: traffic arrives as soon as the port opens, before the service is ready")
    elif probe_budget(start) < STARTUP_SECONDS:
        out.append(f"CR006 startup probe gives up after {probe_budget(start):.0f} s < {STARTUP_SECONDS} s")
    live = c.get("livenessProbe", {}).get("httpGet", {}).get("path")
    if live == "/healthz/ready":
        out.append("CR007 liveness on /healthz/ready restarts instances when the database is down; use /healthz/live")
    drain = float(env.get("DRAIN_DELAY_SECONDS", {}).get("value", 0)) + float(env.get("SHUTDOWN_GRACE_SECONDS", {}).get("value", 10))
    if drain > SIGTERM_GRACE - 1:
        out.append(f"CR008 shutdown takes up to {drain:.0f} s but Cloud Run sends SIGKILL {SIGTERM_GRACE} s after SIGTERM")
    for name, e in env.items():
        if "value" in e and SECRETISH.search(name):
            out.append(f"CR009 {name} as a plain value; use secretKeyRef (Secret Manager)")
    cpu = vcpus(c["resources"]["limits"]["cpu"])
    mem = gib(c["resources"]["limits"]["memory"])
    if spec.get("containerConcurrency", 80) > 1 and cpu < 1:
        out.append(f"CR010 concurrency {spec.get('containerConcurrency', 80)} needs at least 1 CPU (fractional CPU serves one request at a time)")
    for limit, need in MEMORY_NEEDS_CPU:
        if mem > limit and cpu < need:
            out.append(f"CR011 {c['resources']['limits']['memory']} needs at least {need} CPUs")
            break
    if spec.get("timeoutSeconds", 300) > CALLER_TIMEOUT:
        out.append(f"CR012 request timeout {spec.get('timeoutSeconds', 300)} s, longer than callers wait ({CALLER_TIMEOUT} s)")
    if int(ann.get("autoscaling.knative.dev/minScale", "0")) < 1:
        out.append("CR013 minScale 0: the first request after idle waits for a cold start")
    if "autoscaling.knative.dev/maxScale" not in ann:
        out.append("CR014 no maxScale: a spike opens more database connections than the database allows")
    if sum(t.get("percent", 0) for t in svc["spec"].get("traffic", [])) != 100:
        out.append("CR015 traffic percentages do not add up to 100")
    return out


def capacity(svc: dict, pool_per_instance: int = 10) -> dict:
    """What the scale settings commit to: requests in flight and database connections at max scale.

    The orders service opens at most 10 connections per instance (SetMaxOpenConns in apps/orders/go/store.go).
    """
    ann = svc["spec"]["template"]["metadata"]["annotations"]
    lo, hi = int(ann["autoscaling.knative.dev/minScale"]), int(ann["autoscaling.knative.dev/maxScale"])
    conc = svc["spec"]["template"]["spec"]["containerConcurrency"]
    return {"instances": [lo, hi], "concurrency": conc, "max_in_flight": hi * conc,
            "db_connections_at_max": hi * pool_per_instance, "always_on_vcpu": lo * vcpus(container(svc)["resources"]["limits"]["cpu"])}
