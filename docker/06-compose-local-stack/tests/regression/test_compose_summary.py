"""The stack as data (services, images, start order, ports, profiles, env keys) against a golden file.

Author: Animesh Kumar Dubey

Computed from compose.yaml with the variables of env/local.env, without Docker,
so the golden file is the same with every Compose version.
"""

import re
from pathlib import Path

import yaml

from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


def interpolate(text: str, env: dict) -> str:
    def sub(m):
        name, op, default = m.group(1), m.group(2) or "", m.group(3) or ""
        if op.endswith("?"):
            return env[name]
        return env.get(name) or default

    return re.sub(r"\$\{(\w+)(:?[-?])?([^}]*)\}", sub, text.replace("$$", "\0")).replace("\0", "$")


def summary() -> dict:
    lines = (LESSON / "env" / "local.env").read_text().splitlines()
    env = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))
    compose = yaml.safe_load(interpolate((LESSON / "compose.yaml").read_text(), env))
    out = {}
    for name, svc in compose["services"].items():
        out[name] = {
            "image": svc["image"],
            "builds_from": (svc.get("build") or {}).get("context"),
            "depends_on": {k: v["condition"] for k, v in (svc.get("depends_on") or {}).items()},
            "ports": svc.get("ports", []),
            "profiles": svc.get("profiles", []),
            "environment": sorted((svc.get("environment") or {})),
            "env_file": svc.get("env_file", []),
            "healthcheck": bool(svc.get("healthcheck")),
            "read_only": svc.get("read_only", False),
        }
    return {"name": compose["name"], "services": out, "volumes": sorted(compose.get("volumes") or {}),
            "orders_database_url": compose["services"]["orders"]["environment"]["DATABASE_URL"]
            .replace(env["DB_PASSWORD"], "<DB_PASSWORD>")}


def test_compose_summary():
    golden(__file__, "compose_summary.json", summary())
