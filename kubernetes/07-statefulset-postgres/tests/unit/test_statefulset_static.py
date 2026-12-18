"""Lesson 07 unit tests: StatefulSet identity, storage, probes and how orders finds the database.

Author: Animesh Kumar Dubey
"""

import re
from pathlib import Path

import k8slesson as kl
from testkit import one

LESSON = Path(__file__).resolve().parents[2]


def docs():
    return kl.docs(LESSON / "k8s")


def test_kubeconform_strict():
    print(kl.kubeconform(kl.build(LESSON / "k8s")))


def test_headless_service_governs_the_statefulset():
    d = docs()
    sts, svc = one(d, "StatefulSet", "postgres"), one(d, "Service", "postgres")
    assert svc["spec"]["clusterIP"] == "None"
    assert sts["spec"]["serviceName"] == svc["metadata"]["name"]
    assert svc["spec"]["selector"].items() <= sts["spec"]["template"]["metadata"]["labels"].items()


def test_each_pod_gets_its_own_retained_volume():
    sts = one(docs(), "StatefulSet", "postgres")
    (claim,) = sts["spec"]["volumeClaimTemplates"]
    assert claim["metadata"]["name"] == "data"
    assert claim["spec"]["accessModes"] == ["ReadWriteOnce"]
    assert claim["spec"]["storageClassName"] == "standard"  # kind's default (local-path)
    assert claim["spec"]["resources"]["requests"]["storage"] == "1Gi"
    assert sts["spec"]["persistentVolumeClaimRetentionPolicy"] == {"whenDeleted": "Retain", "whenScaled": "Retain"}
    mounts = {m["name"]: m["mountPath"] for m in kl.containers(sts)[0]["volumeMounts"]}
    env = {e["name"]: e["value"] for e in kl.containers(sts)[0]["env"]}
    assert env["PGDATA"].startswith(mounts["data"] + "/"), "PGDATA must be a sub-directory of the volume"


def test_postgres_image_is_pinned_and_probed_with_pg_isready():
    c = kl.containers(one(docs(), "StatefulSet", "postgres"))[0]
    assert re.fullmatch(r"postgres:17\.\d+-alpine", c["image"]), c["image"]
    for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
        assert c[probe]["exec"]["command"][0] == "pg_isready"


def test_database_url_uses_the_secret_and_the_stable_pod_name():
    d = docs()
    secret = next(x for x in d if x["kind"] == "Secret")
    c = kl.containers(one(d, "Deployment", "orders"))[0]
    names = [e["name"] for e in c["env"]]
    assert names.index("POSTGRES_PASSWORD") < names.index("DATABASE_URL"), "$(VAR) only sees earlier variables"
    pw = c["env"][0]["valueFrom"]["secretKeyRef"]
    assert pw == {"name": secret["metadata"]["name"], "key": "POSTGRES_PASSWORD"}
    url = c["env"][1]["value"]
    assert url == "postgres://orders:$(POSTGRES_PASSWORD)@postgres-0.postgres:5432/orders?sslmode=disable"
    assert "orders-dev-only" not in str(c)


def test_both_run_non_root_with_read_only_root():
    for kind, name in (("StatefulSet", "postgres"), ("Deployment", "orders")):
        doc = one(docs(), kind, name)
        assert kl.pod_spec(doc)["securityContext"]["runAsNonRoot"] is True
        assert kl.containers(doc)[0]["securityContext"]["readOnlyRootFilesystem"] is True
