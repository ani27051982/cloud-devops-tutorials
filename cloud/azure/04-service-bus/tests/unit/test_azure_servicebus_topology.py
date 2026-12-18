"""Unit: queue settings, the emulator's Config.json, the compose file and message shape.

Author: Animesh Kumar Dubey
"""

import copy
import json

import pytest
import yaml

import cloudkit
from sbus_lesson import LESSON
from sbus_lesson.consumer import Permanent, order_message, parse
from sbus_lesson.topology import QUEUES, check_config, emulator_config, seconds


def test_durations():
    assert [seconds(d) for d in ("PT5S", "PT30S", "PT10M", "PT1H", "P1D", "P1DT2H")] == [5, 30, 600, 3600, 86400, 93600]
    with pytest.raises(ValueError):
        seconds("30s")


def test_config_is_clean_and_committed_file_matches_the_topology():
    assert check_config(emulator_config()) == []
    assert json.loads((LESSON / "emulator" / "Config.json").read_text()) == emulator_config()


@pytest.mark.parametrize("queue,key,value,fragment", [
    ("orders", "LockDuration", "PT10M", "5 s to 5 min"),
    ("orders", "MaxDeliveryCount", 2000, "MaxDeliveryCount"),
    ("orders", "DuplicateDetectionHistoryTimeWindow", "PT20S", "duplicate detection"),
    ("orders", "DefaultMessageTimeToLive", "PT1M", "expire before"),
    ("orders", "DeadLetteringOnMessageExpiration", False, "vanish"),
])
def test_config_rules(queue, key, value, fragment):
    cfg = copy.deepcopy(emulator_config())
    q = next(q for q in cfg["UserConfig"]["Namespaces"][0]["Queues"] if q["Name"] == queue)
    q["Properties"][key] = value
    assert any(fragment in p for p in check_config(cfg))


def test_compose_uses_the_pinned_images_and_never_accepts_licences_itself():
    compose = yaml.safe_load((LESSON / "emulator" / "docker-compose.yaml").read_text())
    images = {s["image"] for s in compose["services"].values()}
    assert images == {cloudkit.SERVICEBUS_IMAGE, cloudkit.MSSQL_IMAGE}
    for svc in compose["services"].values():
        assert svc["environment"]["ACCEPT_EULA"].startswith("${ACCEPT_EULA:?")
    assert compose["services"]["emulator"]["environment"]["SQL_SERVER"] == "sqlserver"


def test_message_shape():
    m = order_message({"id": "o-1", "customerId": "c-1", "item": "book", "quantity": 2}, session=True)
    assert (m.message_id, m.session_id, m.subject, m.content_type) == ("o-1", "c-1", "order.created", "application/json")
    assert order_message({"id": "o-1", "customerId": "c-1", "item": "b", "quantity": 1}).session_id is None


@pytest.mark.parametrize("body", ["not json", "[1, 2]", '{"id": "o-1"}'])
def test_unprocessable_bodies_are_permanent(body):
    with pytest.raises(Permanent):
        parse(body)


def test_every_queue_dead_letters_within_ten_deliveries():
    assert all(1 <= q["MaxDeliveryCount"] <= 10 for q in QUEUES.values())
