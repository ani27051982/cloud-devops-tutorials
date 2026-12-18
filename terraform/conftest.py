"""Section-wide pytest setup for the Terraform lessons.

Author: Animesh Kumar Dubey

* puts ``terraform/_lib`` on ``sys.path`` so every lesson's tests can ``import tfkit``
  and ``import hclrules``;
* provides the fixtures the integration tests share: ``moto`` (one Moto S3/EC2
  emulator container per test session) and ``workdir`` (a throwaway copy of a
  lesson folder, so a test never writes state or ``.terraform/`` into the repo).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "_lib"))

import tfkit  # noqa: E402


@pytest.fixture(scope="session")
def moto():
    """Start ``motoserver/moto`` once per session and yield its endpoint URL."""
    with tfkit.moto_server() as endpoint:
        yield endpoint


@pytest.fixture
def workdir(tmp_path):
    """``workdir(src)`` copies a lesson folder (or a sub-folder) into ``tmp_path`` and returns the copy."""
    def _copy(src: Path, name: str | None = None) -> Path:
        return tfkit.copy_config(Path(src), tmp_path / (name or Path(src).name))
    return _copy
