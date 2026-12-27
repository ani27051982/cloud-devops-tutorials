"""Unit: apply() creates every topic and subscription once and leaves existing ones alone.

Author: Animesh Kumar Dubey
"""

from google.api_core import exceptions as gexc

from pubsub_lesson import load
from pubsub_lesson.topology import apply, subscription_request

CFG = load()


class Admin:
    """Records create calls like the Pub/Sub admin API; a second create of a name is AlreadyExists."""

    def __init__(self):
        self.created, self.retention = [], {}

    def topic_path(self, project, name):
        return f"projects/{project}/topics/{name}"

    def _create(self, name):
        if name in self.created:
            raise gexc.AlreadyExists(name)
        self.created.append(name)

    def create_topic(self, request):
        self._create(request["name"])
        self.retention[request["name"]] = request.get("message_retention_duration")

    def create_subscription(self, request):
        self._create(request["name"])


def test_apply_creates_topics_then_subscriptions_and_is_idempotent():
    pub, sub = Admin(), Admin()
    paths = apply(CFG, pub, sub, "proj", prefix="t1-")
    topics = [f"projects/proj/topics/t1-{t['name']}" for t in CFG["topics"]]
    subs = [subscription_request("proj", s, "t1-")["name"] for s in CFG["subscriptions"]]
    assert pub.created == topics and sub.created == subs
    assert paths == {**{t["name"]: p for t, p in zip(CFG["topics"], topics)},
                     **{s["name"]: p for s, p in zip(CFG["subscriptions"], subs)}}
    assert pub.retention[topics[0]].seconds == 7 * 86400 and pub.retention[topics[1]] is None  # as configured
    assert apply(CFG, pub, sub, "proj", prefix="t1-") == paths  # a second run changes nothing
    assert pub.created == topics and sub.created == subs
