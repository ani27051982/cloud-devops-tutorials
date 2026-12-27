"""Unit: the four functions called as plain Python with stand-in bindings.

Author: Animesh Kumar Dubey
"""

import inspect
import json
import types
import typing

import pytest

import function_app
from fake_bindings import Out, queue_message, request
from orders_fn import indexed, logic

FUNCS = indexed(function_app.app)


def call(name, *args):
    return FUNCS[name].get_user_function()(*args)


def test_the_app_has_four_functions_with_their_triggers():
    triggers = {n: f.get_trigger().get_binding_name() for n, f in FUNCS.items()}
    assert triggers == {"create_order": "httpTrigger", "store_order": "queueTrigger",
                        "get_order": "httpTrigger", "nightly_report": "timerTrigger"}


def test_create_order_answers_202_and_queues_an_event():
    events = Out()
    r = call("create_order", request("POST", "/api/orders", {"item": "book", "quantity": 2},
                                     headers={"Idempotency-Key": "k1"}), events)
    body = json.loads(r.get_body())
    assert r.status_code == 202 and r.headers["Location"] == f"/api/orders/{body['id']}"
    event = json.loads(events.get())
    assert event["id"] == body["id"] == logic.order_id("k1") and event["type"] == "order.created"


@pytest.mark.parametrize("payload", [
    {"item": "book"}, {"item": "", "quantity": 1}, {"item": "b", "quantity": 0}, {"item": "b", "quantity": 1001},
    {"item": "b", "quantity": True}, {"item": "b", "quantity": "2"}, {"item": "b", "quantity": 1, "price": 3},
    ["book", 2], b"not json", b"[" * 200_000,
])
def test_invalid_orders_are_400_and_nothing_is_queued(payload):
    events = Out()
    r = call("create_order", request("POST", "/api/orders", payload), events)
    assert r.status_code == 400 and events.get() is None
    assert json.loads(r.get_body())["status"] == 400


def test_same_idempotency_key_same_id_no_key_new_ids():
    assert logic.order_id("k1") == logic.order_id("k1") != logic.order_id("k2")
    assert logic.order_id(None) != logic.order_id(None)


def test_store_order_turns_the_event_into_the_document():
    events, doc = Out(), Out()
    call("create_order", request("POST", "/api/orders", {"item": "pen", "quantity": 3}), events)
    call("store_order", queue_message(events.get()), doc)
    stored = json.loads(doc.get())
    assert stored["status"] == "NEW" and stored["item"] == "pen" and stored["id"] == json.loads(events.get())["id"]


def test_a_bad_event_raises_so_the_host_retries_and_then_poisons_it():
    with pytest.raises((logic.Invalid, ValueError)):
        call("store_order", queue_message("not json"), Out())
    with pytest.raises(logic.Invalid):
        call("store_order", queue_message(json.dumps({"type": "order.cancelled"})), Out())


def test_get_order_reads_the_blob_or_answers_404():
    found = call("get_order", request("GET", "/api/orders/abc", route_params={"id": "abc"}), '{"id": "abc"}')
    missing = call("get_order", request("GET", "/api/orders/zzz", route_params={"id": "zzz"}), None)
    # the blob output binding can create the blob a moment before its content lands
    empty = call("get_order", request("GET", "/api/orders/new", route_params={"id": "new"}), "")
    assert (found.status_code, missing.status_code, empty.status_code) == (200, 404, 404)


def test_binding_annotations_are_types_the_python_worker_accepts():
    """The worker refuses ``str | None`` on a binding (found when the host first loaded the app)."""
    for f in FUNCS.values():
        for p in inspect.signature(f.get_user_function()).parameters.values():
            ann = p.annotation
            assert not isinstance(ann, types.UnionType) and typing.get_origin(ann) is not typing.Union, \
                f"{f.get_function_name()}.{p.name}: {ann}"
