"""Integration test for the hooks lesson on kind: the migration Job finishes before any new pod is created.

Author: Animesh Kumar Dubey

1. install the database (release db) and the service (release orders): the
   pre-install hook creates the schema before the Deployment exists;
2. upgrade to v2 with migration 003: the pre-upgrade hook adds a column, and
   only after the Job completed does Helm apply the new pod template;
3. upgrade again with nothing new: the Job runs and applies nothing.
"""

import uuid
from datetime import datetime
from pathlib import Path

import helmkit
from testkit import http, kubectl, kubectl_json, namespace, port_forward, require_cluster, wait_http

LESSON = Path(__file__).resolve().parents[2]
ORDERS = LESSON / "charts" / "orders"
POSTGRES = LESSON / "charts" / "postgres"


def ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def psql(ns: str, query: str) -> str:
    return kubectl("exec", "-n", ns, "db-postgres-0", "--", "psql", "-U", "orders", "-d", "orders",
                   "-tAq", "-c", query).stdout.strip()


def job(ns: str) -> dict:
    return kubectl_json("get", "job/orders-migrate", "-n", ns)


def newest_replicaset_pods(ns: str) -> list[dict]:
    rss = kubectl_json("get", "rs", "-n", ns, "-l", "app.kubernetes.io/instance=orders")["items"]
    newest = max(rss, key=lambda r: int(r["metadata"]["annotations"]["deployment.kubernetes.io/revision"]))
    pods = kubectl_json("get", "pods", "-n", ns, "-l", "app.kubernetes.io/component=api")["items"]
    return [p for p in pods if p["metadata"]["ownerReferences"][0]["name"] == newest["metadata"]["name"]]


def api(ns: str, method: str, path: str, body=None):
    with port_forward(ns, "svc/orders", 80) as port:
        wait_http(f"http://127.0.0.1:{port}/healthz/ready", timeout=90)
        return http(method, f"http://127.0.0.1:{port}{path}", body)


def test_migration_hook_runs_before_pods_roll():
    require_cluster()
    with namespace("h04") as ns:
        helmkit.helm("install", "db", POSTGRES, "-n", ns, "--set", f"auth.password={uuid.uuid4().hex}",
                     "--wait", "--timeout", "5m")
        helmkit.helm("install", "orders", ORDERS, "-n", ns, "--set", "database.existingSecret=db-postgres",
                     "--wait", "--timeout", "8m")

        j = job(ns)
        assert j["status"].get("succeeded") == 1
        logs = kubectl("logs", "-n", ns, "job/orders-migrate").stdout
        assert "migrations: 2 applied, 0 already present" in logs
        assert psql(ns, "SELECT count(*) FROM schema_migrations") == "2"
        status, created = api(ns, "POST", "/orders", {"item": "book", "quantity": 2})
        assert status == 201
        assert api(ns, "GET", "/version")[1]["store"] == "postgres"

        helmkit.helm("upgrade", "orders", ORDERS, "-n", ns, "--reuse-values",
                     "-f", LESSON / "examples" / "values-v2.yaml", "--wait", "--timeout", "8m")
        j = job(ns)
        finished = ts(j["status"]["completionTime"])
        new_pods = newest_replicaset_pods(ns)
        assert new_pods, "the upgrade must have created a new ReplicaSet"
        for pod in new_pods:
            assert ts(pod["metadata"]["creationTimestamp"]) >= finished, \
                f"{pod['metadata']['name']} was created before the migration finished"
        assert "applied 003_orders_note" in kubectl("logs", "-n", ns, "job/orders-migrate").stdout
        assert psql(ns, "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_name = 'orders' AND column_name = 'note'") == "1"
        assert api(ns, "GET", "/version")[1]["version"] == "v2"
        assert api(ns, "GET", f"/orders/{created['id']}")[1]["item"] == "book", "data survives the upgrade"

        helmkit.helm("upgrade", "orders", ORDERS, "-n", ns, "--reuse-values", "--wait", "--timeout", "8m")
        assert "migrations: 0 applied, 3 already present" in kubectl("logs", "-n", ns, "job/orders-migrate").stdout
        assert [h["status"] for h in helmkit.history("orders", ns)] == ["superseded", "superseded", "deployed"]

        helmkit.helm("uninstall", "orders", "-n", ns, "--wait")
        helmkit.helm("uninstall", "db", "-n", ns, "--wait")
