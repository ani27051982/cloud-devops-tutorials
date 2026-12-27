"""HEALTHCHECK options, the probe program, and the matching Kubernetes probes, checked without Docker.

Author: Animesh Kumar Dubey
"""

import json
import re
from pathlib import Path

from dockerlib import stages
from testkit import load_docs, need, one, sh

LESSON = Path(__file__).resolve().parents[2]


def seconds(value: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(ms|s|m)", value)
    return float(m[1]) * {"ms": 0.001, "s": 1, "m": 60}[m[2]]


def healthcheck() -> tuple[dict, list[str]]:
    final = stages(LESSON / "Dockerfile")[-1]["instructions"]
    hc = [a for k, a in final if k == "HEALTHCHECK"]
    assert len(hc) == 1
    opts = dict(re.findall(r"--([\w-]+)=(\S+)", hc[0]))
    cmd = json.loads(hc[0].split(" CMD ", 1)[1])
    return opts, cmd


def test_healthcheck_is_exec_form_and_uses_the_probe():
    opts, cmd = healthcheck()
    assert cmd == ["/probe", "/healthz/ready"], "exec form: no shell in distroless"
    assert set(opts) == {"interval", "timeout", "start-period", "start-interval", "retries"}


def test_timing_rules():
    opts, _ = healthcheck()
    interval, timeout = seconds(opts["interval"]), seconds(opts["timeout"])
    assert timeout < interval, "a hanging probe delays the next one: its timeout adds to every interval"
    assert seconds(opts["start-interval"]) < interval
    assert seconds(opts["start-period"]) >= 10
    detect = interval * int(opts["retries"])
    assert detect <= 30, f"an outage is noticed after {detect} s, plus the time each probe takes"


def test_probe_binary_is_copied_into_the_runtime_stage():
    final = stages(LESSON / "Dockerfile")[-1]
    assert ("COPY", "--from=probe /out/probe /probe") in final["instructions"]
    assert final["base"].startswith("gcr.io/distroless/static")


def test_kubernetes_probes_match_the_healthcheck():
    opts, _ = healthcheck()
    pod = one(load_docs(LESSON / "kubernetes-probes.yaml"), "Pod")
    c = pod["spec"]["containers"][0]
    startup, ready, live = c["startupProbe"], c["readinessProbe"], c["livenessProbe"]
    assert startup["periodSeconds"] * startup["failureThreshold"] >= seconds(opts["start-period"])
    assert startup["periodSeconds"] == seconds(opts["start-interval"])
    assert ready["periodSeconds"] == seconds(opts["interval"])
    assert ready["timeoutSeconds"] == seconds(opts["timeout"])
    assert ready["failureThreshold"] == int(opts["retries"])
    assert ready["httpGet"]["path"] == "/healthz/ready" and live["httpGet"]["path"] == "/healthz/live"


def test_kubernetes_manifest_is_valid():
    need("kubeconform")
    sh(["kubeconform", "-strict", "-summary", "-kubernetes-version", "1.34.0", str(LESSON / "kubernetes-probes.yaml")])


def test_probe_compiles_and_vets():
    need("go")
    sh(["go", "vet", "./..."], cwd=LESSON / "probe")
