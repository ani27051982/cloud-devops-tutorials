"""Lesson 10 unit tests: schema checks and a small NetworkPolicy evaluator run over the lesson's policies.

Author: Animesh Kumar Dubey

The evaluator implements the parts of NetworkPolicy semantics this lesson uses
(matchLabels pod and namespace selectors, ports, additive policies, both
directions needed) so the expected allow/deny matrix is checked without a cluster.
"""

from pathlib import Path

import pytest

import k8slesson as kl
from testkit import by_kind, one

LESSON = Path(__file__).resolve().parents[2]
NS = "shop"


def policies() -> list[dict]:
    return by_kind(kl.docs(LESSON / "k8s"), "NetworkPolicy")


def matches(selector: dict, labels: dict) -> bool:
    assert set(selector) <= {"matchLabels"}, "the evaluator only knows matchLabels"
    return all(labels.get(k) == v for k, v in selector.get("matchLabels", {}).items())


def peer_matches(peer: dict, pod: dict, policy_ns: str) -> bool:
    if "namespaceSelector" in peer:
        ns_labels = {"kubernetes.io/metadata.name": pod["ns"]}
        if not matches(peer["namespaceSelector"], ns_labels):
            return False
    elif pod["ns"] != policy_ns:
        return False  # a podSelector alone means "in the policy's namespace"
    return matches(peer.get("podSelector", {}), pod["labels"])


def port_matches(rule: dict, port: int, proto: str) -> bool:
    ports = rule.get("ports")
    return not ports or any(p.get("protocol", "TCP") == proto and p["port"] == port for p in ports)


def direction_allows(pol_list, subject: dict, peer: dict, port: int, proto: str, kind: str) -> bool:
    key, peer_key = ("ingress", "from") if kind == "Ingress" else ("egress", "to")
    selecting = [p for p in pol_list if p["ns"] == subject["ns"] and kind in p["spec"]["policyTypes"]
                 and matches(p["spec"]["podSelector"], subject["labels"])]
    if not selecting:
        return True  # isolated only once some policy selects the pod for this direction
    return any(port_matches(rule, port, proto) and any(peer_matches(x, peer, pol["ns"]) for x in rule[peer_key])
               for pol in selecting for rule in pol["spec"].get(key, []))


def allowed(src: dict, dst: dict, port: int, proto: str = "TCP") -> bool:
    pol_list = [{**p, "ns": NS} for p in policies()]
    return (direction_allows(pol_list, src, dst, port, proto, "Egress")
            and direction_allows(pol_list, dst, src, port, proto, "Ingress"))


ORDERS = {"ns": NS, "labels": {"app.kubernetes.io/name": "orders"}}
CLIENT = {"ns": NS, "labels": {"orders-client": "true"}}
STRANGER = {"ns": NS, "labels": {"app.kubernetes.io/name": "probe"}}
FOREIGN_CLIENT = {"ns": "elsewhere", "labels": {"orders-client": "true"}}
FOREIGN_ORDERS = {"ns": "elsewhere", "labels": {"app.kubernetes.io/name": "orders"}}
DNS = {"ns": "kube-system", "labels": {"k8s-app": "kube-dns"}}


def test_kubeconform_strict():
    print(kl.kubeconform(kl.build(LESSON / "k8s")))


def test_default_deny_selects_every_pod_in_both_directions_with_no_rules():
    deny = one(policies(), "NetworkPolicy", "default-deny")["spec"]
    assert deny == {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]}


@pytest.mark.parametrize("src,dst,port,proto,expected", [
    (CLIENT, ORDERS, 8080, "TCP", True),
    (STRANGER, ORDERS, 8080, "TCP", False),
    (FOREIGN_CLIENT, ORDERS, 8080, "TCP", False),        # ingress rule is same-namespace only
    (CLIENT, FOREIGN_ORDERS, 8080, "TCP", False),         # client egress is same-namespace only
    (CLIENT, ORDERS, 9090, "TCP", False),                 # only the app port
    (ORDERS, CLIENT, 8080, "TCP", False),                 # orders may not call out
    (STRANGER, DNS, 53, "UDP", True),                     # every pod keeps DNS
    (ORDERS, DNS, 53, "TCP", True),
    (STRANGER, {"ns": "kube-system", "labels": {"k8s-app": "metrics-server"}}, 53, "UDP", False),
], ids=["client-ok", "stranger", "foreign-client", "client-egress-out", "other-port", "orders-out",
        "dns-udp", "dns-tcp", "not-dns"])
def test_policy_matrix(src, dst, port, proto, expected):
    assert allowed(src, dst, port, proto) is expected


def test_allow_rules_match_the_real_pod_labels_and_port():
    docs = kl.docs(LESSON / "k8s")
    deploy = one(docs, "Deployment", "orders")
    labels = deploy["spec"]["template"]["metadata"]["labels"]
    port = kl.containers(deploy)[0]["ports"][0]["containerPort"]
    ingress = one(docs, "NetworkPolicy", "orders-allow-clients")["spec"]
    assert matches(ingress["podSelector"], labels), "the allow policy must select the orders pods"
    assert ingress["ingress"][0]["ports"] == [{"protocol": "TCP", "port": port}]
    egress = one(docs, "NetworkPolicy", "orders-clients-egress")["spec"]
    assert matches(egress["egress"][0]["to"][0]["podSelector"], labels)
    svc = one(docs, "Service", "orders")["spec"]["ports"][0]
    assert svc["port"] != port, "the policy names the pod port, not the Service port (traffic is matched after DNAT)"


def test_dns_rule_is_one_peer_with_both_selectors():
    # Two list items (namespaceSelector, podSelector) would mean "anything in kube-system OR any
    # kube-dns-labelled pod in this namespace"; one item with both keys means "kube-dns in kube-system".
    rule = one(policies(), "NetworkPolicy", "allow-dns-egress")["spec"]["egress"][0]
    assert len(rule["to"]) == 1 and set(rule["to"][0]) == {"namespaceSelector", "podSelector"}
    assert {(p["protocol"], p["port"]) for p in rule["ports"]} == {("UDP", 53), ("TCP", 53)}
