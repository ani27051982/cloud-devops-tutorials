"""Helpers shared by the docker/ lessons: Dockerfile parsing, builds with their log, history, containers.

Author: Animesh Kumar Dubey

The three orders images (Go, Java, Python) are built from the Dockerfiles of
02-multi-stage-builds once per pytest run and reused by every lesson, so the
integration job pays for each build only once. Everything else is a thin
wrapper around the docker CLI, like tools/testkit.py.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

import testkit
from testkit import ROOT, need, sh

SECTION = ROOT / "docker"
ORDERS = ROOT / "apps" / "orders"
MULTI_STAGE = SECTION / "02-multi-stage-builds"
LANGS = ("go", "java", "python")
IMAGES = {lang: f"cdt-docker/orders-{lang}:02" for lang in LANGS}
_built: set[str] = set()


# ---------------------------------------------------------------------------
# Dockerfiles, parsed without Docker
# ---------------------------------------------------------------------------
HEREDOC = re.compile(r"<<-?['\"]?([A-Za-z_]+)['\"]?")


def instructions(path: Path | str) -> list[tuple[str, str]]:
    """(INSTRUCTION, arguments) for every instruction; continuation lines joined, comments dropped.

    A heredoc (``COPY <<EOF /file`` ... ``EOF``) is kept: its lines follow the arguments after a newline.
    """
    out, buf, heredoc = [], "", None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if heredoc is not None:
            if line.strip() == heredoc:
                heredoc = None
            else:
                keyword, args = out[-1]
                out[-1] = (keyword, args + "\n" + line)
            continue
        stripped = line.strip()
        if not buf and (not stripped or stripped.startswith("#")):
            continue
        if buf and stripped.startswith("#"):
            continue
        if stripped.endswith("\\"):
            buf += stripped[:-1].rstrip() + " "
            continue
        buf += stripped
        keyword, _, args = buf.partition(" ")
        out.append((keyword.upper(), " ".join(args.split())))
        marker = HEREDOC.search(args) if keyword.upper() in ("RUN", "COPY") else None
        heredoc = marker.group(1) if marker else None
        buf = ""
    return out


def stages(path: Path | str) -> list[dict]:
    """One dict per FROM: name, base image, and the instructions of that stage."""
    result: list[dict] = []
    for keyword, args in instructions(path):
        if keyword == "FROM":
            words = [w for w in args.split() if not w.startswith("--platform")]
            name = words[2] if len(words) > 2 and words[1].upper() == "AS" else None
            result.append({"name": name, "base": words[0], "instructions": []})
        elif result:
            result[-1]["instructions"].append((keyword, args))
    return result


def is_exact_tag(image: str) -> bool:
    """An image reference pinned to an exact version (digest, or a tag with a number in it, not latest)."""
    if "@sha256:" in image:
        return True
    name, _, tag = image.rpartition(":")
    if not name or "/" in tag or tag == "latest":
        return False
    if name.startswith("gcr.io/distroless/"):
        return "debian12" in name  # distroless publishes no version tags: the Debian release is the pin
    return bool(re.search(r"\d", tag))


def exec_form(args: str) -> bool:
    """True for ENTRYPOINT/CMD written as a JSON array (exec form)."""
    try:
        return isinstance(json.loads(args), list)
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# builds
# ---------------------------------------------------------------------------
def build(tag: str, context: Path | str, dockerfile: Path | str | None = None, target: str | None = None,
          build_args: dict | None = None, extra: list[str] | None = None, timeout: float = 1800) -> str:
    """docker build with plain progress; returns the build log (BuildKit writes it to stderr)."""
    need("docker")
    cmd = ["docker", "build", "--progress=plain", "-t", tag]
    if dockerfile:
        cmd += ["-f", str(dockerfile)]
    if target:
        cmd += ["--target", target]
    for k, v in (build_args or {}).items():
        cmd += ["--build-arg", f"{k}={v}"]
    cmd += [*(extra or []), *testkit._local_proxy_args(), str(context)]
    proc = sh(cmd, timeout=timeout, env={"DOCKER_BUILDKIT": "1"})
    return proc.stdout + proc.stderr


def orders_image(lang: str) -> str:
    """Build (once per run) the orders image of one language from 02-multi-stage-builds."""
    tag = IMAGES[lang]
    if tag not in _built:
        build(tag, ORDERS / lang, MULTI_STAGE / lang / "Dockerfile")
        _built.add(tag)
    return tag


STEP = re.compile(r"^#(\d+) \[(?:([\w.-]+) )?(\d+)/(\d+)\] (.*)$")


def build_steps(log: str) -> list[dict]:
    """The Dockerfile steps of a plain-progress build log: stage, instruction, cached or run, seconds."""
    steps: dict[str, dict] = {}
    for line in log.splitlines():
        m = STEP.match(line)
        if m and m.group(1) not in steps:
            steps[m.group(1)] = {"stage": m.group(2) or "", "index": int(m.group(3)), "step": m.group(5).strip(),
                                 "cached": False, "seconds": 0.0}
            continue
        num, _, rest = line.partition(" ")
        key = num.lstrip("#")
        if key in steps:
            if rest.strip() == "CACHED":
                steps[key]["cached"] = True
            done = re.match(r"DONE (\d+(?:\.\d+)?)s", rest.strip())
            if done:
                steps[key]["seconds"] = float(done.group(1))
    return sorted(steps.values(), key=lambda s: (s["stage"], s["index"]))


# ---------------------------------------------------------------------------
# images and containers
# ---------------------------------------------------------------------------
def history(tag: str) -> list[dict]:
    """docker history, newest first: CreatedBy (untruncated), Size in bytes, Comment."""
    out = sh(["docker", "image", "history", "--no-trunc", "--human=false", "--format", "{{json .}}", tag]).stdout
    rows = [json.loads(line) for line in out.splitlines() if line.strip()]
    for r in rows:
        r["Size"] = int(r.get("Size") or 0)
    return rows


def inspect(name: str) -> dict:
    return json.loads(sh(["docker", "inspect", name]).stdout)[0]


def stop(name: str, timeout: int) -> tuple[int, float]:
    """docker stop with a grace period; returns (exit code, seconds it took)."""
    start = time.monotonic()
    sh(["docker", "stop", "-t", str(timeout), name], timeout=timeout + 60)
    took = time.monotonic() - start
    return inspect(name)["State"]["ExitCode"], took


def wait_status(name: str, wanted: str, timeout: float = 90) -> list[str]:
    """Poll the health status until it is ``wanted``; return the statuses seen, in order."""
    seen: list[str] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = inspect(name)["State"].get("Health", {}).get("Status", "none")
        if not seen or seen[-1] != status:
            seen.append(status)
        if status == wanted:
            return seen
        time.sleep(0.5)
    raise AssertionError(f"{name} never became {wanted}; saw {seen}")


def run_once(image: str, args: list[str] | None = None, cmd: list[str] | None = None,
             timeout: float = 120) -> subprocess.CompletedProcess:
    """docker run --rm, returning the finished process (check=False)."""
    return sh(["docker", "run", "--rm", *(args or []), image, *(cmd or [])], check=False, timeout=timeout)


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").lower() in {"1", "true", "yes"}
