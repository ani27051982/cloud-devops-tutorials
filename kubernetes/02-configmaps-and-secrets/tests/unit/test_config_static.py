"""Lesson 02 unit tests: generated names, immutability, references and file permissions.

Author: Animesh Kumar Dubey
"""

import re
import shutil
from pathlib import Path

import k8slesson as kl
from testkit import by_kind, one

LESSON = Path(__file__).resolve().parents[2]
K8S, BROKEN = LESSON / "k8s", LESSON / "broken"
HASHED = re.compile(r"^(orders-env|orders-files|orders-token)-[a-z0-9]{10}$")


def test_kubeconform_strict():
    print(kl.kubeconform(kl.build(K8S)))
    print(kl.kubeconform(kl.build(BROKEN)))


def test_generated_objects_are_hash_named_and_immutable():
    docs = kl.docs(K8S)
    generated = by_kind(docs, "ConfigMap") + by_kind(docs, "Secret")
    assert len(generated) == 3
    for d in generated:
        assert HASHED.match(d["metadata"]["name"]), d["metadata"]["name"]
        assert d["immutable"] is True


def test_deployment_references_the_hashed_names():
    docs = kl.docs(K8S)
    names = {d["metadata"]["name"] for d in by_kind(docs, "ConfigMap") + by_kind(docs, "Secret")}
    spec = kl.pod_spec(one(docs, "Deployment", "orders"))
    refs = {spec["containers"][0]["envFrom"][0]["configMapRef"]["name"]}
    for v in spec["volumes"]:
        refs.add(v.get("configMap", {}).get("name") or v["secret"]["secretName"])
    assert refs == names


def test_changing_greeting_changes_the_pod_template(tmp_path):
    """The whole mechanism, offline: one changed value gives a new name and so a new template."""
    copy = kl.copy_lesson_dir(K8S, tmp_path / "k8s")
    env = copy / "config" / "orders.env"
    env.write_text(env.read_text().replace("GREETING=hello", "GREETING=hola"))
    before, after = one(kl.docs(K8S), "Deployment"), one(kl.docs(copy), "Deployment")
    ref = lambda d: kl.pod_spec(d)["containers"][0]["envFrom"][0]["configMapRef"]["name"]  # noqa: E731
    assert ref(before) != ref(after)
    assert ref(before).rsplit("-", 1)[0] == ref(after).rsplit("-", 1)[0] == "orders-env"
    # only the env ConfigMap changed: the files and the token keep their names
    vols = lambda d: kl.pod_spec(d)["volumes"]  # noqa: E731
    assert vols(before) == vols(after)
    shutil.rmtree(copy)


def test_token_is_a_read_only_file_never_printed():
    dep = one(kl.docs(K8S), "Deployment", "orders")
    spec = kl.pod_spec(dep)
    token = next(v for v in spec["volumes"] if "secret" in v)
    assert token["secret"]["defaultMode"] == 0o440
    assert spec["securityContext"]["fsGroup"] == 65532
    for c in spec["containers"] + spec["initContainers"]:
        for m in c["volumeMounts"]:
            assert m["readOnly"] is True
        assert not any("secretKeyRef" in str(e) for e in c.get("env", [])), "the token is a file, not an env var"
    script = spec["initContainers"][0]["command"][-1]
    assert "cat /var/run/secrets" not in script and "wc -c" in script


def test_reader_is_a_native_sidecar():
    spec = kl.pod_spec(one(kl.docs(K8S), "Deployment", "orders"))
    reader = spec["initContainers"][0]
    assert (reader["name"], reader["restartPolicy"], reader["image"]) == ("config-reader", "Always", "busybox:1.37.0")


def test_env_file_only_sets_variables_of_the_contract():
    contract = {"PORT", "APP_VERSION", "GREETING", "STARTUP_DELAY_SECONDS", "DRAIN_DELAY_SECONDS",
                "SHUTDOWN_GRACE_SECONDS", "DATABASE_URL"}
    cm = next(d for d in by_kind(kl.docs(K8S), "ConfigMap") if d["metadata"]["name"].startswith("orders-env-"))
    assert set(cm["data"]) <= contract


def test_broken_variant_is_mutable_and_fixed_name():
    cm = one(kl.docs(BROKEN), "ConfigMap", "orders-plain")
    assert "immutable" not in cm
