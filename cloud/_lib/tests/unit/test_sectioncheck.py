"""Unit tests for sectioncheck: each rule reports the mistake it exists for.

Author: Animesh Kumar Dubey
"""

import sectioncheck as sc

GOOD_README = "\n".join(["# Lesson", "", sc.AUTHOR, ""] + [f"{p}\n\ntext\n" for p in sc.README_PARTS]
                        + ["```mermaid", "graph LR", "```", "![arch](docs/architecture.png)", "[up](../README.md)"])


def make_lesson(root, readme=GOOD_README, tests=("unit", "regression", "integration")):
    lesson = root / "01-demo"
    (lesson / "docs").mkdir(parents=True)
    for f in sc.LESSON_FILES:
        (lesson / f).write_text("x")
    (lesson / "README.md").write_text(readme)
    (root / "README.md").write_text("section")
    for t in tests:
        (lesson / "tests" / t).mkdir(parents=True)
        (lesson / "tests" / t / "test_x.py").write_text("")
    return lesson


def test_a_complete_lesson_has_no_problems(tmp_path):
    assert sc.lesson_problems(make_lesson(tmp_path)) == []


def test_missing_files_and_tests(tmp_path):
    lesson = make_lesson(tmp_path, tests=("unit",))
    (lesson / "Makefile").unlink()
    (lesson / "README.md").unlink()
    assert sc.lesson_problems(lesson) == ["01-demo: missing README.md", "01-demo: missing Makefile",
                                          "01-demo: no tests/regression/test_*.py",
                                          "01-demo: no tests/integration/test_*.py"]


def test_readme_rules(tmp_path):
    parts = list(sc.README_PARTS)
    parts[0], parts[1] = parts[1], parts[0]  # two parts swapped
    text = "\n".join(["# Lesson", ""] + [f"{p}\n" for p in parts[:-1]] + ["[gone](./nope.md)"])
    problems = sc.lesson_problems(make_lesson(tmp_path, readme=text))
    assert problems == [
        "01-demo: README has no author line under the title",
        f"01-demo: README part '{sc.README_PARTS[1]}' is out of order",
        f"01-demo: README lacks '{sc.README_PARTS[-1]}'",
        "01-demo: README needs the PNG and a Mermaid diagram",
        "01-demo: README links to missing ./nope.md",
    ]


def test_header_problems_list_files_without_the_author(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "ROOT", tmp_path)
    (tmp_path / "golden").mkdir()
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "ok.py").write_text(f'"""Doc.\n\n{sc.AUTHOR}\n"""\n')
    (tmp_path / "bad.sh").write_text("#!/bin/sh\necho hi\n")
    (tmp_path / "Dockerfile").write_text("FROM scratch\n")
    (tmp_path / "data.json").write_text("{}")
    (tmp_path / "golden" / "out.yaml").write_text("a: 1\n")
    (tmp_path / "__pycache__" / "x.py").write_text("")
    assert sc.header_problems(tmp_path) == ["Dockerfile", "bad.sh"]


def test_requirement_problems_want_exact_pins(tmp_path):
    req = tmp_path / "requirements.txt"
    req.write_text("# comment\nboto3==1.45.3\nrequests>=2\nmoto[s3]==5.2.7  # extras are fine\nflask\n")
    assert sc.requirement_problems(req) == ["requirements.txt: 'requests>=2' is not an exact pin",
                                            "requirements.txt: 'flask' is not an exact pin"]


def test_lessons_and_workflows_of_this_repository():
    assert [p.name[:2] for p in sc.lessons("aws")] == ["01", "02", "03", "04", "05", "06"]
    assert sc.workflow("aws.yml")["name"] == "Cloud AWS"
    assert sc.workflow_images("aws.yml") >= {"motoserver/moto:5.2.7"}
