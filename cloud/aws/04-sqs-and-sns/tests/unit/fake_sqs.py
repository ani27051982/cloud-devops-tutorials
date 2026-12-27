"""A deterministic in-memory SQS queue for unit tests: visibility timeout, receive counts, redrive.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from types import SimpleNamespace


@dataclass
class _Msg:
    id: str
    body: str
    visible_at: float = 0.0
    receives: int = 0
    handle: str = ""


class MessageNotInflight(Exception):
    """What SQS answers when the visibility timeout has already ended."""


@dataclass
class FakeSQS:
    visibility_s: float = 30
    max_receive: int = 3
    now: float = 0.0
    messages: list = field(default_factory=list)
    dlq: list = field(default_factory=list)
    exceptions: SimpleNamespace = field(default_factory=lambda: SimpleNamespace(MessageNotInflight=MessageNotInflight))
    _ids: itertools.count = field(default_factory=itertools.count)

    def send(self, body: str) -> None:
        self.messages.append(_Msg(f"m{next(self._ids)}", body))

    def receive_message(self, QueueUrl, MaxNumberOfMessages=1, WaitTimeSeconds=0, **_):
        out = []
        for m in list(self.messages):
            if len(out) == MaxNumberOfMessages:
                break
            if m.visible_at > self.now:
                continue
            if m.receives >= self.max_receive:  # SQS redrives on the receive after the limit
                self.messages.remove(m)
                self.dlq.append(m)
                continue
            m.receives += 1
            m.visible_at = self.now + self.visibility_s
            m.handle = f"{m.id}-{m.receives}"
            out.append({"MessageId": m.id, "Body": m.body, "ReceiptHandle": m.handle,
                        "Attributes": {"ApproximateReceiveCount": str(m.receives)}})
        return {"Messages": out} if out else {}

    def _find(self, handle):
        return next((m for m in self.messages if m.handle == handle), None)

    def delete_message(self, QueueUrl, ReceiptHandle):
        m = self._find(ReceiptHandle)
        if m:
            self.messages.remove(m)

    def change_message_visibility(self, QueueUrl, ReceiptHandle, VisibilityTimeout):
        m = self._find(ReceiptHandle)
        if m and m.visible_at <= self.now:
            raise MessageNotInflight(m.id)
        if m:
            m.visible_at = self.now + VisibilityTimeout
