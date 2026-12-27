"""Check a topology, turn it into admin API requests, and create it (on the emulator or a project).

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import re

from google.api_core import exceptions as gexc
from google.protobuf import duration_pb2

FILTER_TERM = (r'attributes\.[A-Za-z0-9_.-]+\s*(?:!=|=)\s*"[^"]*"|attributes:[A-Za-z0-9_.-]+'
               r'|hasPrefix\(attributes\.[A-Za-z0-9_.-]+,\s*"[^"]*"\)')
FILTER_TOKEN = re.compile(rf'\s*(?:(?P<term>{FILTER_TERM})|(?P<op>AND|OR|NOT)\b|(?P<sign>[()-]))\s*')
FILTER_MAX_BYTES = 256


def seconds(text: str) -> int:
    if not re.fullmatch(r"\d+s", text):
        raise ValueError(f"duration must look like 600s: {text!r}")
    return int(text[:-1])


def filter_ok(expr: str) -> bool:
    """The subscription filter grammar's common forms, joined by AND / OR (not mixed without parentheses)."""
    tokens, at = [], 0
    while at < len(expr):
        m = FILTER_TOKEN.match(expr, at)
        if not m:
            return False
        tokens.append("term" if m["term"] else m["op"] or m["sign"])
        at = m.end()

    def group() -> bool:
        """One term, or several joined by the same operator; consumes its tokens."""
        joined = None
        while True:
            if tokens and tokens[0] in ("NOT", "-"):
                tokens.pop(0)
            first = tokens.pop(0) if tokens else None
            if first == "(":
                if not group() or not tokens or tokens.pop(0) != ")":
                    return False
            elif first != "term":
                return False
            if not tokens or tokens[0] == ")":
                return True
            op = tokens.pop(0)
            if op not in ("AND", "OR") or op != (joined or op):
                return False
            joined = op

    return len(expr.encode()) <= FILTER_MAX_BYTES and group() and not tokens


def check(cfg: dict) -> list[str]:
    out = []
    topics = {t["name"] for t in cfg["topics"]}
    subs = {s["name"]: s for s in cfg["subscriptions"]}
    p99 = cfg["processing"]["p99Seconds"]
    grants = {(g["role"], g["resource"]) for g in cfg.get("iam", [])}
    for s in cfg["subscriptions"]:
        n = s["name"]
        if s["topic"] not in topics:
            out.append(f"PS001 {n}: topic {s['topic']} is not defined")
        dl = s.get("deadLetterPolicy")
        dead_topics = {x.get("deadLetterPolicy", {}).get("deadLetterTopic") for x in cfg["subscriptions"]}
        if not dl and s["topic"] not in dead_topics:
            out.append(f"PS002 {n}: no dead-letter policy; a poison message is redelivered until retention ends")
        if dl:
            if not 5 <= dl["maxDeliveryAttempts"] <= 100:
                out.append(f"PS003 {n}: maxDeliveryAttempts {dl['maxDeliveryAttempts']} outside 5..100")
            if not any(x["topic"] == dl["deadLetterTopic"] for x in cfg["subscriptions"]):
                out.append(f"PS004 {n}: nothing subscribes to {dl['deadLetterTopic']}; dead-lettered messages are dropped")
            if ("roles/pubsub.publisher", dl["deadLetterTopic"]) not in grants or ("roles/pubsub.subscriber", n) not in grants:
                out.append(f"PS005 {n}: the Pub/Sub service agent needs publisher on {dl['deadLetterTopic']} and subscriber on {n}")
        if s.get("ackDeadlineSeconds", 10) < 2 * p99 and s["topic"] not in dead_topics:
            out.append(f"PS006 {n}: ack deadline {s.get('ackDeadlineSeconds', 10)} s < 2 x p99 processing ({p99} s): slow messages are redelivered while still in work")
        if dl and "retryPolicy" not in s:
            out.append(f"PS007 {n}: no retry policy; a nacked message comes back immediately")
        if s.get("expirationPolicy", {}).get("ttl", None) != "":
            out.append(f"PS008 {n}: expires after 31 days without subscribers (set expirationPolicy.ttl to \"\")")
        if seconds(s.get("messageRetentionDuration", "604800s")) < 86400:
            out.append(f"PS009 {n}: keeps unacked messages less than a day; a weekend outage loses orders")
        if s.get("filter") and not filter_ok(s["filter"]):
            out.append(f"PS010 {n}: filter {s['filter']!r} is not valid filter syntax")
    return out


def _duration(text: str) -> duration_pb2.Duration:
    return duration_pb2.Duration(seconds=seconds(text))


def subscription_request(project: str, s: dict, prefix: str = "") -> dict:
    """The CreateSubscription request for one subscription (names optionally prefixed for tests)."""
    req = {"name": f"projects/{project}/subscriptions/{prefix}{s['name']}",
           "topic": f"projects/{project}/topics/{prefix}{s['topic']}",
           "ack_deadline_seconds": s.get("ackDeadlineSeconds", 10),
           "enable_message_ordering": s.get("enableMessageOrdering", False),
           "message_retention_duration": _duration(s.get("messageRetentionDuration", "604800s"))}
    if s.get("filter"):
        req["filter"] = s["filter"]
    if dl := s.get("deadLetterPolicy"):
        req["dead_letter_policy"] = {"dead_letter_topic": f"projects/{project}/topics/{prefix}{dl['deadLetterTopic']}",
                                     "max_delivery_attempts": dl["maxDeliveryAttempts"]}
    if rp := s.get("retryPolicy"):
        req["retry_policy"] = {"minimum_backoff": _duration(rp["minimumBackoff"]),
                               "maximum_backoff": _duration(rp["maximumBackoff"])}
    if "expirationPolicy" in s and s["expirationPolicy"].get("ttl") == "":
        req["expiration_policy"] = {}  # an empty policy: never expire
    return req


def apply(cfg: dict, publisher, subscriber, project: str, prefix: str = "") -> dict[str, str]:
    """Create topics, then subscriptions; existing ones are left alone. Returns name -> path."""
    paths = {}
    for t in cfg["topics"]:
        path = publisher.topic_path(project, prefix + t["name"])
        try:
            retention = {"message_retention_duration": _duration(t["messageRetentionDuration"])} \
                if "messageRetentionDuration" in t else {}
            publisher.create_topic(request={"name": path, **retention})
        except gexc.AlreadyExists:
            pass
        paths[t["name"]] = path
    for s in cfg["subscriptions"]:
        req = subscription_request(project, s, prefix)
        try:
            subscriber.create_subscription(request=req)
        except gexc.AlreadyExists:
            pass
        paths[s["name"]] = req["name"]
    return paths
