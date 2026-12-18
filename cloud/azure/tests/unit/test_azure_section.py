"""Section checks for cloud/azure: lessons complete, headers, pins, workflow images and jobs.

Author: Animesh Kumar Dubey
"""

import cloudkit
import sectioncheck as sc

PROVIDER = "azure"
WORKFLOW = "azure.yml"


def test_six_lessons():
    assert [p.name[:2] for p in sc.lessons(PROVIDER)] == ["01", "02", "03", "04", "05", "06"]


def test_every_lesson_is_complete():
    assert [p for lesson in sc.lessons(PROVIDER) for p in sc.lesson_problems(lesson)] == []


def test_every_file_names_its_author():
    assert sc.header_problems(sc.CLOUD / PROVIDER) == []


def test_requirements_are_exact_pins():
    assert sc.requirement_problems(sc.CLOUD / PROVIDER / "requirements.txt") == []
    assert sc.requirement_problems(sc.CLOUD / PROVIDER / "03-functions" / "requirements.txt") == []


def test_function_app_pin_matches_the_section():
    section = (sc.CLOUD / PROVIDER / "requirements.txt").read_text()
    app = (sc.CLOUD / PROVIDER / "03-functions" / "requirements.txt").read_text()
    pin = next(line for line in app.splitlines() if line.startswith("azure-functions=="))
    assert pin in section.splitlines()


def test_workflow_uses_the_fixture_images():
    images = sc.workflow_images(WORKFLOW)
    assert images and images <= set(cloudkit.IMAGES.values()) | {"orders:dev"}
    assert {cloudkit.AZURITE_IMAGE, cloudkit.COSMOS_IMAGE} <= images


def test_servicebus_compose_uses_the_fixture_images():
    compose = (sc.CLOUD / PROVIDER / "04-service-bus" / "emulator" / "docker-compose.yaml").read_text()
    assert cloudkit.SERVICEBUS_IMAGE in compose and cloudkit.MSSQL_IMAGE in compose


def test_workflow_shape():
    wf = sc.workflow(WORKFLOW)
    assert set(wf["jobs"]) == {"checks", "integration", "servicebus"}
    assert wf["jobs"]["integration"]["needs"] == "checks"
    assert wf["jobs"]["servicebus"]["needs"] == "checks"
    assert "vars.RUN_SERVICEBUS_EMULATOR" in wf["jobs"]["servicebus"]["if"]  # opt-in: licences
    assert wf["concurrency"]["group"].startswith(PROVIDER + "-")
