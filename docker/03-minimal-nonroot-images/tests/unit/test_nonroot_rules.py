"""Static rules: every orders image runs as a fixed non-root UID, the hardened Python image drops setuid.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import pytest

from dockerlib import MULTI_STAGE, exec_form, stages

LESSON = Path(__file__).resolve().parents[2]
DOCKERFILES = {
    "go-02": MULTI_STAGE / "go" / "Dockerfile",
    "java-02": MULTI_STAGE / "java" / "Dockerfile",
    "python-02": MULTI_STAGE / "python" / "Dockerfile",
    "java-03": LESSON / "java" / "Dockerfile",
    "python-03": LESSON / "python" / "Dockerfile",
}


def flags() -> list[str]:
    return [line.strip() for line in (LESSON / "hardened.flags").read_text().splitlines()
            if line.strip() and not line.startswith("#")]


@pytest.mark.parametrize("name", DOCKERFILES)
def test_runtime_user_is_numeric_and_not_root(name):
    final = stages(DOCKERFILES[name])[-1]["instructions"]
    users = [a for k, a in final if k == "USER"]
    assert users, "no USER: the container runs as root"
    uid, _, gid = users[-1].partition(":")
    assert uid.isdigit() and gid.isdigit(), "numeric UID:GID, so Kubernetes runAsNonRoot can verify it"
    assert int(uid) >= 10000 or int(uid) == 65532
    assert [k for k, _ in final][-1] == "ENTRYPOINT" and exec_form(final[-1][1])


@pytest.mark.parametrize("name", DOCKERFILES)
def test_no_writable_code_and_no_privilege_tools(name):
    text = DOCKERFILES[name].read_text()
    for bad in ("--chown", "chmod 777", "sudo", "apt-get install"):
        assert bad not in text, f"{name}: {bad}"


def test_hardened_python_drops_setuid_and_creates_a_fixed_user():
    run = " ".join(a for k, a in stages(DOCKERFILES["python-03"])[-1]["instructions"] if k == "RUN")
    assert "find / -xdev -perm /6000 -type f -exec chmod a-s {} +" in run
    assert "--uid 10001" in run and "--shell /usr/sbin/nologin" in run and "--no-create-home" in run


def test_java_runtime_is_distroless():
    assert stages(DOCKERFILES["java-03"])[-1]["base"] == "gcr.io/distroless/java21-debian12:nonroot"


def test_hardened_flags():
    f = flags()
    for required in ("--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges"):
        assert required in f
    tmpfs = [x for x in f if x.startswith("--tmpfs=/tmp")]
    assert tmpfs and "noexec" in tmpfs[0] and "nosuid" in tmpfs[0]
    assert not [x for x in f if x.startswith("--cap-add") or x == "--privileged"]
