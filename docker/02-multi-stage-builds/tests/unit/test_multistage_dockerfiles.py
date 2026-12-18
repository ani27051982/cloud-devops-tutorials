"""Static rules for the three multi-stage Dockerfiles: stages, pinned bases, nonroot, exec form.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path

import pytest

from dockerlib import ORDERS, exec_form, instructions, is_exact_tag, stages

LESSON = Path(__file__).resolve().parents[2]
DOCKERFILES = {lang: LESSON / lang / "Dockerfile" for lang in ("go", "java", "python")}
RUNTIME_BASES = {
    "go": "gcr.io/distroless/static-debian12:nonroot",
    "java": "gcr.io/distroless/base-debian12:nonroot",
    "python": "python:3.13.18-slim-trixie",
}
JLINK_MODULES = {"java.base", "java.compiler", "java.desktop", "java.instrument", "java.management", "java.naming",
                 "java.net.http", "java.prefs", "java.rmi", "java.scripting", "java.security.jgss", "java.sql",
                 "jdk.jfr", "jdk.unsupported"}


@pytest.mark.parametrize("lang", DOCKERFILES)
def test_build_and_runtime_are_separate_stages(lang):
    st = stages(DOCKERFILES[lang])
    assert len(st) >= 2, "a multi-stage build has at least a build stage and a runtime stage"
    assert st[-1]["name"] == "runtime"
    assert st[-1]["base"] == RUNTIME_BASES[lang]
    for s in st[:-1]:
        assert s["base"] != st[-1]["base"] or lang == "python", "the toolchain must not be the runtime base"


@pytest.mark.parametrize("lang", DOCKERFILES)
def test_every_base_is_pinned(lang):
    for s in stages(DOCKERFILES[lang]):
        assert is_exact_tag(s["base"]), f"{s['base']} is not pinned to an exact version"


@pytest.mark.parametrize("lang", DOCKERFILES)
def test_runtime_stage_runs_as_nonroot_in_exec_form(lang):
    final = stages(DOCKERFILES[lang])[-1]["instructions"]
    keywords = [k for k, _ in final]
    assert ("USER", "65532:65532") in final
    entrypoint = [a for k, a in final if k == "ENTRYPOINT"]
    assert len(entrypoint) == 1 and exec_form(entrypoint[0]), "exec form: the app is PID 1 and gets SIGTERM"
    assert keywords.index("USER") < keywords.index("ENTRYPOINT")


@pytest.mark.parametrize("lang", DOCKERFILES)
def test_runtime_stage_only_copies_from_earlier_stages(lang):
    st = stages(DOCKERFILES[lang])
    names = {s["name"] for s in st[:-1]}
    copies = [a for k, a in st[-1]["instructions"] if k == "COPY" and a.startswith("--from=")]
    assert copies, "the runtime stage takes its files from a build stage"
    for args in copies:
        assert args.split()[0].removeprefix("--from=") in names


@pytest.mark.parametrize("lang", ["go", "java"])
def test_distroless_runtime_has_no_run(lang):
    keywords = [k for k, _ in stages(DOCKERFILES[lang])[-1]["instructions"]]
    assert "RUN" not in keywords, "distroless has no shell: a RUN there cannot work"


def test_python_venv_is_built_on_the_runtime_base():
    st = stages(DOCKERFILES["python"])
    assert st[0]["base"] == st[-1]["base"], "the venv's python symlink must resolve in the runtime stage"
    assert ("COPY", "--from=build /opt/venv /opt/venv") in st[-1]["instructions"]
    env = " ".join(a for k, a in st[-1]["instructions"] if k == "ENV")
    assert "PATH=/opt/venv/bin:$PATH" in env and "PYTHONDONTWRITEBYTECODE=1" in env


def test_java_layers_are_copied_least_changed_first():
    copies = [a.split()[1] for k, a in stages(DOCKERFILES["java"])[-1]["instructions"]
              if k == "COPY" and a.startswith("--from=build")]
    assert copies == ["/out/dependencies/", "/out/spring-boot-loader/", "/out/snapshot-dependencies/",
                      "/out/application/"]


def test_java_jlink_modules():
    run = [a for k, a in stages(DOCKERFILES["java"])[1]["instructions"] if k == "RUN"][0]
    modules = set(run.split("--add-modules ")[1].split()[0].split(","))
    assert modules == JLINK_MODULES
    assert "jdk.unsupported" in modules, "sun.misc.Signal (the SIGTERM handler) lives in jdk.unsupported"
    for flag in ("--strip-debug", "--no-man-pages", "--no-header-files", "--compress=zip-6"):
        assert flag in run


def test_java_entrypoint_respects_container_memory():
    entry = json.loads([a for k, a in instructions(DOCKERFILES["java"]) if k == "ENTRYPOINT"][0])
    assert entry[0] == "/opt/jre/bin/java"
    assert "-XX:MaxRAMPercentage=75" in entry and "-XX:+ExitOnOutOfMemoryError" in entry


def test_single_stage_counterexample_is_single_stage():
    assert len(stages(LESSON / "go" / "Dockerfile.single-stage")) == 1


@pytest.mark.parametrize("lang,excluded", [("python", ["tests", "**/__pycache__"]), ("java", ["target", "src/test"])])
def test_dockerignore_keeps_tests_and_outputs_out(lang, excluded):
    lines = (ORDERS / lang / ".dockerignore").read_text().splitlines()
    for pattern in excluded:
        assert pattern in lines
