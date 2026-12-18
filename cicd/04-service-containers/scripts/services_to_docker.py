#!/usr/bin/env python3
"""Turns a job's services: block into the docker commands the GitHub runner issues, so it can be run locally.

Author: Animesh Kumar Dubey

For each job with service containers the runner:

1. creates a bridge network for the job;
2. starts each service with ``docker create`` + ``docker start``, attached to that
   network with the service id as its network alias, with the job's env, the
   published ports and the ``options`` string appended verbatim;
3. waits until every service with a health check reports healthy;
4. runs the steps: on the VM (services reached on localhost and the published
   ports) or in the job container (services reached by alias and container port).

This script prints step 1 and 2 as plain ``docker run`` lines, plus how the steps
reach each service. It is a model for the test, not the runner's code: names and
labels differ.

    services_to_docker.py <workflow.yml> <job> [--prefix NAME] [--host-port 5432=15432]
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

import yaml


def load_job(path: Path, job: str) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data["jobs"][job]


def parse_port(spec: str | int) -> tuple[str | None, str]:
    """'5432:5432' -> ('5432', '5432'); '5432' -> (None, '5432') (a random host port)."""
    text = str(spec)
    if ":" in text:
        host, container = text.rsplit(":", 1)
        return host, container
    return None, text


def plan(job: dict, prefix: str = "gha", host_ports: dict[str, str] | None = None) -> dict:
    """The network, one docker run argv per service, and the address steps use for each service."""
    host_ports = host_ports or {}
    network = f"{prefix}-net"
    in_container = bool(job.get("container"))
    services, reach = [], {}
    for sid, svc in (job.get("services") or {}).items():
        svc = {"image": svc} if isinstance(svc, str) else svc
        if not svc.get("image"):
            continue                      # an empty image means the service is not started
        argv = ["docker", "run", "--detach", "--name", f"{prefix}-{sid}", "--network", network, "--network-alias", sid]
        for key, value in (svc.get("env") or {}).items():
            argv += ["--env", f"{key}={value}"]
        published = {}
        for spec in svc.get("ports") or []:
            host, container = parse_port(spec)
            host = host_ports.get(container, host)
            argv += ["--publish", f"{host}:{container}" if host else container]
            published[container] = host
        argv += shlex.split(svc.get("options") or "")
        argv.append(svc["image"])
        services.append({"id": sid, "image": svc["image"], "argv": argv,
                         "healthcheck": any(a.startswith("--health-cmd") for a in argv)})
        if in_container:
            reach[sid] = {"host": sid, "ports": "container ports, no publishing needed"}
        else:
            reach[sid] = {"host": "localhost", "ports": published}
    return {"network": ["docker", "network", "create", network], "services": services, "steps_reach": reach,
            "steps_run": "in the job container on the same network" if in_container else "on the runner VM"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="print the docker commands for a job's services")
    parser.add_argument("workflow", type=Path)
    parser.add_argument("job")
    parser.add_argument("--prefix", default="gha")
    parser.add_argument("--host-port", action="append", default=[], help="CONTAINER=HOST, to avoid a busy port")
    args = parser.parse_args(argv)
    host_ports = dict(p.split("=", 1) for p in args.host_port)
    result = plan(load_job(args.workflow, args.job), args.prefix, host_ports)
    print(shlex.join(result["network"]))
    for svc in result["services"]:
        print(shlex.join(svc["argv"]))
    print("# steps run " + result["steps_run"] + "; they reach: " + json.dumps(result["steps_reach"], sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
