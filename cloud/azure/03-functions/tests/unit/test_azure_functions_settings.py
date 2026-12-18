"""Unit: host.json, the app's dependency pin, and the binding expressions.

Author: Animesh Kumar Dubey
"""

import json
import re

import function_app
from orders_fn import LESSON, indexed

HOST = json.loads((LESSON / "host.json").read_text())


def minutes(hms: str) -> float:
    h, m, s = (float(x) for x in hms.split(":"))
    return h * 60 + m + s / 60


def test_extension_bundle_is_a_bounded_major_range():
    b = HOST["extensionBundle"]
    assert b["id"] == "Microsoft.Azure.Functions.ExtensionBundle" and b["version"] == "[4.*, 5.0.0)"


def test_timeout_fits_the_consumption_plan_and_retries_are_bounded():
    assert minutes(HOST["functionTimeout"]) <= 10
    q = HOST["extensions"]["queues"]
    assert 1 <= q["maxDequeueCount"] <= 10 and minutes(q["visibilityTimeout"]) > 0


def test_sampling_never_drops_requests_or_exceptions():
    excluded = HOST["logging"]["applicationInsights"]["samplingSettings"]["excludedTypes"].split(";")
    assert {"Request", "Exception"} <= set(excluded)


def test_app_requirements_are_pinned():
    lines = [l for l in (LESSON / "requirements.txt").read_text().splitlines() if l and not l.startswith("#")]
    assert lines and all(re.fullmatch(r"[a-z0-9\-]+==[0-9.]+", l) for l in lines)


def test_blob_paths_use_the_id_from_the_route_or_the_message():
    paths = {f.get_function_name(): [b.path for b in f.get_bindings() if getattr(b, "path", None)]
             for f in indexed(function_app.app).values()}
    assert paths["store_order"] == ["orders/{id}.json"] and paths["get_order"] == ["orders/{id}.json"]


def test_secrets_never_live_in_committed_settings():
    example = json.loads((LESSON / "local.settings.example.json").read_text())
    assert example["Values"]["AzureWebJobsStorage"] == "UseDevelopmentStorage=true"
    assert not (LESSON / "local.settings.json").exists()
