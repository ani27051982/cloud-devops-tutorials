"""Static checks for a Container App definition against the orders service's contract.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import re

SECRET_NAMES = re.compile(r"(PASSWORD|SECRET|TOKEN|KEY|CONNECTION)", re.I)
URL_WITH_PASSWORD = re.compile(r"://[^/@\s]*:[^/@\s]+@")  # postgres://user:password@host/db
STARTUP_SECONDS = 30  # the slowest start the orders service needs (migrations on first boot)


def env_of(container: dict) -> dict:
    return {e["name"]: e.get("value") for e in container.get("env", [])}


def memory_gi(value: str) -> float:
    m = re.fullmatch(r"([0-9.]+)Gi", value)
    if not m:
        raise ValueError(f"memory must be in Gi: {value}")
    return float(m.group(1))


def check_app(app: dict) -> list[str]:
    out: list[str] = []
    p = app["properties"]
    conf, tpl = p["configuration"], p["template"]
    ing = conf.get("ingress", {})

    if ing.get("allowInsecure"):
        out.append("ingress.allowInsecure must be false (http is redirected to https otherwise)")
    weights = sum(t.get("weight", 0) for t in ing.get("traffic", []))
    if weights != 100:
        out.append(f"traffic weights add up to {weights}, not 100")
    for reg in conf.get("registries", []):
        if "passwordSecretRef" in reg or "identity" not in reg:
            out.append(f"registry {reg['server']}: pull with the managed identity (AcrPull), not a password")
    for s in conf.get("secrets", []):
        if "value" in s:
            out.append(f"secret {s['name']}: reference Key Vault (keyVaultUrl + identity), do not store the value")
    if not app.get("identity"):
        out.append("no managed identity: Key Vault references and AcrPull need one")

    for c in tpl["containers"]:
        name, env = c["name"], env_of(c)
        image = c["image"]
        if image.endswith(":latest") or (":" not in image.rsplit("/", 1)[-1] and "@sha256:" not in image):
            out.append(f"{name}: pin the image tag or digest, never latest")
        cpu, mem = float(c["resources"]["cpu"]), memory_gi(c["resources"]["memory"])
        if cpu * 4 % 1 or not 0.25 <= cpu <= 4 or mem != cpu * 2:
            out.append(f"{name}: cpu {cpu} / memory {c['resources']['memory']} is not a Consumption size (memory = 2 x cpu)")
        port = int(env.get("PORT", 8080))
        if ing and ing.get("targetPort") != port:
            out.append(f"{name}: ingress targetPort {ing.get('targetPort')} but the app listens on PORT {port}")
        for e in c.get("env", []):
            if e.get("value") and (SECRET_NAMES.search(e["name"]) or URL_WITH_PASSWORD.search(str(e["value"]))):
                out.append(f"{name}: {e['name']} in plain env; use secretRef")
        probes = {pr["type"]: pr for pr in c.get("probes", [])}
        for kind in ("Startup", "Liveness", "Readiness"):
            if kind not in probes:
                out.append(f"{name}: no {kind} probe")
        for kind, pr in probes.items():
            if pr.get("httpGet", {}).get("port") != port:
                out.append(f"{name}: {kind} probe port is not PORT {port}")
        live = probes.get("Liveness", {}).get("httpGet", {}).get("path")
        if live == "/healthz/ready":
            out.append(f"{name}: liveness on /healthz/ready restarts every replica when the database is down; use /healthz/live")
        st = probes.get("Startup")
        if st and st.get("periodSeconds", 10) * st.get("failureThreshold", 3) < STARTUP_SECONDS:
            out.append(f"{name}: startup probe gives up before {STARTUP_SECONDS} s")
        drain = int(env.get("DRAIN_DELAY_SECONDS") or 0) + int(env.get("SHUTDOWN_GRACE_SECONDS") or 10)
        grace = tpl.get("terminationGracePeriodSeconds", 30)
        if grace < drain + 5:
            out.append(f"{name}: terminationGracePeriodSeconds {grace} < drain {drain} s + 5 s margin")

    scale = tpl.get("scale", {})
    if scale.get("minReplicas", 0) < 2:
        out.append("minReplicas below 2: a cold start (or a single replica's restart) is user-visible")
    if not scale.get("rules"):
        out.append("no scale rule: the default HTTP rule scales at 10 concurrent requests per replica")
    if scale.get("maxReplicas", 10) < scale.get("minReplicas", 0):
        out.append("maxReplicas below minReplicas")
    return out
