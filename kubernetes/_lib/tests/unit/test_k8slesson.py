"""The Kubernetes section's helpers, run against stand-in kustomize, kubeconform and kubectl commands.

Author: Animesh Kumar Dubey

Each stand-in records its arguments (and stdin) and answers from files the test
writes, keyed by the command and its first one or two arguments. That shows the
exact command line, overlay and Pod manifest every helper produces, without a
cluster or the tools installed.
"""

from __future__ import annotations

import collections
import json
import os
import sys
import time
from pathlib import Path

import pytest
import yaml

import k8slesson

STAND_IN = r'''#!{python}
import json, os, sys
from pathlib import Path

name = Path(sys.argv[0]).name
args = sys.argv[1:]
state = Path(os.environ["STUB_DIR"])
stdin = sys.stdin.read() if args[-1:] == ["-"] else ""
extra = {{}}
if name == "kustomize" and args[:1] == ["build"]:
    k = Path(args[1]) / "kustomization.yaml"
    extra["kustomization"] = k.read_text() if k.exists() else None
with open(state / "calls.jsonl", "a") as log:
    log.write(json.dumps({{"tool": name, "args": args, "stdin": stdin, **extra}}) + "\n")
for key in ("-".join([name, *args[:2]]), "-".join([name, *args[:1]])):
    if (state / (key + ".rc")).exists():
        break
for ext, stream in ((".out", sys.stdout), (".err", sys.stderr)):
    f = state / (key + ext)
    if f.exists():
        stream.write(f.read_text())
rc = state / (key + ".rc")
sys.exit(int(rc.read_text()) if rc.exists() else 0)
'''


class StandIns:
    def __init__(self, root: Path):
        self.dir = root
        self.bin = root / "bin"
        self.bin.mkdir(parents=True)
        for tool in ("kustomize", "kubeconform", "kubectl"):
            p = self.bin / tool
            p.write_text(STAND_IN.format(python=sys.executable))
            p.chmod(0o755)

    def answer(self, key: str, out: str = "", rc: int = 0, err: str = "") -> None:
        (self.dir / f"{key}.out").write_text(out)
        (self.dir / f"{key}.err").write_text(err)
        (self.dir / f"{key}.rc").write_text(str(rc))

    def calls(self) -> list[dict]:
        log = self.dir / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def argv(self) -> list[list[str]]:
        return [[c["tool"], *c["args"]] for c in self.calls()]


@pytest.fixture
def tools(tmp_path, monkeypatch):
    s = StandIns(tmp_path / "stand-ins")
    monkeypatch.setenv("STUB_DIR", str(s.dir))
    monkeypatch.setenv("PATH", f"{s.bin}{os.pathsep}{os.environ['PATH']}")
    return s


DEPLOY = "apiVersion: apps/v1\nkind: Deployment\nmetadata: {name: orders}\n---\nkind: Service\nmetadata: {name: orders}\n"
SCHEMA_TAIL = "/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json"


# ---------------------------------------------------------------------------
# rendering and static validation
# ---------------------------------------------------------------------------
def test_build_renders_a_folder_as_it_is(tools, tmp_path):
    tools.answer("kustomize-build", DEPLOY)
    assert k8slesson.build(tmp_path / "k8s") == DEPLOY
    (call,) = tools.calls()
    assert call["args"] == ["build", str((tmp_path / "k8s").resolve())]


def test_build_into_a_namespace_goes_through_a_relative_overlay(tools, tmp_path):
    tools.answer("kustomize-build", DEPLOY)
    lesson = tmp_path / "lesson" / "k8s"
    assert [d["kind"] for d in k8slesson.docs(lesson, namespace="shop")] == ["Deployment", "Service"]
    (call,) = tools.calls()
    overlay = Path(call["args"][1])
    assert overlay.name.startswith("cdt-overlay-") and not overlay.exists()  # removed afterwards
    k = yaml.safe_load(call["kustomization"])
    assert k["kind"] == "Kustomization" and k["namespace"] == "shop"
    (res,) = k["resources"]
    assert not os.path.isabs(res) and os.path.normpath(overlay / res) == str(lesson.resolve())


def test_build_failure_shows_kustomizes_error(tools, tmp_path):
    tools.answer("kustomize-build", rc=1, err="Error: accumulating resources: missing.yaml\n")
    with pytest.raises(AssertionError, match="missing.yaml"):
        k8slesson.build(tmp_path)


def test_kubeconform_builds_the_command_and_returns_the_summary(tools, tmp_path):
    tools.answer("kubeconform--strict", "Summary: 2 resources found - Valid: 2, Invalid: 0, Errors: 0, Skipped: 0\n")
    out = k8slesson.kubeconform(DEPLOY)
    assert out == "Summary: 2 resources found - Valid: 2, Invalid: 0, Errors: 0, Skipped: 0"
    k8slesson.kubeconform(DEPLOY, crd_catalog=True, schema_dirs=(tmp_path / "s1", tmp_path / "s2"),
                          ignore_missing=True)
    plain, full = tools.calls()
    cache = str(Path(k8slesson.tempfile.gettempdir()) / "cdt-kubeconform-cache")
    base = ["-strict", "-summary", "-kubernetes-version", "1.34.0", "-cache", cache, "-schema-location", "default"]
    assert plain["args"] == [*base, "-"] and plain["stdin"] == DEPLOY
    assert full["args"] == [*base, "-schema-location", k8slesson.CRD_CATALOG,
                            "-schema-location", f"{tmp_path / 's1'}{SCHEMA_TAIL}",
                            "-schema-location", f"{tmp_path / 's2'}{SCHEMA_TAIL}",
                            "-ignore-missing-schemas", "-"]
    assert Path(cache).is_dir()


def test_kubeconform_fails_on_an_error_exit_or_an_invalid_resource(tools):
    tools.answer("kubeconform--strict", "stdin - Deployment orders is invalid: replicas\n", rc=1, err="1 error\n")
    with pytest.raises(AssertionError, match="kubeconform failed:\nstdin - Deployment orders is invalid"):
        k8slesson.kubeconform(DEPLOY)
    tools.answer("kubeconform--strict", "Summary: 1 resource found - Valid: 0, Invalid: 1, Errors: 0\n")
    with pytest.raises(AssertionError, match="Invalid: 1"):
        k8slesson.kubeconform(DEPLOY)


def test_crd_to_schema_dir_writes_a_strict_schema_per_version(tmp_path):
    crd = {"spec": {"group": "cdt.example.com", "names": {"kind": "OrderService"}, "versions": [
        {"name": "v1alpha1", "schema": {"openAPIV3Schema": {
            "type": "object", "x-kubernetes-preserve-unknown-fields": True,
            "properties": {"spec": {"type": "object", "required": ["replicas"], "properties": {
                "replicas": {"type": "integer"},
                "labels": {"type": "object", "additionalProperties": {"type": "string"}},
                "ports": {"type": "array", "items": {"type": "object",
                                                     "properties": {"port": {"type": "integer"}}}}}}}}}},
        {"name": "v1", "schema": {"openAPIV3Schema": {"type": "object"}}},
    ]}}
    assert k8slesson.crd_to_schema_dir(crd, tmp_path) == tmp_path
    v1a1 = json.loads((tmp_path / "cdt.example.com" / "orderservice_v1alpha1.json").read_text())
    assert "x-kubernetes-preserve-unknown-fields" not in v1a1
    assert v1a1["additionalProperties"] is False
    spec = v1a1["properties"]["spec"]
    assert spec["additionalProperties"] is False and spec["required"] == ["replicas"]
    assert spec["properties"]["labels"]["additionalProperties"] == {"type": "string"}  # kept as written
    assert spec["properties"]["ports"]["items"]["additionalProperties"] is False
    assert v1a1["properties"]["apiVersion"] == {"type": "string"}
    assert v1a1["properties"]["metadata"] == {"type": "object"}
    v1 = json.loads((tmp_path / "cdt.example.com" / "orderservice_v1.json").read_text())
    assert set(v1["properties"]) == {"apiVersion", "kind", "metadata"} and "additionalProperties" not in v1


@pytest.mark.parametrize("doc", [
    {"kind": "Pod", "spec": {"containers": [{"name": "c"}]}},
    {"kind": "Deployment", "spec": {"template": {"spec": {"containers": [{"name": "c"}]}}}},
    {"kind": "Job", "spec": {"template": {"spec": {"containers": [{"name": "c"}]}}}},
    {"kind": "CronJob", "spec": {"jobTemplate": {"spec": {"template": {"spec": {"containers": [{"name": "c"}]}}}}}},
])
def test_containers_and_pod_spec_find_the_pod_template(doc):
    assert k8slesson.containers(doc) == [{"name": "c"}]
    assert k8slesson.pod_spec(doc) == {"containers": [{"name": "c"}]}


# ---------------------------------------------------------------------------
# cluster helpers
# ---------------------------------------------------------------------------
def test_dump_state_collects_resources_events_descriptions_and_logs(tools):
    tools.answer("kubectl-get-all,pvc,networkpolicy,pdb,hpa,ingress,configmap", "deployment.apps/orders 2/2\n")
    tools.answer("kubectl-get-events", "Warning BackOff\n")
    tools.answer("kubectl-describe-pods", "Name: orders-1\n")
    tools.answer("kubectl-get-pods", "".join(f"pod/p{i}\n" for i in range(14)))
    tools.answer("kubectl-logs--n", "listening\n", err="warning\n")
    text = k8slesson.dump_state("ns1")
    assert ("$ kubectl get all,pvc,networkpolicy,pdb,hpa,ingress,configmap -n ns1 -o wide\n"
            "deployment.apps/orders 2/2") in text
    assert "$ kubectl get events -n ns1 --sort-by=.lastTimestamp\nWarning BackOff" in text
    assert "$ kubectl describe pods -n ns1\nName: orders-1" in text
    assert "$ kubectl logs -n ns1 pod/p0 --all-containers --tail=40\nlistening\nwarning" in text
    assert "pod/p11 --all" in text and "pod/p12 --all" not in text  # at most 12 pods' logs


def test_dump_state_keeps_the_start_and_end_of_a_long_dump(tools):
    tools.answer("kubectl-describe-pods", "A" * 5000 + "Z" * 5000)
    text = k8slesson.dump_state("ns1", limit=1000)
    assert len(text) == 1000 + len("\n[...]\n")
    assert text.startswith("$ kubectl get all") and "\n[...]\n" in text


def test_lesson_namespace_adds_the_namespace_state_to_a_failure(tools):
    tools.answer("kubectl-get-events", "Warning FailedScheduling\n")
    with pytest.raises(AssertionError) as e:
        with k8slesson.lesson_namespace("k01") as ns:
            raise AssertionError("rollout did not finish")
    msg = str(e.value)
    assert msg.startswith(f"rollout did not finish\n\n===== state of namespace {ns} =====\n")
    assert "Warning FailedScheduling" in msg
    argv = tools.argv()
    assert argv[0] == ["kubectl", "create", "namespace", ns]
    assert argv[-1] == ["kubectl", "delete", "namespace", ns, "--wait=false"]


def test_lesson_namespace_also_wraps_pytest_fail(tools):
    with pytest.raises(AssertionError, match="no cluster(.|\n)*===== state of namespace k02-"):
        with k8slesson.lesson_namespace("k02"):
            pytest.fail("no cluster")


def test_lesson_namespace_on_success_only_creates_and_deletes(tools):
    with k8slesson.lesson_namespace("k03") as ns:
        assert ns.startswith("k03-")
    assert tools.argv() == [["kubectl", "create", "namespace", ns],
                            ["kubectl", "delete", "namespace", ns, "--wait=false"]]


def test_apply_kustomize_applies_what_it_rendered(tools, tmp_path):
    tools.answer("kustomize-build", DEPLOY)
    assert k8slesson.apply_kustomize("ns1", tmp_path) == DEPLOY
    kustomize, kubectl = tools.calls()
    assert yaml.safe_load(kustomize["kustomization"])["namespace"] == "ns1"
    assert kubectl["args"] == ["apply", "-n", "ns1", "-f", "-"] and kubectl["stdin"] == DEPLOY


def test_wait_until_returns_the_first_truthy_value():
    seen = iter([None, 0, "", ["ready"]])
    assert k8slesson.wait_until(lambda: next(seen), timeout=5, what="x", interval=0.01) == ["ready"]


def test_wait_until_retries_failed_calls_and_reports_the_last_error():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise OSError("connection refused\nmore detail")
        raise AssertionError("command failed (1): kubectl get\nstderr")

    start = time.monotonic()
    with pytest.raises(AssertionError,
                       match=r"timed out after 0s waiting for the pod \(last: 'command failed \(1\): kubectl get'\)"):
        k8slesson.wait_until(flaky, timeout=0.2, what="the pod", interval=0.02)
    assert len(calls) >= 2 and time.monotonic() - start < 5


def test_wait_established_asks_again_while_the_crd_has_no_conditions(monkeypatch):
    # the answers of an API server right after `kubectl apply`: no status, no conditions yet, not established, established
    accepted, established = {"type": "NamesAccepted", "status": "True"}, "Established"
    answers = [{}, {"status": {"conditions": None}},
               {"status": {"conditions": [accepted, {"type": established, "status": "False"}]}},
               {"status": {"conditions": [accepted, {"type": established, "status": "True"}]}}]
    asked = []
    monkeypatch.setattr(k8slesson, "kubectl_json", lambda *args: (asked.append(args), answers[len(asked) - 1])[1])
    k8slesson.wait_established("apps.example.com", interval=0)
    assert asked == [("get", "crd/apps.example.com")] * 4


def test_wait_established_names_the_crd_when_it_never_comes(monkeypatch):
    monkeypatch.setattr(k8slesson, "kubectl_json", lambda *args: {})
    with pytest.raises(AssertionError, match="crd/apps.example.com to be Established"):
        k8slesson.wait_established("apps.example.com", timeout=0.2, interval=0.05)


def test_wait_until_reports_a_falsy_last_value():
    with pytest.raises(AssertionError, match=r"waiting for replicas \(last: 0\)"):
        k8slesson.wait_until(lambda: 0, timeout=0.05, what="replicas", interval=0.01)


def test_jsonpath(tools):
    tools.answer("kubectl-get--n", "3")
    assert k8slesson.jsonpath("ns1", "deploy/orders", "{.status.readyReplicas}") == "3"
    assert tools.argv() == [["kubectl", "get", "-n", "ns1", "deploy/orders", "-o",
                             "jsonpath={.status.readyReplicas}"]]


def test_copy_lesson_dir(tmp_path):
    src = tmp_path / "k8s"
    (src / "base").mkdir(parents=True)
    (src / "base" / "deploy.yaml").write_text(DEPLOY)
    dest = k8slesson.copy_lesson_dir(src, tmp_path / "copy")
    assert (dest / "base" / "deploy.yaml").read_text() == DEPLOY
    (dest / "base" / "deploy.yaml").write_text("changed")
    assert (src / "base" / "deploy.yaml").read_text() == DEPLOY


# ---------------------------------------------------------------------------
# in-cluster load
# ---------------------------------------------------------------------------
def test_curl_loop_starts_a_load_pod_and_waits_until_it_runs(tools):
    name = k8slesson.curl_loop("ns1", "http://orders/healthz", seconds=20, loops=4, pause=0.1,
                               labels={"role": "client"}, max_time=3)
    apply, wait = tools.calls()
    assert apply["args"] == ["apply", "-n", "ns1", "-f", "-"]
    pod = yaml.safe_load(apply["stdin"])
    assert pod["metadata"] == {"name": name, "labels": {"app.kubernetes.io/name": "load", "role": "client"}}
    assert name.startswith("load-") and pod["spec"]["restartPolicy"] == "Never"
    (c,) = pod["spec"]["containers"]
    assert c["image"] == "curlimages/curl:8.11.1" and c["command"][:2] == ["sh", "-c"]
    script = c["command"][2]
    assert "end=$(( $(date +%s) + 20 ))" in script and "for i in $(seq 4); do worker & done" in script
    assert "curl -s -o /dev/null -m 3 -w '%{http_code}\\n' \"http://orders/healthz\"" in script
    assert "sleep 0.1" in script and script.endswith("wait\necho DONE\n")
    assert wait["args"] == ["wait", "-n", "ns1", f"pod/{name}", "--for=condition=Ready", "--timeout=120s"]


def test_curl_loop_result_counts_status_codes(tools):
    tools.answer("kubectl-logs--n", "200\n200\n503\n\n000\n200\nDONE\n")
    assert k8slesson.curl_loop_result("ns1", "load-abc", timeout=90) == \
        collections.Counter({"200": 3, "503": 1, "000": 1})
    wait, logs = tools.argv()
    assert wait == ["kubectl", "wait", "-n", "ns1", "pod/load-abc", "--for=jsonpath={.status.phase}=Succeeded",
                    "--timeout=90s"]
    assert logs == ["kubectl", "logs", "-n", "ns1", "load-abc"]


def test_curl_loop_result_fails_when_the_loops_did_not_finish(tools):
    tools.answer("kubectl-logs--n", "200\n200\n")
    with pytest.raises(AssertionError, match="load pod load-abc did not finish its loops:\n200\n200"):
        k8slesson.curl_loop_result("ns1", "load-abc")


def test_curl_once(tools):
    tools.answer("kubectl-run", rc=28)
    assert k8slesson.curl_once("ns1", "http://orders/", labels={"a": "b"}, timeout_s=2) == 28
    args = tools.calls()[0]["args"]
    assert "--labels" in args and "a=b" in args and args[-3:] == ["-m", "2", "http://orders/"]


def test_http_probe_reads_the_result_line_and_deletes_its_pod(tools):
    tools.answer("kubectl-logs--n", "some noise\nresult 000 28\n")
    assert k8slesson.http_probe("ns1", "http://orders/", labels={"role": "blocked"}, timeout_s=4) == ("000", 28)
    apply, wait, logs, delete = tools.calls()
    pod = yaml.safe_load(apply["stdin"])
    name = pod["metadata"]["name"]
    assert name.startswith("probe-")
    assert pod["metadata"]["labels"] == {"app.kubernetes.io/name": "probe", "role": "blocked"}
    assert pod["spec"]["automountServiceAccountToken"] is False
    assert pod["spec"]["containers"][0]["command"][2] == (
        'code=$(curl -s -o /dev/null -m 4 -w "%{http_code}" "http://orders/"); echo "result $code $?"')
    assert wait["args"][-2:] == ["--for=jsonpath={.status.phase}=Succeeded", "--timeout=120s"]
    assert logs["args"] == ["logs", "-n", "ns1", name]
    assert delete["args"] == ["delete", "pod", "-n", "ns1", name, "--wait=false"]


def test_http_probe_fails_without_a_result_and_still_deletes_its_pod(tools):
    tools.answer("kubectl-logs--n", "curl: not found\n")
    with pytest.raises(AssertionError, match="printed no result:\ncurl: not found"):
        k8slesson.http_probe("ns1", "http://orders/")
    assert tools.argv()[-1][:2] == ["kubectl", "delete"]


def test_http_probe_deletes_its_pod_when_waiting_fails(tools):
    tools.answer("kubectl-wait", rc=1, err="timed out waiting for the condition\n")
    with pytest.raises(AssertionError, match="timed out waiting for the condition"):
        k8slesson.http_probe("ns1", "http://orders/")
    assert [a[1] for a in tools.argv()] == ["apply", "wait", "delete"]
