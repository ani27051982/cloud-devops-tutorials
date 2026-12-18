"""The orders fan-out: one SNS topic, three SQS queues, each with its own dead-letter queue.

Author: Animesh Kumar Dubey

``TOPOLOGY`` is the design as data; ``create()`` builds it with boto3 (Moto in the tests,
AWS with real credentials). The numbers follow three rules:

* visibility timeout >= 6 x the consumer's worst processing time (AWS's guidance for
  Lambda consumers; the same arithmetic holds for any poller that may retry once);
* a DLQ keeps messages longer than its source queue: a standard queue's message keeps
  its original enqueue time when it is moved, so a 4-day source into a 4-day DLQ can
  expire minutes after it lands;
* long polling (20 s) everywhere, so an idle consumer costs 3 requests a minute, not 600.
"""

from __future__ import annotations

import json

TOPIC = "orders-events"

QUEUES = {
    "billing": {"filter": None, "raw": True, "max_receive": 3, "processing_s": 5, "retention_days": 4},
    "shipping": {"filter": {"type": ["order.created"], "quantity": [{"numeric": [">", 0]}],
                            "channel": [{"anything-but": ["test"]}]},
                 "raw": True, "max_receive": 5, "processing_s": 10, "retention_days": 4},
    "audit": {"filter": None, "raw": False, "max_receive": 10, "processing_s": 2, "retention_days": 14},
}
DLQ_RETENTION_DAYS = 14
LONG_POLL_S = 20


def visibility_timeout(queue: str) -> int:
    return 6 * QUEUES[queue]["processing_s"]


def queue_attributes(queue: str, dlq_arn: str) -> dict[str, str]:
    q = QUEUES[queue]
    return {
        "VisibilityTimeout": str(visibility_timeout(queue)),
        "MessageRetentionPeriod": str(q["retention_days"] * 86400),
        "ReceiveMessageWaitTimeSeconds": str(LONG_POLL_S),
        "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": q["max_receive"]}),
        "SqsManagedSseEnabled": "true",
    }


def queue_policy(queue_arn: str, topic_arn: str) -> dict:
    """Only this topic may send to this queue (the confused-deputy guard is aws:SourceArn)."""
    return {"Version": "2012-10-17", "Statement": [{
        "Sid": "OnlyOrdersTopic", "Effect": "Allow", "Principal": {"Service": "sns.amazonaws.com"},
        "Action": "sqs:SendMessage", "Resource": queue_arn,
        "Condition": {"ArnEquals": {"aws:SourceArn": topic_arn}}}]}


def create(sns, sqs, prefix: str = "") -> dict:
    """Create topic, DLQs, queues, policies and subscriptions; return names -> urls/arns."""
    topic_arn = sns.create_topic(Name=prefix + TOPIC)["TopicArn"]
    out = {"topic_arn": topic_arn, "queues": {}}
    for name, q in QUEUES.items():
        dlq_url = sqs.create_queue(QueueName=f"{prefix}{name}-dlq", Attributes={
            "MessageRetentionPeriod": str(DLQ_RETENTION_DAYS * 86400), "SqsManagedSseEnabled": "true"})["QueueUrl"]
        dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        url = sqs.create_queue(QueueName=prefix + name, Attributes=queue_attributes(name, dlq_arn))["QueueUrl"]
        arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        sqs.set_queue_attributes(QueueUrl=url, Attributes={"Policy": json.dumps(queue_policy(arn, topic_arn))})
        sqs.set_queue_attributes(QueueUrl=dlq_url, Attributes={"RedriveAllowPolicy": json.dumps(
            {"redrivePermission": "byQueue", "sourceQueueArns": [arn]})})
        attrs = {"RawMessageDelivery": "true" if q["raw"] else "false"}
        if q["filter"]:
            attrs |= {"FilterPolicy": json.dumps(q["filter"]), "FilterPolicyScope": "MessageAttributes"}
        sub = sns.subscribe(TopicArn=topic_arn, Protocol="sqs", Endpoint=arn, Attributes=attrs,
                            ReturnSubscriptionArn=True)["SubscriptionArn"]
        out["queues"][name] = {"url": url, "arn": arn, "dlq_url": dlq_url, "dlq_arn": dlq_arn, "subscription": sub}
    return out


def publish(sns, topic_arn: str, event: dict) -> str:
    """Publish an order event; the attributes are what filter policies see."""
    attrs = {"type": {"DataType": "String", "StringValue": event["type"]},
             "channel": {"DataType": "String", "StringValue": event.get("channel", "web")},
             "quantity": {"DataType": "Number", "StringValue": str(event.get("quantity", 0))}}
    return sns.publish(TopicArn=topic_arn, Message=json.dumps(event, sort_keys=True), MessageAttributes=attrs)["MessageId"]
