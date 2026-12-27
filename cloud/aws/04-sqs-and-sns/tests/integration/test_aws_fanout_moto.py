"""Integration: the fan-out in Moto: filters, raw delivery, visibility, redrive, idempotency.

Author: Animesh Kumar Dubey
"""

import json
import time
import uuid

import pytest

import cloudkit
from fanout import topology
from fanout.consumer import Consumer, DynamoStore, MemoryStore, event_of


@pytest.fixture
def world(moto_endpoint):
    sns, sqs = cloudkit.aws_client("sns", moto_endpoint), cloudkit.aws_client("sqs", moto_endpoint)
    prefix = f"t{uuid.uuid4().hex[:6]}-"
    return sns, sqs, topology.create(sns, sqs, prefix)


def drain(sqs, url, wait=1):
    out = []
    while True:
        msgs = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=wait).get("Messages", [])
        if not msgs:
            return out
        for m in msgs:
            out.append(m)
            sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])


def event(i, **kw):
    return {"eventId": f"e{i}", "orderId": i, "type": "order.created", "quantity": 1, "channel": "web", **kw}


def test_topology_reads_back(world):
    sns, sqs, t = world
    attrs = sqs.get_queue_attributes(QueueUrl=t["queues"]["shipping"]["url"], AttributeNames=["All"])["Attributes"]
    assert attrs["VisibilityTimeout"] == "60" and attrs["ReceiveMessageWaitTimeSeconds"] == "20"
    assert json.loads(attrs["RedrivePolicy"]) == {"deadLetterTargetArn": t["queues"]["shipping"]["dlq_arn"],
                                                   "maxReceiveCount": 5}
    sub = sns.get_subscription_attributes(SubscriptionArn=t["queues"]["shipping"]["subscription"])["Attributes"]
    assert json.loads(sub["FilterPolicy"]) == topology.QUEUES["shipping"]["filter"]
    assert sub["RawMessageDelivery"] == "true"


def test_fan_out_and_filters(world):
    sns, sqs, t = world
    topology.publish(sns, t["topic_arn"], event(1))
    topology.publish(sns, t["topic_arn"], event(2, type="order.cancelled"))
    topology.publish(sns, t["topic_arn"], event(3, channel="test"))
    got = {}
    for q, v in t["queues"].items():
        events = [event_of(m) for m in drain(sqs, v["url"])]  # raw body or SNS envelope
        got[q] = sorted(e["orderId"] for e in events)
    assert got == {"billing": [1, 2, 3], "shipping": [1], "audit": [1, 2, 3]}


def test_raw_delivery_versus_the_sns_envelope(world):
    sns, sqs, t = world
    topology.publish(sns, t["topic_arn"], event(5))
    raw = json.loads(drain(sqs, t["queues"]["billing"]["url"])[0]["Body"])
    wrapped = json.loads(drain(sqs, t["queues"]["audit"]["url"])[0]["Body"])
    assert raw == event(5)
    assert wrapped["Type"] == "Notification" and json.loads(wrapped["Message"]) == event(5)
    assert wrapped["MessageAttributes"]["type"]["Value"] == "order.created"


def test_visibility_timeout_hides_a_received_message(world):
    sns, sqs, t = world
    url = t["queues"]["billing"]["url"]
    topology.publish(sns, t["topic_arn"], event(6))
    m = sqs.receive_message(QueueUrl=url, WaitTimeSeconds=1, VisibilityTimeout=2)["Messages"][0]
    assert sqs.receive_message(QueueUrl=url, WaitTimeSeconds=0).get("Messages") is None
    time.sleep(2.5)
    again = sqs.receive_message(QueueUrl=url, WaitTimeSeconds=1, MessageSystemAttributeNames=["ApproximateReceiveCount"])
    assert again["Messages"][0]["MessageId"] == m["MessageId"]
    assert again["Messages"][0]["Attributes"]["ApproximateReceiveCount"] == "2"


def test_poison_message_moves_to_the_dlq_after_max_receive_count(world):
    sns, sqs, t = world
    q = t["queues"]["billing"]
    topology.publish(sns, t["topic_arn"], event(7, poison=True))
    for _ in range(3):  # maxReceiveCount = 3: received, never deleted, made visible again
        m = sqs.receive_message(QueueUrl=q["url"], WaitTimeSeconds=1)["Messages"][0]
        sqs.change_message_visibility(QueueUrl=q["url"], ReceiptHandle=m["ReceiptHandle"], VisibilityTimeout=0)
    assert sqs.receive_message(QueueUrl=q["url"], WaitTimeSeconds=1).get("Messages") is None
    dead = sqs.receive_message(QueueUrl=q["dlq_url"], WaitTimeSeconds=1)["Messages"]
    assert [json.loads(d["Body"])["orderId"] for d in dead] == [7]


def test_idempotent_consumer_with_a_dynamodb_store(world, moto_endpoint):
    sns, sqs, t = world
    ddb = cloudkit.aws_client("dynamodb", moto_endpoint)
    table = f"idem-{uuid.uuid4().hex[:6]}"
    ddb.create_table(TableName=table, BillingMode="PAY_PER_REQUEST",
                     AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
                     KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}])
    charged = []
    consumer = Consumer(sqs, t["queues"]["billing"]["url"], charged.append, DynamoStore(ddb, table), visibility_s=30)
    for _ in range(3):  # the producer retried twice: three messages, one event
        topology.publish(sns, t["topic_arn"], event(8))
    topology.publish(sns, t["topic_arn"], event(9))
    while consumer.poll(wait_s=1):
        pass
    assert sorted(e["orderId"] for e in charged) == [8, 9]
    assert (consumer.stats.processed, consumer.stats.duplicates) == (2, 2)
    item = ddb.get_item(TableName=table, Key={"pk": {"S": "EVENT#e8"}})["Item"]
    assert item["status"]["S"] == "DONE"


def test_an_event_survives_a_worker_that_dies_in_the_middle(world, moto_endpoint):
    """The message is visible after 2 s, the dead worker's claim runs for 4: the event must still be billed."""
    sns, sqs, t = world
    q = t["queues"]["billing"]
    sqs.set_queue_attributes(QueueUrl=q["url"], Attributes={"VisibilityTimeout": "2"})
    ddb = cloudkit.aws_client("dynamodb", moto_endpoint)
    table = f"idem-{uuid.uuid4().hex[:6]}"
    ddb.create_table(TableName=table, BillingMode="PAY_PER_REQUEST",
                     AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
                     KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}])
    store, charged = DynamoStore(ddb, table), []

    def killed(_):
        raise KeyboardInterrupt  # not an Exception: nothing is released, as in a killed process

    topology.publish(sns, t["topic_arn"], event(11))
    with pytest.raises(KeyboardInterrupt):
        Consumer(sqs, q["url"], killed, store, visibility_s=4).poll()
    survivor = Consumer(sqs, q["url"], charged.append, store, visibility_s=4)
    deadline = time.monotonic() + 20
    while not charged and time.monotonic() < deadline:
        survivor.poll(wait_s=1)
    assert [e["orderId"] for e in charged] == [11] and survivor.stats.busy == 1
    assert sqs.receive_message(QueueUrl=q["dlq_url"], WaitTimeSeconds=0).get("Messages") is None


def test_two_consumers_share_the_work_without_double_processing(world):
    sns, sqs, t = world
    url, store, seen = t["queues"]["billing"]["url"], MemoryStore(), []
    a, b = (Consumer(sqs, url, seen.append, store) for _ in range(2))
    for i in range(20):
        topology.publish(sns, t["topic_arn"], event(100 + i))
    while a.poll(wait_s=1, max_messages=3) + b.poll(wait_s=1, max_messages=3):
        pass
    assert sorted(e["orderId"] for e in seen) == list(range(100, 120))
