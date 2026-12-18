"""Section checks for cloud/gcp: lessons complete, headers, pins, workflow images and jobs.

Author: Animesh Kumar Dubey
"""

import cloudkit
import sectioncheck as sc

PROVIDER = "gcp"
WORKFLOW = "gcp.yml"
FUNCTION_REQS = sc.CLOUD / PROVIDER / "03-cloud-functions" / "function" / "requirements.txt"


def test_six_lessons():
    assert [p.name[:2] for p in sc.lessons(PROVIDER)] == ["01", "02", "03", "04", "05", "06"]


def test_every_lesson_is_complete():
    assert [p for lesson in sc.lessons(PROVIDER) for p in sc.lesson_problems(lesson)] == []


def test_every_file_names_its_author():
    assert sc.header_problems(sc.CLOUD / PROVIDER) == []


def test_requirements_are_exact_pins():
    assert sc.requirement_problems(sc.CLOUD / PROVIDER / "requirements.txt") == []
    assert sc.requirement_problems(FUNCTION_REQS) == []


def test_function_pins_match_the_section():
    section = set((sc.CLOUD / PROVIDER / "requirements.txt").read_text().splitlines())
    pins = [line for line in FUNCTION_REQS.read_text().splitlines() if "==" in line]
    assert pins and set(pins) <= section


def test_workflow_uses_the_fixture_images():
    images = sc.workflow_images(WORKFLOW)
    assert images and images <= set(cloudkit.IMAGES.values()) | {"orders:dev"}
    assert {cloudkit.GCLOUD_EMULATORS_IMAGE, cloudkit.FAKE_GCS_IMAGE} <= images


def test_workflow_shape():
    wf = sc.workflow(WORKFLOW)
    assert set(wf["jobs"]) == {"checks", "integration"}
    assert wf["jobs"]["integration"]["needs"] == "checks"
    assert wf["concurrency"]["group"].startswith(PROVIDER + "-")
