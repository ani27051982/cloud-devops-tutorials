"""The orders repository: every access pattern as one DynamoDB call, writes with conditions.

Author: Animesh Kumar Dubey

* ``place_order`` writes header, lines and the customer's summary in one transaction,
  and bumps the customer's order count; any failed condition cancels all of it.
* ``update_status`` is optimistic locking: ``version = :expected`` in the condition,
  ``version + 1`` in the update, and the customer's summary copy in the same
  transaction. The loser gets ``Conflict`` and must re-read.
* ``change_status`` is the retry loop around it for callers that only care about the
  transition being legal from the current state.
* the lists that grow without bound are paginated with an opaque, signed cursor
  (``model.to_cursor``); ``flagged``, meant to stay short, reads all its pages.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from boto3.dynamodb.conditions import Attr, Key

from . import model

TABLE_JSON = Path(__file__).resolve().parent.parent / "table.json"


class Conflict(Exception):
    """Someone else changed the item since you read it (optimistic lock lost)."""


class IllegalTransition(Exception):
    pass


def table_definition(name: str | None = None) -> dict:
    d = json.loads(TABLE_JSON.read_text(encoding="utf-8"))
    if name:
        d["TableName"] = name
    return d


@dataclass
class Page:
    items: list[dict]
    cursor: str | None


class OrdersRepo:
    def __init__(self, dynamodb_resource, table_name: str, cursor_secret: bytes) -> None:
        self.table = dynamodb_resource.Table(table_name)
        self.client = self.table.meta.client
        self.secret = cursor_secret

    # -- writes ----------------------------------------------------------------------
    def create_customer(self, customer_id: str, name: str) -> None:
        self.table.put_item(Item={"PK": model.customer_pk(customer_id), "SK": "#PROFILE", "type": "customer",
                                  "customerId": customer_id, "name": name, "orderCount": 0},
                            ConditionExpression=Attr("PK").not_exists())

    def place_order(self, order_id: str, customer_id: str, lines: list[dict], created_at: str | None = None) -> dict:
        created_at = created_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        items = model.order_items(order_id, customer_id, created_at, lines)
        ops = [{"Put": {"TableName": self.table.name, "Item": it,
                        "ConditionExpression": "attribute_not_exists(PK)"}} for it in items]
        ops.append({"Update": {"TableName": self.table.name,
                               "Key": {"PK": model.customer_pk(customer_id), "SK": "#PROFILE"},
                               "UpdateExpression": "ADD orderCount :one",
                               "ConditionExpression": "attribute_exists(PK)",
                               "ExpressionAttributeValues": {":one": 1}}})
        self.client.transact_write_items(TransactItems=ops)  # up to 100 items, all or nothing
        return items[0]

    def update_status(self, order_id: str, new_status: str, expected_version: int) -> dict:
        current = self.get_header(order_id)
        if not model.can_move(current["status"], new_status):
            raise IllegalTransition(f"{current['status']} -> {new_status}")
        gsi = model.status_gsi(new_status, current["createdAt"], order_id)
        header_key = {"PK": model.order_pk(order_id), "SK": "#META"}
        summary_key = {"PK": model.customer_pk(current["customerId"]),
                       "SK": model.summary_sk(current["createdAt"], order_id)}
        try:  # header (with the version check) and the customer's summary change together
            self.client.transact_write_items(TransactItems=[
                {"Update": {"TableName": self.table.name, "Key": header_key,
                            "UpdateExpression": "SET #s = :s, GSI1PK = :g1pk, version = version + :one",
                            "ConditionExpression": "version = :v",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {":s": new_status, ":g1pk": gsi["GSI1PK"], ":one": 1,
                                                          ":v": expected_version}}},
                {"Update": {"TableName": self.table.name, "Key": summary_key, "UpdateExpression": "SET #s = :s",
                            "ExpressionAttributeNames": {"#s": "status"},
                            "ExpressionAttributeValues": {":s": new_status}}},
            ])
        except self.client.exceptions.TransactionCanceledException as e:
            raise Conflict(order_id) from e
        return self.get_header(order_id)

    def change_status(self, order_id: str, new_status: str, attempts: int = 5) -> tuple[dict, int]:
        """Read, try, re-read on conflict. Returns (header, conflicts seen)."""
        for conflicts in range(attempts):
            header = self.get_header(order_id)
            try:
                return self.update_status(order_id, new_status, int(header["version"])), conflicts
            except Conflict:
                continue
        raise Conflict(f"{order_id}: still conflicting after {attempts} attempts")

    def flag(self, order_id: str, reason: str) -> None:
        self.table.update_item(Key={"PK": model.order_pk(order_id), "SK": "#META"},
                               UpdateExpression="SET GSI2PK = :f, GSI2SK = :id, flagReason = :r",
                               ConditionExpression=Attr("PK").exists(),
                               ExpressionAttributeValues={":f": "FLAGGED", ":id": order_id, ":r": reason})

    def unflag(self, order_id: str) -> None:
        self.table.update_item(Key={"PK": model.order_pk(order_id), "SK": "#META"},
                               UpdateExpression="REMOVE GSI2PK, GSI2SK, flagReason")

    # -- reads -----------------------------------------------------------------------
    def get_header(self, order_id: str) -> dict:
        item = self.table.get_item(Key={"PK": model.order_pk(order_id), "SK": "#META"}, ConsistentRead=True).get("Item")
        if not item:
            raise KeyError(order_id)
        return item

    def get_order(self, order_id: str) -> dict:
        items = self.table.query(KeyConditionExpression=Key("PK").eq(model.order_pk(order_id)))["Items"]
        if not items:
            raise KeyError(order_id)
        header, lines = items[0], [i for i in items[1:] if i["type"] == "line"]
        return {**header, "lines": lines}

    def _page(self, query_id: str, limit: int, cursor: str | None, **kwargs) -> Page:
        start = model.from_cursor(cursor, query_id, self.secret)
        if start:
            kwargs["ExclusiveStartKey"] = start
        resp = self.table.query(Limit=limit, **kwargs)
        return Page(resp["Items"], model.to_cursor(resp.get("LastEvaluatedKey"), query_id, self.secret))

    def customer_orders(self, customer_id: str, limit: int = 10, cursor: str | None = None) -> Page:
        return self._page(f"customer:{customer_id}", limit, cursor,
                          KeyConditionExpression=Key("PK").eq(model.customer_pk(customer_id))
                          & Key("SK").begins_with("ORDER#"), ScanIndexForward=False)

    def orders_in_status(self, status: str, limit: int = 10, cursor: str | None = None, since: str | None = None) -> Page:
        cond = Key("GSI1PK").eq(f"STATUS#{status}")
        if since:
            cond = cond & Key("GSI1SK").gte(since)
        return self._page(f"status:{status}:{since}", limit, cursor, IndexName="GSI1", KeyConditionExpression=cond)

    def flagged(self) -> list[str]:
        ids, more = [], {}
        while True:  # a query answers at most 1 MB, however few items there are
            resp = self.table.query(IndexName="GSI2", KeyConditionExpression=Key("GSI2PK").eq("FLAGGED"), **more)
            ids += [i["GSI2SK"] for i in resp["Items"]]
            if "LastEvaluatedKey" not in resp:
                return ids
            more = {"ExclusiveStartKey": resp["LastEvaluatedKey"]}
