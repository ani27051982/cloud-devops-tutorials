"""pytest wiring for the cloud/ section: lesson code on sys.path and one emulator per session.

Author: Animesh Kumar Dubey

* every lesson folder (``cloud/<provider>/NN-name``) is put on ``sys.path`` so a test
  imports the lesson's own package by name (each package name is unique in the section),
  and so is a lesson's ``function/`` folder (code deployed as it is, e.g. a Cloud Function);
* ``cloud/_lib`` is put on ``sys.path`` for ``cloudkit``, the emulator helpers;
* the emulator fixtures below start each emulator once per test session (Docker), or
  use the one CI already started as a job service when its environment variable is set;
* a provider folder whose SDKs are not installed is left out of collection and named in
  the summary, so a repository-wide ``make unit`` with only requirements-dev.txt still runs.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "_lib"))
for lesson in sorted(HERE.glob("*/[0-9][0-9]-*")):
    if lesson.is_dir():
        sys.path.insert(0, str(lesson))
        if (lesson / "function").is_dir():
            sys.path.insert(0, str(lesson / "function"))

import cloudkit  # noqa: E402  (needs the path above)

# the top-level modules each provider's requirements.txt installs
SDKS = {
    "aws": ["boto3"],
    "azure": ["azure.identity", "azure.storage.blob", "azure.storage.queue", "azure.servicebus", "azure.cosmos", "azure.functions"],
    "gcp": ["google.auth", "google.cloud.storage", "google.cloud.pubsub", "google.cloud.firestore", "functions_framework", "cryptography"],
}
_left_out: set[str] = set()


def _missing(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is None
    except ImportError:
        return True


def pytest_ignore_collect(collection_path, config):
    path = Path(collection_path).resolve()
    if HERE not in path.parents:
        return None
    provider = path.relative_to(HERE).parts[0]
    if provider in SDKS and any(_missing(m) for m in SDKS[provider]):
        path = HERE / provider
        asked = [Path(config.invocation_params.dir, a.split("::")[0]).resolve() for a in config.args]
        if any(path == a or a in path.parents or path in a.parents for a in asked):
            _left_out.add(provider)  # named in the summary only when the run asked for it
        return True
    return None


def pytest_terminal_summary(terminalreporter):
    for provider in sorted(_left_out):
        terminalreporter.write_line(
            f"cloud/{provider} not collected: its SDKs are missing (pip install -r cloud/{provider}/requirements.txt)", yellow=True)


@pytest.fixture(scope="session")
def moto_endpoint():
    """A Moto server (AWS APIs). CI: the ``moto`` job service via $MOTO_ENDPOINT."""
    with cloudkit.moto() as url:
        yield url


@pytest.fixture(scope="session")
def azurite_blob_endpoint():
    """Azurite's blob service. CI: the ``azurite`` job service via $AZURITE_BLOB_ENDPOINT."""
    with cloudkit.azurite() as url:
        yield url


@pytest.fixture(scope="session")
def cosmos_endpoint():
    """The Cosmos DB Linux emulator (vnext, NoSQL API over http). CI: $COSMOS_ENDPOINT."""
    with cloudkit.cosmos() as url:
        yield url


@pytest.fixture(scope="session")
def servicebus_connection_string():
    """The Service Bus emulator is opt-in (it needs SQL Server and a licence acceptance)."""
    yield cloudkit.servicebus()


@pytest.fixture(scope="session")
def pubsub_emulator_host():
    with cloudkit.gcloud_emulator("pubsub") as host:
        yield host


@pytest.fixture(scope="session")
def firestore_emulator_host():
    with cloudkit.gcloud_emulator("firestore") as host:
        yield host


@pytest.fixture(scope="session")
def gcs_endpoint():
    with cloudkit.fake_gcs() as url:
        yield url
