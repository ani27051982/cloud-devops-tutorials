"""A schema-ish checker for Fargate task definitions and services: the rules a review applies.

Author: Animesh Kumar Dubey

``check_task_definition`` returns a list of problems; the limits are Fargate's (valid
CPU/memory pairs, health-check ranges, stopTimeout <= 120 s) and the orders service's
(port 8080, readiness path, shutdown timings from apps/orders/contract.md).
"""

from __future__ import annotations

import re

# Fargate CPU units -> allowed memory (MiB)
FARGATE_SIZES = {
    256: [512, 1024, 2048],
    512: list(range(1024, 4097, 1024)),
    1024: list(range(2048, 8193, 1024)),
    2048: list(range(4096, 16385, 1024)),
    4096: list(range(8192, 30721, 1024)),
    8192: list(range(16384, 61441, 4096)),
    16384: list(range(32768, 122881, 8192)),
    32768: [61440, 122880, 249856],
}
HEALTH_RANGES = {"interval": (5, 300), "timeout": (2, 60), "retries": (1, 10), "startPeriod": (0, 300)}
SECRET_ENV = re.compile(r"(PASSWORD|SECRET|TOKEN|DATABASE_URL|API_KEY)", re.I)


def _env(container: dict) -> dict:
    return {e["name"]: e["value"] for e in container.get("environment", [])}


def check_task_definition(td: dict) -> list[str]:
    p: list[str] = []
    if td.get("requiresCompatibilities") != ["FARGATE"]:
        p.append("requiresCompatibilities must be [FARGATE]")
    if td.get("networkMode") != "awsvpc":
        p.append("Fargate needs networkMode awsvpc")
    cpu, mem = int(td.get("cpu", 0)), int(td.get("memory", 0))
    if mem not in FARGATE_SIZES.get(cpu, []):
        p.append(f"cpu {cpu} / memory {mem} is not a Fargate size")
    if not td.get("executionRoleArn") or not td.get("taskRoleArn"):
        p.append("set both executionRoleArn (ECS agent: pull, logs, secrets) and taskRoleArn (your code)")
    elif td["executionRoleArn"] == td["taskRoleArn"]:
        p.append("execution role and task role must differ: the app must not be able to read every secret")
    if td.get("runtimePlatform", {}).get("operatingSystemFamily") != "LINUX":
        p.append("runtimePlatform must name the OS and architecture the image was built for")

    containers = td.get("containerDefinitions", [])
    if not any(c.get("essential") for c in containers):
        p.append("at least one container must be essential")
    if sum(c.get("cpu", 0) for c in containers) > cpu or sum(c.get("memory", 0) for c in containers) > mem:
        p.append("container cpu/memory add up to more than the task's")
    for c in containers:
        p += _check_container(c)
    return p


def _check_container(c: dict) -> list[str]:
    name, p = c.get("name", "?"), []
    env = _env(c)
    ports = [m["containerPort"] for m in c.get("portMappings", [])]
    for m in c.get("portMappings", []):
        if m.get("hostPort", m["containerPort"]) != m["containerPort"]:
            p.append(f"{name}: awsvpc needs hostPort == containerPort")
    if "PORT" in env and int(env["PORT"]) not in ports:
        p.append(f"{name}: PORT={env['PORT']} is not a mapped container port")
    if ":latest" in c.get("image", "") or ":" not in c.get("image", "").rsplit("/", 1)[-1]:
        p.append(f"{name}: pin the image tag (or digest), never latest")
    hc = c.get("healthCheck")
    if not hc:
        p.append(f"{name}: no container healthCheck")
    else:
        cmd = hc.get("command", [])
        if not cmd or cmd[0] not in ("CMD", "CMD-SHELL"):
            p.append(f"{name}: healthCheck command must start with CMD or CMD-SHELL")
        if cmd and cmd[0] == "CMD-SHELL" and any(t in " ".join(cmd) for t in ("curl", "wget")):
            p.append(f"{name}: CMD-SHELL with curl/wget needs a shell and curl in the image (distroless has neither)")
        for key, (lo, hi) in HEALTH_RANGES.items():
            if key in hc and not lo <= hc[key] <= hi:
                p.append(f"{name}: healthCheck {key} {hc[key]} outside {lo}-{hi}")
        if hc.get("timeout", 5) >= hc.get("interval", 30):
            p.append(f"{name}: healthCheck timeout must be shorter than the interval")
    drain, grace = int(env.get("DRAIN_DELAY_SECONDS", 0)), int(env.get("SHUTDOWN_GRACE_SECONDS", 10))
    stop = c.get("stopTimeout", 30)
    if not drain + grace < stop <= 120:
        p.append(f"{name}: stopTimeout {stop} must exceed drain {drain} + grace {grace} and be at most 120")
    leaked = [k for k in env if SECRET_ENV.search(k)]
    if leaked:
        p.append(f"{name}: {', '.join(leaked)} in plain environment; use secrets with valueFrom")
    for s in c.get("secrets", []):
        if not s["valueFrom"].startswith(("arn:aws:secretsmanager:", "arn:aws:ssm:")):
            p.append(f"{name}: secret {s['name']} must come from Secrets Manager or SSM by ARN")
    if not c.get("readonlyRootFilesystem"):
        p.append(f"{name}: readonlyRootFilesystem should be true")
    if c.get("privileged"):
        p.append(f"{name}: privileged is not allowed (and not supported on Fargate)")
    if c.get("user") in (None, "root", "0", "0:0"):
        p.append(f"{name}: run as a non-root user")
    log = c.get("logConfiguration", {})
    opts = log.get("options", {})
    if log.get("logDriver") != "awslogs" or not {"awslogs-group", "awslogs-region", "awslogs-stream-prefix"} <= set(opts):
        p.append(f"{name}: awslogs with group, region and stream prefix")
    if opts.get("mode") != "non-blocking":
        p.append(f"{name}: log mode should be non-blocking (a slow CloudWatch must not stall stdout)")
    return p


def check_service(svc: dict, td: dict, tg: dict) -> list[str]:
    p: list[str] = []
    dc = svc["deploymentConfiguration"]
    if not dc.get("deploymentCircuitBreaker", {}).get("rollback"):
        p.append("enable the deployment circuit breaker with rollback")
    if dc["minimumHealthyPercent"] < 100 and svc["desiredCount"] <= 2:
        p.append("minimumHealthyPercent below 100 with 2 or fewer tasks drops capacity during deploys")
    if svc["networkConfiguration"]["awsvpcConfiguration"]["assignPublicIp"] != "DISABLED":
        p.append("tasks belong in private subnets without public IPs")
    if len(svc["networkConfiguration"]["awsvpcConfiguration"]["subnets"]) < 2:
        p.append("spread tasks over at least two subnets (AZs)")
    hc = td["containerDefinitions"][0]["healthCheck"]
    if svc.get("healthCheckGracePeriodSeconds", 0) < hc.get("startPeriod", 0):
        p.append("healthCheckGracePeriodSeconds shorter than the container startPeriod")
    lb = svc["loadBalancers"][0]
    ports = [m["containerPort"] for c in td["containerDefinitions"] if c["name"] == lb["containerName"]
             for m in c["portMappings"]]
    if lb["containerPort"] not in ports or tg["Port"] != lb["containerPort"]:
        p.append("load balancer, target group and container must use the same port")
    if tg["TargetType"] != "ip":
        p.append("awsvpc tasks register by IP: TargetType ip")
    if tg["HealthCheckPath"] != "/healthz/ready":
        p.append("the target group must probe readiness, not liveness")
    # ECS deregisters a task and waits this long before SIGTERM: in-flight requests finish,
    # but every rolling deploy waits it out once per batch, so the 300 s default is too long.
    dereg = int({a["Key"]: a["Value"] for a in tg.get("Attributes", [])}.get("deregistration_delay.timeout_seconds", 300))
    if not 5 <= dereg <= 60:
        p.append(f"deregistration delay {dereg} s: keep it between the slowest request and 60 s")
    return p


def dockerfile_healthcheck(text: str) -> dict:
    """Parse ``HEALTHCHECK --interval=10s ... CMD ["/x"]`` into the task definition's shape."""
    m = re.search(r"^HEALTHCHECK\s+(.*?)\s+CMD\s+(\[.*\])\s*$", text, re.M)
    if not m:
        return {}
    import json

    opts = dict(re.findall(r"--([a-z-]+)=(\d+)s?", m.group(1)))
    return {"command": ["CMD", *json.loads(m.group(2))], "interval": int(opts["interval"]),
            "timeout": int(opts["timeout"]), "retries": int(opts["retries"]), "startPeriod": int(opts["start-period"])}
