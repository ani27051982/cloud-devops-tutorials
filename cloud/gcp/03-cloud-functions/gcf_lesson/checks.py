"""Static checks for Cloud Functions deploy settings, and the gcloud command they turn into.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import re

SUPPORTED_RUNTIMES = {"python311", "python312", "python313", "python314"}
SECRETISH = re.compile(r"(TOKEN|SECRET|PASSWORD|KEY)$")
DEFAULT_SA = re.compile(r"(-compute@developer\.gserviceaccount\.com|@appspot\.gserviceaccount\.com)$")
HTTP_TIMEOUT = 60  # what our clients and the load balancer wait


def check_function(f: dict) -> list[str]:
    out = []
    name = f["name"]
    http = bool(f["trigger"].get("http"))
    if not f.get("gen2"):
        out.append(f"GF001 {name}: 1st gen; deploy 2nd gen (Cloud Run based: concurrency, longer timeouts, Eventarc)")
    if f.get("runtime") not in SUPPORTED_RUNTIMES:
        out.append(f"GF002 {name}: runtime {f.get('runtime')} is not a current Python runtime")
    sa = f.get("serviceAccount", "")
    if not sa or DEFAULT_SA.search(sa):
        out.append(f"GF003 {name}: runs as the default service account; give it a dedicated one")
    if f.get("allowUnauthenticated") and f.get("ingress") == "all":
        out.append(f"GF004 {name}: public and unauthenticated; require IAM (run.invoker) or put it behind a load balancer")
    if "maxInstances" not in f:
        out.append(f"GF005 {name}: no maxInstances; a spike scales until the database or quota gives out")
    if not http and not f["trigger"].get("retry"):
        out.append(f"GF006 {name}: event trigger without retry; a transient failure loses the event")
    if http and f.get("timeoutSeconds", 60) > HTTP_TIMEOUT:
        out.append(f"GF007 {name}: timeout {f['timeoutSeconds']} s, longer than callers wait ({HTTP_TIMEOUT} s)")
    if f.get("concurrency", 1) > 1 and float(f.get("cpu", 0.167)) < 1:
        out.append(f"GF008 {name}: concurrency {f['concurrency']} needs at least 1 CPU")
    for k in f.get("envVars", {}):
        if SECRETISH.search(k):
            out.append(f"GF009 {name}: {k} in plain environment variables; use a Secret Manager reference")
    return out


def gcloud_command(f: dict) -> list[str]:
    """The `gcloud functions deploy` command for these settings."""
    cmd = ["gcloud", "functions", "deploy", f["name"], "--gen2" if f.get("gen2") else "--no-gen2",
           f"--region={f['region']}", f"--runtime={f['runtime']}", f"--source={f['source']}",
           f"--entry-point={f['entryPoint']}"]
    if f["trigger"].get("http"):
        cmd.append("--trigger-http")
    else:
        cmd.append(f"--trigger-topic={f['trigger']['topic']}")
        cmd.append("--retry" if f["trigger"].get("retry") else "--no-retry")
    if f.get("serviceAccount"):
        cmd.append(f"--service-account={f['serviceAccount']}")
    cmd += [f"--ingress-settings={f['ingress']}",
            "--allow-unauthenticated" if f.get("allowUnauthenticated") else "--no-allow-unauthenticated",
            f"--timeout={f['timeoutSeconds']}s", f"--memory={f['memory']}", f"--cpu={f['cpu']}",
            f"--concurrency={f['concurrency']}", f"--min-instances={f.get('minInstances', 0)}"]
    if "maxInstances" in f:
        cmd.append(f"--max-instances={f['maxInstances']}")
    if f.get("envVars"):
        cmd.append("--set-env-vars=" + ",".join(f"{k}={v}" for k, v in sorted(f["envVars"].items())))
    if f.get("secrets"):
        cmd.append("--set-secrets=" + ",".join(f"{k}={v}" for k, v in sorted(f["secrets"].items())))
    return cmd
