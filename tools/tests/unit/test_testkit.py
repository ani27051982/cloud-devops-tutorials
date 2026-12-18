"""The shared test kit: every helper, run against stand-in docker/kubectl/kind commands.

Author: Animesh Kumar Dubey

The helpers are thin wrappers around real CLIs, so these tests put small
stand-ins called ``docker``, ``kubectl`` and ``kind`` first on ``PATH``. Each
stand-in records its arguments (and stdin) in a log and answers from files the
test writes, which shows exactly which command line each helper builds.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

import testkit

STAND_IN = r'''#!{python}
import json, os, socket, sys, time
from pathlib import Path

name = Path(sys.argv[0]).name
args = sys.argv[1:]
state = Path(os.environ["STUB_DIR"])
stdin = sys.stdin.read() if "-" in args else ""  # only "-f -" feeds stdin
with open(state / "calls.jsonl", "a") as log:
    log.write(json.dumps({{"tool": name, "args": args, "stdin": stdin}}) + "\n")

if name == "kubectl" and args[:1] == ["port-forward"]:
    if (state / "pf-fails").exists():
        print("error: pod not found")
        sys.exit(1)
    local = int(args[-1].split(":")[0])
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", local))
    srv.listen()
    time.sleep(60)

key = "-".join([name, *args[:1]])
out = state / (key + ".out")
if out.exists():
    sys.stdout.write(out.read_text())
rc = state / (key + ".rc")
sys.exit(int(rc.read_text()) if rc.exists() else 0)
'''


class StandIns:
    def __init__(self, root: Path):
        self.dir = root
        self.bin = root / "bin"
        self.bin.mkdir()
        for tool in ("docker", "kubectl", "kind"):
            p = self.bin / tool
            p.write_text(STAND_IN.format(python=sys.executable))
            p.chmod(0o755)

    def answer(self, key: str, out: str = "", rc: int = 0) -> None:
        (self.dir / f"{key}.out").write_text(out)
        (self.dir / f"{key}.rc").write_text(str(rc))

    def calls(self) -> list[dict]:
        log = self.dir / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def argv(self) -> list[list[str]]:
        return [[c["tool"], *c["args"]] for c in self.calls()]


@pytest.fixture
def tools(tmp_path, monkeypatch):
    s = StandIns(tmp_path)
    monkeypatch.setenv("STUB_DIR", str(tmp_path))
    monkeypatch.setenv("PATH", f"{s.bin}{os.pathsep}{os.environ['PATH']}")
    return s


# ---------------------------------------------------------------------------
# tools and shell
# ---------------------------------------------------------------------------
def test_need_returns_the_path_of_an_installed_tool(tools):
    assert testkit.need("kubectl") == str(tools.bin / "kubectl")


def test_need_skips_on_a_laptop_and_fails_in_ci(monkeypatch):
    monkeypatch.setattr(testkit, "IN_CI", False)
    with pytest.raises(pytest.skip.Exception, match="no-such-tool-cdt is not installed"):
        testkit.need("no-such-tool-cdt")
    monkeypatch.setattr(testkit, "IN_CI", True)
    with pytest.raises(pytest.fail.Exception, match=r"not installed \(CI must install it\)"):
        testkit.need("no-such-tool-cdt")


def test_need_never_returns_without_a_tool(monkeypatch):
    # a pytest whose skip() did not raise must still not hand back a missing tool
    monkeypatch.setattr(testkit, "IN_CI", False)
    monkeypatch.setattr(testkit.pytest, "skip", lambda msg: None)
    with pytest.raises(AssertionError, match="unreachable"):
        testkit.need("no-such-tool-cdt")


def test_sh_runs_lists_and_shell_strings_with_env_and_input(tmp_path):
    p = testkit.sh([sys.executable, "-c", "import os,sys; print(os.environ['CDT_X'], sys.stdin.read())"],
                   env={"CDT_X": "hello"}, input="from-stdin")
    assert p.returncode == 0 and p.stdout.strip() == "hello from-stdin"
    p = testkit.sh("pwd && echo $CDT_Y", cwd=tmp_path, env={"CDT_Y": "shell"})
    assert p.stdout.split() == [str(tmp_path), "shell"]


def test_sh_raises_with_the_command_and_its_output_when_it_fails():
    with pytest.raises(AssertionError) as e:
        testkit.sh([sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"])
    msg = str(e.value)
    assert msg.startswith("command failed (3): ") and "--- stdout\nout\n" in msg and "--- stderr\nerr\n" in msg
    with pytest.raises(AssertionError, match=r"command failed \(2\): exit 2"):
        testkit.sh("exit 2")
    assert testkit.sh("exit 4", check=False).returncode == 4


def test_free_port_is_a_port_that_can_be_bound():
    port = testkit.free_port()
    assert 0 < port < 65536
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code: int, body: str):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        routes = {"/ok": (200, "fine"), "/created": (201, "made"), "/down": (503, "not ready"),
                  "/json": (200, '{"a": 1}')}
        self._send(*routes.get(self.path, (404, "nope")))

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if self.path == "/echo":
            self._send(200, json.dumps({"got": json.loads(body), "ct": self.headers["Content-Type"],
                                        "x": self.headers.get("X-Test")}))
        else:
            self._send(422, "bad input")


@pytest.fixture
def server():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def test_wait_http_returns_the_answer_with_the_wanted_status(server):
    assert testkit.wait_http(server + "/ok") == (200, "fine")
    assert testkit.wait_http(server + "/down", status=503) == (503, "not ready")
    assert testkit.wait_http(server + "/down", status=None) == (503, "not ready")
    assert testkit.wait_http(server + "/created", status=None) == (201, "made")


def test_wait_http_gives_up_with_the_last_status_it_saw(server):
    with pytest.raises(AssertionError, match=r"did not answer in 0.6s \(last: status 201\)"):
        testkit.wait_http(server + "/created", timeout=0.6)
    with pytest.raises(AssertionError, match=r"\(last: status 503\)"):
        testkit.wait_http(server + "/down", timeout=0.6)


def test_wait_http_gives_up_when_nothing_listens():
    url = f"http://127.0.0.1:{testkit.free_port()}/ok"
    with pytest.raises(AssertionError, match=r"did not answer in 0.6s \(last: .*refused"):
        testkit.wait_http(url, timeout=0.6)


def test_http_sends_json_and_parses_json_or_text(server):
    code, body = testkit.http("POST", server + "/echo", {"n": 2}, headers={"X-Test": "yes"})
    assert code == 200 and body == {"got": {"n": 2}, "ct": "application/json", "x": "yes"}
    assert testkit.http("GET", server + "/json") == (200, {"a": 1})
    assert testkit.http("GET", server + "/ok") == (200, "fine")
    assert testkit.http("GET", server + "/missing") == (404, "nope")
    assert testkit.http("POST", server + "/other", {}) == (422, "bad input")


# ---------------------------------------------------------------------------
# files
# ---------------------------------------------------------------------------
def test_load_docs_reads_files_and_folders_and_skips_empty_documents(tmp_path):
    (tmp_path / "b.yaml").write_text("kind: Service\nmetadata: {name: web}\n---\n---\nkind: Deployment\n"
                                     "metadata: {name: web}\n")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.yml").write_text("kind: ConfigMap\nmetadata: {name: cfg}\n")
    (tmp_path / "notes.txt").write_text("kind: Ignored\n")
    docs = testkit.load_docs(tmp_path)
    assert [d["kind"] for d in docs] == ["Service", "Deployment", "ConfigMap"]
    assert [d["kind"] for d in testkit.load_docs(tmp_path / "sub" / "a.yml", str(tmp_path / "b.yaml"))] == \
        ["ConfigMap", "Service", "Deployment"]


def test_parse_by_kind_and_one():
    docs = testkit.parse_docs("kind: A\nmetadata: {name: x}\n---\nkind: B\nmetadata: {name: y}\n---\n"
                              "kind: B\nmetadata: {name: z}\n")
    assert len(docs) == 3
    assert [d["metadata"]["name"] for d in testkit.by_kind(docs, "B")] == ["y", "z"]
    assert testkit.one(docs, "A")["metadata"]["name"] == "x"
    assert testkit.one(docs, "B", "z")["metadata"]["name"] == "z"
    with pytest.raises(AssertionError, match="expected one B , found 2"):
        testkit.one(docs, "B")
    with pytest.raises(AssertionError, match="expected one C q, found 0"):
        testkit.one(docs, "C", "q")


def test_golden_writes_compares_and_reports_changes(tmp_path, monkeypatch):
    test_file = str(tmp_path / "regression" / "test_x.py")
    gdir = tmp_path / "regression" / "golden"
    with pytest.raises(AssertionError, match="missing golden file .*out.json; run with UPDATE_GOLDEN=1"):
        testkit.golden(test_file, "out.json", {"b": 1, "a": [1, 2]})
    monkeypatch.setenv("UPDATE_GOLDEN", "1")
    testkit.golden(test_file, "out.json", {"b": 1, "a": [1, 2]})
    testkit.golden(test_file, "out.txt", "plain text\n")
    assert (gdir / "out.json").read_text() == '{\n  "a": [\n    1,\n    2\n  ],\n  "b": 1\n}\n'
    assert (gdir / "out.txt").read_text() == "plain text\n"
    monkeypatch.delenv("UPDATE_GOLDEN")
    testkit.golden(test_file, "out.json", {"a": [1, 2], "b": 1})
    testkit.golden(test_file, "out.txt", "plain text\n")
    with pytest.raises(AssertionError, match="out.txt changed; review the diff"):
        testkit.golden(test_file, "out.txt", "other text\n")


# ---------------------------------------------------------------------------
# Docker
# ---------------------------------------------------------------------------
def test_docker_build_builds_the_full_command_line(tools, monkeypatch):
    monkeypatch.delenv("CDT_LOCAL_PROXY", raising=False)
    assert testkit.docker_build("orders:t", "ctx") == "orders:t"
    testkit.docker_build("orders:t2", Path("ctx"), dockerfile="ctx/Dockerfile.alt", target="final",
                         build_args={"VERSION": "1.2.3", "GOFLAGS": "-trimpath"}, extra=["--pull"])
    assert tools.argv() == [
        ["docker", "build", "-t", "orders:t", "ctx"],
        ["docker", "build", "-t", "orders:t2", "-f", "ctx/Dockerfile.alt", "--target", "final",
         "--build-arg", "VERSION=1.2.3", "--build-arg", "GOFLAGS=-trimpath", "--pull", "ctx"],
    ]


def test_docker_build_failure_shows_the_output(tools):
    tools.answer("docker-build", "step 3 failed\n", rc=1)
    with pytest.raises(AssertionError, match="command failed \\(1\\): docker build -t bad:t ctx(.|\n)*step 3 failed"):
        testkit.docker_build("bad:t", "ctx")


def test_local_proxy_args_only_when_asked(monkeypatch):
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv("CDT_LOCAL_PROXY", raising=False)
    assert testkit._local_proxy_args() == []
    monkeypatch.setenv("CDT_LOCAL_PROXY", "1")
    assert testkit._local_proxy_args() == ["--network", "host"]
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:3128")
    monkeypatch.setenv("no_proxy", "localhost")
    assert testkit._local_proxy_args() == ["--network", "host", "--build-arg", "HTTPS_PROXY=http://proxy:3128",
                                           "--build-arg", "no_proxy=localhost"]


def test_image_inspect_and_size(tools):
    tools.answer("docker-image", json.dumps([{"Id": "sha256:abc", "Size": 10_900_000}]))
    assert testkit.image_inspect("orders:t")["Id"] == "sha256:abc"
    assert testkit.image_size_mb("orders:t") == pytest.approx(10.9)
    assert tools.argv()[0] == ["docker", "image", "inspect", "orders:t"]


def test_docker_run_publishes_a_free_port_and_always_removes_the_container(tools):
    tools.answer("docker-run", "cid123\n")
    with testkit.docker_run("orders:t", port=8080, env={"A": "1", "B": "2"}, args=["--read-only"],
                            name="web", cmd=["serve", "--fast"]) as c:
        assert c["id"] == "cid123" and c["name"] == "web" and isinstance(c["port"], int)
        host_port = c["port"]
    assert tools.argv() == [
        ["docker", "run", "-d", "--name", "web", "-p", f"127.0.0.1:{host_port}:8080", "-e", "A=1", "-e", "B=2",
         "--read-only", "orders:t", "serve", "--fast"],
        ["docker", "rm", "-f", "web"],
    ]


def test_docker_run_without_a_port_gets_a_generated_name_and_cleans_up_after_a_failure(tools):
    tools.answer("docker-run", "cid9\n")
    tools.answer("docker-rm", "", rc=1)  # a container that is already gone does not fail the test
    with pytest.raises(RuntimeError, match="boom"):
        with testkit.docker_run("busybox") as c:
            assert c["port"] is None and c["name"].startswith("cdt-") and len(c["name"]) == 12
            raise RuntimeError("boom")
    run, rm = tools.argv()
    assert run == ["docker", "run", "-d", "--name", c["name"], "busybox"]
    assert rm == ["docker", "rm", "-f", c["name"]]


def test_docker_logs_joins_stdout_and_stderr(tools):
    tools.answer("docker-logs", "line one\n", rc=1)
    assert testkit.docker_logs("web") == "line one\n"
    assert tools.argv() == [["docker", "logs", "web"]]


# ---------------------------------------------------------------------------
# Kubernetes
# ---------------------------------------------------------------------------
def test_kubectl_and_kubectl_json(tools):
    tools.answer("kubectl-get", json.dumps({"kind": "Pod", "metadata": {"name": "p"}}))
    assert testkit.kubectl_json("get", "pod", "p")["metadata"]["name"] == "p"
    assert testkit.kubectl("apply", "-f", "-", input="kind: X\n").returncode == 0
    tools.answer("kubectl-delete", "not found\n", rc=1)
    assert testkit.kubectl("delete", "pod", "q", check=False).returncode == 1
    calls = tools.calls()
    assert [c["args"] for c in calls] == [["get", "pod", "p", "-o", "json"], ["apply", "-f", "-"],
                                          ["delete", "pod", "q"]]
    assert calls[1]["stdin"] == "kind: X\n"


def test_kind_cluster_name_comes_from_the_environment(monkeypatch):
    monkeypatch.delenv("KIND_CLUSTER", raising=False)
    assert testkit.kind_cluster_name() == "cdt"
    monkeypatch.setenv("KIND_CLUSTER", "other")
    assert testkit.kind_cluster_name() == "other"


def test_require_cluster(tools, monkeypatch):
    monkeypatch.setenv("KIND_CLUSTER", "lab")
    assert testkit.require_cluster() == "lab"
    tools.answer("kubectl-cluster-info", "", rc=1)
    monkeypatch.setattr(testkit, "IN_CI", False)
    with pytest.raises(pytest.skip.Exception, match="no Kubernetes cluster; run `make cluster`"):
        testkit.require_cluster()
    monkeypatch.setattr(testkit, "IN_CI", True)
    with pytest.raises(pytest.fail.Exception, match="no Kubernetes cluster"):
        testkit.require_cluster()


def test_kind_load(tools, monkeypatch):
    monkeypatch.delenv("KIND_CLUSTER", raising=False)
    testkit.kind_load("orders:t")
    testkit.kind_load("orders:t", cluster="other")
    assert tools.argv() == [["kind", "load", "docker-image", "orders:t", "--name", "cdt"],
                            ["kind", "load", "docker-image", "orders:t", "--name", "other"]]


def test_namespace_is_created_and_deleted_without_waiting(tools):
    with pytest.raises(RuntimeError):
        with testkit.namespace("np") as ns:
            assert ns.startswith("np-") and len(ns) == 9
            raise RuntimeError("test failed inside")
    assert tools.argv() == [["kubectl", "create", "namespace", ns],
                            ["kubectl", "delete", "namespace", ns, "--wait=false"]]


def test_apply_apply_text_rollout_and_wait_for(tools):
    testkit.apply("ns1", "a.yaml", Path("b.yaml"))
    testkit.apply("ns1", "overlay", kustomize=True)
    testkit.apply_text("ns1", "kind: ConfigMap\n")
    testkit.rollout("ns1", "deployment/orders")
    testkit.wait_for("ns1", "pod/x", "condition=Ready", timeout="30s")
    calls = tools.calls()
    assert [c["args"] for c in calls] == [
        ["apply", "-n", "ns1", "-f", "a.yaml"],
        ["apply", "-n", "ns1", "-f", "b.yaml"],
        ["apply", "-n", "ns1", "-k", "overlay"],
        ["apply", "-n", "ns1", "-f", "-"],
        ["rollout", "status", "-n", "ns1", "deployment/orders", "--timeout=180s"],
        ["wait", "-n", "ns1", "pod/x", "--for=condition=Ready", "--timeout=30s"],
    ]
    assert calls[3]["stdin"] == "kind: ConfigMap\n"


def test_port_forward_yields_a_local_port_that_accepts_connections(tools):
    with testkit.port_forward("ns1", "svc/orders", 80) as local:
        with socket.create_connection(("127.0.0.1", local), timeout=2):
            pass
    assert tools.argv() == [["kubectl", "port-forward", "-n", "ns1", "svc/orders", f"{local}:80"]]


def test_port_forward_reports_why_it_exited(tools):
    (tools.dir / "pf-fails").write_text("")
    with pytest.raises(AssertionError, match="port-forward exited: error: pod not found"):
        with testkit.port_forward("ns1", "pod/gone", 8080):
            pass


def test_kubectl_run_curl_returns_curls_exit_code(tools):
    tools.answer("kubectl-run", "", rc=28)
    assert testkit.kubectl_run_curl("ns1", "http://orders/healthz", labels={"app": "client", "tier": "x"},
                                    timeout_s=3) == 28
    tools.answer("kubectl-run", "", rc=0)
    assert testkit.kubectl_run_curl("ns1", "http://orders/") == 0
    first, second = (c["args"] for c in tools.calls())
    name = first[1]
    assert name.startswith("curl-") and first == [
        "run", name, "-n", "ns1", "--rm", "-i", "--restart=Never", "--image=curlimages/curl:8.11.1",
        "--labels", "app=client,tier=x", "--command", "--", "curl", "-s", "-o", "/dev/null", "-m", "3",
        "http://orders/healthz"]
    assert "--labels" not in second and second[-3:] == ["-m", "5", "http://orders/"]
