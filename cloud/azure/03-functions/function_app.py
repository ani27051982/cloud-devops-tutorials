"""The orders API as an Azure Functions app (Python v2 programming model).

Author: Animesh Kumar Dubey

POST /api/orders           -> validate, answer 202 with the id, put an event on order-events
queue order-events         -> write orders/{id}.json (blob output, id taken from the message)
GET  /api/orders/{id}      -> read orders/{id}.json (blob input), 404 when missing
timer 02:00 UTC            -> log yesterday's count (a stand-in for a nightly report)

Bindings carry the data; ``orders_fn.logic`` decides. The host retries a failing queue
message up to ``maxDequeueCount`` (host.json) times, then moves it to order-events-poison.
"""

import datetime as dt
import json
import logging

import azure.functions as func

from orders_fn import logic

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)
STORAGE = "AzureWebJobsStorage"
JSON = "application/json"


@app.function_name("create_order")
@app.route(route="orders", methods=["POST"])
@app.queue_output(arg_name="events", queue_name="order-events", connection=STORAGE)
def create_order(req: func.HttpRequest, events: func.Out[str]) -> func.HttpResponse:
    try:
        order = logic.parse_order(req.get_body())
    except logic.Invalid as e:
        return func.HttpResponse(logic.problem(400, str(e)), status_code=400, mimetype=JSON)
    oid = logic.order_id(req.headers.get("Idempotency-Key"))
    events.set(logic.created_event(oid, order, dt.datetime.now(dt.timezone.utc)))
    logging.info(json.dumps({"msg": "order accepted", "id": oid}))
    return func.HttpResponse(json.dumps({"id": oid, "status": "ACCEPTED"}), status_code=202, mimetype=JSON,
                             headers={"Location": f"/api/orders/{oid}"})


@app.function_name("store_order")
@app.queue_trigger(arg_name="msg", queue_name="order-events", connection=STORAGE)
@app.blob_output(arg_name="doc", path="orders/{id}.json", connection=STORAGE)
def store_order(msg: func.QueueMessage, doc: func.Out[str]) -> None:
    doc.set(logic.order_document(msg.get_body().decode()))
    logging.info(json.dumps({"msg": "order stored", "dequeueCount": msg.dequeue_count}))


@app.function_name("get_order")
@app.route(route="orders/{id}", methods=["GET"])
@app.blob_input(arg_name="doc", path="orders/{id}.json", connection=STORAGE)
def get_order(req: func.HttpRequest, doc: str) -> func.HttpResponse:
    if not doc:  # None when the blob is missing, "" in the moment between its creation and its content
        return func.HttpResponse(logic.problem(404, "order not found"), status_code=404, mimetype=JSON)
    return func.HttpResponse(doc, status_code=200, mimetype=JSON)


@app.function_name("nightly_report")
@app.timer_trigger(arg_name="timer", schedule="0 0 2 * * *", run_on_startup=False, use_monitor=True)
def nightly_report(timer: func.TimerRequest) -> None:
    logging.info(json.dumps({"msg": "nightly report", "pastDue": timer.past_due}))
