"""Unit tests for the hooks lesson: hook annotations and weights, the Job's safety settings, the migration files.

Author: Animesh Kumar Dubey
"""

import re
from pathlib import Path

import helmkit
from testkit import one, sh

LESSON = Path(__file__).resolve().parents[2]
ORDERS = LESSON / "charts" / "orders"
POSTGRES = LESSON / "charts" / "postgres"
V2 = LESSON / "examples" / "values-v2.yaml"
SETS = {"database.existingSecret": "db-postgres"}


def docs(values=()):
    return helmkit.render_docs(ORDERS, release="orders", sets=SETS, values=values)


def test_both_charts_lint_and_pass_kubeconform():
    helmkit.lint(ORDERS, sets=SETS)
    helmkit.lint(POSTGRES, sets={"auth.password": "test"})
    for text in (helmkit.render(ORDERS, sets=SETS, values=[V2]),
                 helmkit.render(POSTGRES, sets={"auth.password": "test"})):
        assert "Invalid: 0, Errors: 0" in helmkit.kubeconform(text)


def test_hooks_run_before_install_and_upgrade_in_weight_order():
    d = docs()
    cm, job = one(d, "ConfigMap"), one(d, "Job")
    for obj in (cm, job):
        ann = obj["metadata"]["annotations"]
        assert ann["helm.sh/hook"] == "pre-install,pre-upgrade"
        assert ann["helm.sh/hook-delete-policy"] == "before-hook-creation"
    assert int(cm["metadata"]["annotations"]["helm.sh/hook-weight"]) < int(job["metadata"]["annotations"]["helm.sh/hook-weight"])
    assert "helm.sh/hook" not in one(d, "Deployment")["metadata"].get("annotations", {})


def test_job_fails_fast_and_never_restarts_forever():
    job = one(docs(), "Job")
    spec = job["spec"]
    assert spec["backoffLimit"] == 1
    assert spec["activeDeadlineSeconds"] == 300, "must be shorter than helm --timeout (8m in the tests)"
    pod = spec["template"]["spec"]
    assert pod["restartPolicy"] == "Never"
    c = pod["containers"][0]
    assert c["image"] == "postgres:17.12"
    assert c["command"] == ["sh", "/migrations/migrate.sh"]
    env = {e["name"]: e["valueFrom"]["secretKeyRef"]["key"] for e in c["env"] if "valueFrom" in e}
    assert env == {"PGHOST": "host", "PGPORT": "port", "PGUSER": "username",
                   "PGPASSWORD": "password", "PGDATABASE": "database"}


def test_configmap_holds_the_script_and_every_migration_in_order():
    data = one(docs(values=[V2]), "ConfigMap")["data"]
    assert data["migrate.sh"].startswith("#!/bin/sh")
    sql = [k for k in data if k.endswith(".sql")]
    assert sql == ["001_create_orders.sql", "002_orders_created_at_index.sql", "003_orders_note.sql"]
    for name in sql:
        assert re.fullmatch(r"\d{3}_[a-z0-9_]+\.sql", name)


def test_migration_001_matches_the_service_schema():
    service = (LESSON.parents[1] / "apps" / "orders" / "go" / "store.go").read_text()
    sql = (ORDERS / "migrations" / "001_create_orders.sql").read_text()
    norm = lambda s: re.sub(r"\s+", " ", s).replace("( ", "(").replace(" )", ")")
    for column in ["id BIGSERIAL PRIMARY KEY", "item TEXT NOT NULL", "quantity INT NOT NULL CHECK (quantity > 0)",
                   "created_at TIMESTAMPTZ NOT NULL DEFAULT now()"]:
        assert column in norm(service) and column in norm(sql), column


def test_new_migrations_are_additive():
    """Expand/contract: a migration that runs before the old pods are gone must not break them."""
    data = one(docs(values=[V2]), "ConfigMap")["data"]
    for name, sql in data.items():
        if name.endswith(".sql"):
            assert not re.search(r"\b(DROP|RENAME)\b", sql, flags=re.I), f"{name} is not backward compatible"


def test_deployment_reads_the_url_from_the_database_secret():
    dep = one(docs(), "Deployment")
    env = {e["name"]: e for e in dep["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env["DATABASE_URL"]["valueFrom"]["secretKeyRef"] == {"name": "db-postgres", "key": "url"}


def test_missing_secret_name_fails_with_a_clear_message():
    bad = helmkit.template(ORDERS, check=False)
    assert "database.existingSecret is required" in bad.stderr


def test_postgres_secret_url_escapes_the_password():
    secret = one(helmkit.render_docs(POSTGRES, release="db", namespace="shop",
                                     sets={"auth.password": "p@ss w+rd"}), "Secret")
    assert secret["stringData"]["url"] == (
        "postgres://orders:p%40ss%20w%2Brd@db-postgres.shop.svc.cluster.local:5432/orders?sslmode=disable")
    assert "auth.password is required" in helmkit.template(POSTGRES, check=False).stderr


def test_postgres_is_ready_only_when_it_answers_over_the_network():
    """The image's first-start setup runs on a server that listens on the Unix socket only: do not probe the socket."""
    docs_ = helmkit.render_docs(POSTGRES, release="db", sets={"auth.password": "test"})
    probe = one(docs_, "StatefulSet")["spec"]["template"]["spec"]["containers"][0]["readinessProbe"]
    assert "pg_isready -q -h 127.0.0.1" in probe["exec"]["command"][-1]


def test_migrate_script_is_valid_posix_sh():
    sh(["sh", "-n", str(ORDERS / "files" / "migrate.sh")])
