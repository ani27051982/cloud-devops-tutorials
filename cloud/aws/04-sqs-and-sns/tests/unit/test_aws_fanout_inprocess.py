"""Unit tests: the topology and the DynamoDB idempotency store on Moto in-process; filter edge cases.

Author: Animesh Kumar Dubey
"""

import json

import boto3
import pytest
from moto import mock_aws

from fanout import topology
from fanout.consumer import BUSY, DONE, MINE, Claim, Consumer, DynamoStore, event_of
from fanout.filter_policy import matches


@pytest.fixture
def aws(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                 "AWS_DEFAULT_REGION": "eu-west-1"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    with mock_aws():
        yield boto3.client("sns"), boto3.client("sqs"), boto3.client("dynamodb")


def drain(sqs, url):
    out = []
    while msgs := sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=0).get("Messages", []):
        for m in msgs:
            out.append(event_of(m))
            sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])
    return out


def test_create_builds_queues_dlqs_policies_and_subscriptions(aws):
    sns, sqs, _ = aws
    t = topology.create(sns, sqs, prefix="t-")
    assert set(t["queues"]) == {"billing", "shipping", "audit"}
    ship = t["queues"]["shipping"]
    attrs = sqs.get_queue_attributes(QueueUrl=ship["url"], AttributeNames=["All"])["Attributes"]
    assert attrs["VisibilityTimeout"] == "60"
    assert json.loads(attrs["RedrivePolicy"])["deadLetterTargetArn"] == ship["dlq_arn"]
    assert json.loads(attrs["Policy"]) == topology.queue_policy(ship["arn"], t["topic_arn"])
    dlq = sqs.get_queue_attributes(QueueUrl=ship["dlq_url"], AttributeNames=["All"])["Attributes"]
    assert dlq["MessageRetentionPeriod"] == str(topology.DLQ_RETENTION_DAYS * 86400)
    sub = sns.get_subscription_attributes(SubscriptionArn=ship["subscription"])["Attributes"]
    assert json.loads(sub["FilterPolicy"]) == topology.QUEUES["shipping"]["filter"]
    audit = sns.get_subscription_attributes(SubscriptionArn=t["queues"]["audit"]["subscription"])["Attributes"]
    assert audit["RawMessageDelivery"] == "false" and "FilterPolicy" not in audit


def test_publish_fans_out_through_the_filters(aws):
    sns, sqs, _ = aws
    t = topology.create(sns, sqs)
    base = {"orderId": 1, "type": "order.created", "quantity": 2}
    topology.publish(sns, t["topic_arn"], {**base, "eventId": "e1"})
    topology.publish(sns, t["topic_arn"], {**base, "eventId": "e2", "type": "order.cancelled"})
    got = {q: sorted(e["eventId"] for e in drain(sqs, v["url"])) for q, v in t["queues"].items()}
    assert got == {"billing": ["e1", "e2"], "shipping": ["e1"], "audit": ["e1", "e2"]}


def test_dynamo_store_claims_once_until_the_lease_ends(aws):
    _, _, ddb = aws
    ddb.create_table(TableName="idem", BillingMode="PAY_PER_REQUEST",
                     AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
                     KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}])
    now = [1000.0]
    store = DynamoStore(ddb, "idem", clock=lambda: now[0])
    assert store.claim("e1", "a", lease_s=30) == Claim(MINE)
    now[0] += 10
    assert store.claim("e1", "b", lease_s=30) == Claim(BUSY, retry_in_s=20)
    now[0] += 21
    assert store.claim("e1", "b", lease_s=30) == Claim(MINE)  # the lease ran out: a crashed consumer's claim
    store.release("e1", "a")  # not its claim any more: nothing happens
    assert store.claim("e1", "c", lease_s=30).state == BUSY
    store.done("e1")
    store.release("e1", "b")  # done stays done, also for its last owner
    now[0] += 100
    assert store.claim("e1", "c", lease_s=30) == Claim(DONE)
    assert ddb.get_item(TableName="idem", Key={"pk": {"S": "EVENT#e1"}})["Item"]["status"] == {"S": "DONE"}
    assert store.claim("e2", "a", lease_s=30).mine
    store.release("e2", "a")
    assert "Item" not in ddb.get_item(TableName="idem", Key={"pk": {"S": "EVENT#e2"}})
    assert store.claim("e2", "b", lease_s=30).mine


def test_consumer_with_the_dynamo_store_processes_each_event_once(aws):
    sns, sqs, ddb = aws
    ddb.create_table(TableName="idem", BillingMode="PAY_PER_REQUEST",
                     AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
                     KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}])
    url = sqs.create_queue(QueueName="q")["QueueUrl"]
    for _ in range(2):  # SNS delivered the same event twice
        sqs.send_message(QueueUrl=url, MessageBody=json.dumps({"eventId": "e9", "orderId": 9}))
    seen = []
    c = Consumer(sqs, url, seen.append, DynamoStore(ddb, "idem"))
    while c.poll(wait_s=0):
        pass
    assert [e["orderId"] for e in seen] == [9]
    assert (c.stats.processed, c.stats.duplicates) == (1, 1)


@pytest.mark.parametrize("policy, attrs, expected", [
    ({"t": [{"equals-ignore-case": "ORDER"}]}, {"t": "order"}, True),
    ({"t": [{"equals-ignore-case": "ORDER"}]}, {"t": 5}, False),
    ({"t": [{"anything-but": {"prefix": "test"}}]}, {"t": "testing"}, False),
    ({"t": [{"anything-but": {"prefix": "test"}}]}, {"t": "web"}, True),
    ({"t": [{"anything-but": "test"}]}, {"t": "web"}, True),
    ({"q": [{"numeric": [">", 0, "<=", 5]}]}, {"q": "not a number"}, False),
    ({"q": [{"numeric": [">=", 1]}]}, {"q": None}, False),
    ({"q": [3]}, {"q": "3.0"}, True),
    ({"q": [3]}, {"q": "three"}, False),
    ({"q": [3]}, {}, False),
])
def test_filter_conditions(policy, attrs, expected):
    assert matches(policy, attrs) is expected


def test_an_unknown_operator_is_an_error():
    with pytest.raises(ValueError, match="unknown filter operator"):
        matches({"t": [{"wildcard": "*"}]}, {"t": "x"})
