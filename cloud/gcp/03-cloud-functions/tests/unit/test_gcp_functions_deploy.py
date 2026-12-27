"""Unit: deploy settings checks.

Author: Animesh Kumar Dubey
"""

import pytest

from gcf_lesson import deploy_config
from gcf_lesson.checks import check_function, gcloud_command


@pytest.mark.parametrize("name", ["create-order", "on-order-created"])
def test_lesson_settings_are_clean(name):
    assert check_function(deploy_config(name)) == []


def test_first_draft():
    codes = [p.split()[0] for p in check_function(deploy_config("first-draft"))]
    assert codes == ["GF001", "GF002", "GF003", "GF004", "GF005", "GF007", "GF008", "GF009"]


@pytest.mark.parametrize("runtime,want", [("python314", []), ("python311", []), ("python310", ["GF002"])])
def test_current_runtimes(runtime, want):
    assert [p.split()[0] for p in check_function(deploy_config("create-order") | {"runtime": runtime})] == want


def test_event_trigger_without_retry():
    f = deploy_config("on-order-created") | {"trigger": {"topic": "order-created", "retry": False}}
    assert [p.split()[0] for p in check_function(f)] == ["GF006"]
    assert "--no-retry" in gcloud_command(f)


def test_commands_carry_identity_and_limits():
    http = gcloud_command(deploy_config("create-order"))
    assert "--no-allow-unauthenticated" in http and "--max-instances=20" in http and "--trigger-http" in http
    event = gcloud_command(deploy_config("on-order-created"))
    assert "--trigger-topic=order-created" in event and "--retry" in event
    assert "--set-secrets=INVENTORY_TOKEN=inventory-token:latest" in event


def test_entry_points_exist():
    import main

    for name in ("create-order", "on-order-created"):
        assert callable(getattr(main, deploy_config(name)["entryPoint"]))
