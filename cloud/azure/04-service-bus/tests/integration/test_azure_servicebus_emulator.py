"""Integration: the same queue scenarios against the Service Bus emulator.

Author: Animesh Kumar Dubey

Opt-in: the emulator needs SQL Server and two licences accepted (see the README). The
tests skip unless $SERVICEBUS_CONNECTION_STRING points at a running emulator started
with emulator/docker-compose.yaml (CI's ``servicebus`` job does this when the repository
variable RUN_SERVICEBUS_EMULATOR is "true").
"""

import time

import pytest
from azure.servicebus import ServiceBusClient

from sbus_lesson import contract


@pytest.fixture(scope="module")
def client(servicebus_connection_string):
    with ServiceBusClient.from_connection_string(servicebus_connection_string) as c:
        yield c


@pytest.mark.parametrize("scenario", contract.SCENARIOS, ids=lambda f: f.__name__)
def test_scenario(client, scenario):
    scenario(client, 3, time.sleep)
