"""The orders queues as data, the emulator's Config.json built from them, and checks.

Author: Animesh Kumar Dubey

Three queues, one per lesson topic:

* ``orders``: peek-lock, 5 deliveries then the dead-letter queue, duplicate detection
  for 10 minutes on MessageId (the order id), expired messages dead-lettered;
* ``orders-by-customer``: sessions, so one customer's messages are processed in order by
  one receiver at a time;
* ``orders-fast-lock``: a 5-second lock, so the tests can watch an unsettled message come
  back without waiting a minute.
"""

from __future__ import annotations

import re

NAMESPACE = "sbemulatorns"  # the emulator serves exactly one namespace with this name

QUEUES = {
    "orders": {"LockDuration": "PT30S", "MaxDeliveryCount": 5, "RequiresSession": False,
               "RequiresDuplicateDetection": True, "DuplicateDetectionHistoryTimeWindow": "PT10M",
               "DeadLetteringOnMessageExpiration": True, "DefaultMessageTimeToLive": "PT1H"},
    "orders-by-customer": {"LockDuration": "PT30S", "MaxDeliveryCount": 5, "RequiresSession": True,
                           "RequiresDuplicateDetection": False, "DuplicateDetectionHistoryTimeWindow": "PT1M",
                           "DeadLetteringOnMessageExpiration": True, "DefaultMessageTimeToLive": "PT1H"},
    "orders-fast-lock": {"LockDuration": "PT5S", "MaxDeliveryCount": 3, "RequiresSession": False,
                         "RequiresDuplicateDetection": False, "DuplicateDetectionHistoryTimeWindow": "PT1M",
                         "DeadLetteringOnMessageExpiration": False, "DefaultMessageTimeToLive": "PT1H"},
}

_ISO = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def seconds(duration: str) -> int:
    """ISO 8601 duration (the subset Service Bus uses) to seconds."""
    m = _ISO.fullmatch(duration)
    if not m or duration in ("P", "PT"):
        raise ValueError(f"not an ISO 8601 duration: {duration}")
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def emulator_config() -> dict:
    """The Config.json the Service Bus emulator reads at start."""
    queues = [{"Name": name, "Properties": {**props, "ForwardDeadLetteredMessagesTo": "", "ForwardTo": ""}}
              for name, props in QUEUES.items()]
    return {"UserConfig": {"Namespaces": [{"Name": NAMESPACE, "Queues": queues, "Topics": []}],
                           "Logging": {"Type": "File"}}}


def check_config(cfg: dict) -> list[str]:
    out = []
    spaces = cfg["UserConfig"]["Namespaces"]
    if [n["Name"] for n in spaces] != [NAMESPACE]:
        out.append(f"the emulator serves one namespace named {NAMESPACE}")
    for q in (q for n in spaces for q in n.get("Queues", [])):
        name, p = q["Name"], q["Properties"]
        lock = seconds(p["LockDuration"])
        if not 5 <= lock <= 300:
            out.append(f"{name}: LockDuration {p['LockDuration']} must be 5 s to 5 min")
        if not 1 <= p["MaxDeliveryCount"] <= 10:
            out.append(f"{name}: MaxDeliveryCount {p['MaxDeliveryCount']}: 1 to 10 is sane (dead-letter sooner than later)")
        if p["RequiresDuplicateDetection"] and seconds(p["DuplicateDetectionHistoryTimeWindow"]) < 60:
            out.append(f"{name}: duplicate detection window under a minute catches only instant retries")
        if seconds(p["DefaultMessageTimeToLive"]) <= lock * p["MaxDeliveryCount"]:
            out.append(f"{name}: messages expire before they can use their deliveries")
        if not p.get("DeadLetteringOnMessageExpiration") and name == "orders":
            out.append(f"{name}: expired orders vanish silently; dead-letter them")
    return out
