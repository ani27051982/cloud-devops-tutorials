"""Orders in Firestore: create-once in a transaction with its outbox event, guarded status changes,
batched archiving and paged queries.

Author: Animesh Kumar Dubey

Layout:
  customers/{customerId}                  {openOrders}
  orders/{orderId}                        {customerId, status, totalCents, lines, createdAt}
  orders/{orderId}/outbox/{eventId}       {type, published, createdAt, expireAt}
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

TRANSITIONS = {"NEW": {"PAID", "CANCELLED"}, "PAID": {"SHIPPED", "REFUNDED"}, "SHIPPED": set(),
               "CANCELLED": set(), "REFUNDED": set()}
# Operations per commit. Firestore no longer caps a batch at 500 writes, but a commit must stay
# under the 10 MiB request limit and holds its documents' locks until it finishes; small
# commits keep both in check. For millions of writes use BulkWriter (parallel, throttled).
BATCH_LIMIT = 500


class Conflict(Exception):
    """The write would break an invariant: order exists, or the transition is not allowed."""


def now() -> datetime:
    return datetime.now(timezone.utc)


class OrdersRepo:
    def __init__(self, db: firestore.Client, prefix: str = ""):
        self.db = db
        self.orders = db.collection(prefix + "orders")
        self.customers = db.collection(prefix + "customers")
        self.outbox = prefix + "outbox"

    def place(self, order: dict) -> None:
        """Create the order, its outbox event and the customer's counter in one transaction."""
        ref = self.orders.document(order["id"])
        cust = self.customers.document(order["customerId"])
        event = ref.collection(self.outbox).document(f"{order['id']}-created")
        at = order.get("createdAt") or now()

        @firestore.transactional
        def run(tx):
            if ref.get(transaction=tx).exists:  # reads first: a transaction reads before it writes
                raise Conflict(f"order {order['id']} exists")
            tx.create(ref, {**order, "status": "NEW", "createdAt": at})
            tx.create(event, {"type": "order.created", "orderId": order["id"], "published": False,
                              "createdAt": at, "expireAt": at + timedelta(days=7)})
            tx.set(cust, {"openOrders": firestore.Increment(1)}, merge=True)

        run(self.db.transaction())

    def move(self, order_id: str, to: str) -> str:
        """Change status if the transition is allowed from the status read in the same transaction."""
        ref = self.orders.document(order_id)

        @firestore.transactional
        def run(tx):
            snap = ref.get(transaction=tx)
            if not snap.exists:
                raise Conflict(f"order {order_id} not found")
            current = snap.get("status")
            if to not in TRANSITIONS[current]:
                raise Conflict(f"{current} -> {to} not allowed")
            tx.update(ref, {"status": to, f"history.{to}": firestore.SERVER_TIMESTAMP})
            if not TRANSITIONS[to]:  # a final status: the order is no longer open
                tx.set(self.customers.document(snap.get("customerId")), {"openOrders": firestore.Increment(-1)}, merge=True)
            return current

        return run(self.db.transaction(max_attempts=10))

    def archive(self, order_ids: list[str]) -> int:
        """Mark many orders archived, one batched write (atomic) per BATCH_LIMIT orders."""
        done = 0
        for start in range(0, len(order_ids), BATCH_LIMIT):
            batch = self.db.batch()
            for oid in order_ids[start:start + BATCH_LIMIT]:
                batch.update(self.orders.document(oid), {"archived": True})
            batch.commit()
            done += len(order_ids[start:start + BATCH_LIMIT])
        return done

    def customer_orders(self, customer: str, page_size: int = 20, after=None) -> tuple[list[dict], object]:
        """One page of a customer's orders, newest first; pass the returned cursor for the next page."""
        q = (self.orders.where(filter=FieldFilter("customerId", "==", customer))
             .order_by("createdAt", direction=firestore.Query.DESCENDING).limit(page_size))
        if after is not None:
            q = q.start_after(after)
        snaps = list(q.stream())
        return [s.to_dict() | {"id": s.id} for s in snaps], (snaps[-1] if len(snaps) == page_size else None)

    def in_status(self, status: str, limit: int = 50) -> list[dict]:
        q = (self.orders.where(filter=FieldFilter("status", "==", status))
             .order_by("createdAt", direction=firestore.Query.DESCENDING).limit(limit))
        return [s.to_dict() | {"id": s.id} for s in q.stream()]

    def unpublished(self, limit: int = 100) -> list[dict]:
        """Outbox events across all orders (a collection group query), oldest first."""
        q = (self.db.collection_group(self.outbox).where(filter=FieldFilter("published", "==", False))
             .order_by("createdAt").limit(limit))
        return [s.to_dict() | {"path": s.reference.path} for s in q.stream()]

    def open_orders(self, customer: str) -> int:
        snap = self.customers.document(customer).get()
        return snap.get("openOrders") if snap.exists else 0

