"""Stand-ins for Functions bindings, so the functions run as plain Python in unit tests.

Author: Animesh Kumar Dubey
"""

import json

import azure.functions as func


class Out:
    """func.Out[T]: the function calls set(); the test reads get()."""

    def __init__(self):
        self.value = None

    def set(self, value):
        self.value = value

    def get(self):
        return self.value


def request(method: str, url: str, body=None, headers=None, route_params=None) -> func.HttpRequest:
    data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else b""
    return func.HttpRequest(method=method, url=url, body=data, headers=headers or {}, route_params=route_params or {})


def queue_message(body: str) -> func.QueueMessage:
    return func.QueueMessage(id="m-1", body=body.encode())
