"""Orders in a Cosmos DB container: point reads, etag concurrency, patch, batches, queries.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import datetime as dt

from azure.core import MatchConditions
from azure.cosmos import ContainerProxy, PartitionKey, exceptions

from . import container_definition

TRANSITIONS = {"NEW": {"PAID", "CANCELLED"}, "PAID": {"SHIPPED", "CANCELLED"}, "SHIPPED": set(), "CANCELLED": set()}


class Conflict(Exception):
    """The item exists already (409) or changed since it was read (412)."""


class IllegalTransition(Exception):
    pass


def create_container(db, name: str | None = None) -> ContainerProxy:
    d = container_definition()
    return db.create_container_if_not_exists(
        id=name or d["id"], partition_key=PartitionKey(path=d["partitionKey"]["paths"][0], kind="Hash", version=2),
        indexing_policy=d["indexingPolicy"], default_ttl=d["defaultTtl"])


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class OrdersRepo:
    def __init__(self, container: ContainerProxy):
        self.c = container

    def charge(self) -> float:
        """RUs of the last request (the emulator reports 1 for everything)."""
        return float(self.c.client_connection.last_response_headers.get("x-ms-request-charge", 0))

    def place(self, order_id: str, customer: str, lines: list[dict], created_at: str | None = None) -> dict:
        """The order and its outbox event in one transactional batch (same partition key)."""
        created_at = created_at or now()
        total = round(sum(l["price"] * l["quantity"] for l in lines), 2)
        order = {"id": order_id, "type": "order", "customerId": customer, "status": "NEW", "createdAt": created_at,
                 "lines": lines, "total": total, "payments": 0}
        event = {"id": f"evt-{order_id}-created", "type": "outbox", "customerId": customer, "orderId": order_id,
                 "event": "order.created", "createdAt": created_at}
        try:
            self.c.execute_item_batch([("create", (order,)), ("create", (event,))], partition_key=customer)
        except exceptions.CosmosBatchOperationError as e:
            if e.status_code == 409:
                raise Conflict(order_id) from e
            raise
        return order

    def get(self, order_id: str, customer: str) -> dict:
        return self.c.read_item(order_id, partition_key=customer)

    def move(self, order: dict, new_status: str) -> dict:
        """Replace if unchanged since ``order`` was read (its _etag), else Conflict."""
        if new_status not in TRANSITIONS[order["status"]]:
            raise IllegalTransition(f"{order['status']} -> {new_status}")
        updated = {k: v for k, v in order.items() if not k.startswith("_")} | {"status": new_status}
        try:
            return self.c.replace_item(order["id"], updated, etag=order["_etag"],
                                       match_condition=MatchConditions.IfNotModified)
        except exceptions.CosmosAccessConditionFailedError as e:
            raise Conflict(order["id"]) from e

    def move_with_retry(self, order_id: str, customer: str, new_status: str, attempts: int = 5) -> tuple[dict, int]:
        for conflicts in range(attempts):
            try:
                return self.move(self.get(order_id, customer), new_status), conflicts
            except Conflict:
                continue
        raise Conflict(f"{order_id}: still conflicting after {attempts} attempts")

    def record_payment(self, order_id: str, customer: str) -> dict:
        """Server-side increment: no read, no lost update, no etag needed."""
        return self.c.patch_item(order_id, partition_key=customer,
                                 patch_operations=[{"op": "incr", "path": "/payments", "value": 1}])

    def customer_orders(self, customer: str) -> list[dict]:
        q = container_definition()["queries"]["a customer's orders, newest first"]
        return list(self.c.query_items(q, parameters=[{"name": "@customer", "value": customer}], partition_key=customer))

    def in_status(self, status: str) -> list[dict]:
        q = container_definition()["queries"]["orders in a status, newest first"]
        return list(self.c.query_items(q, parameters=[{"name": "@status", "value": status}],
                                       enable_cross_partition_query=True))

    def outbox(self, customer: str) -> list[dict]:
        return list(self.c.query_items("SELECT * FROM c WHERE c.type = 'outbox'", partition_key=customer))
