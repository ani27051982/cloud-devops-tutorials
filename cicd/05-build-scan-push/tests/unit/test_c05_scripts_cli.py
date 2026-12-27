"""Unit tests for push-tags.sh (with a stand-in docker) and the corners of trivy_gate.py.

Author: Animesh Kumar Dubey
"""

import datetime as dt
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
PUSH = LESSON / "scripts" / "push-tags.sh"
GATE_PY = LESSON / "scripts" / "trivy_gate.py"
gate = cicdkit.load_module(GATE_PY)
DIGEST = "sha256:" + "ab" * 32

# docker push prints the digest on its last line; the stand-in does the same and logs every call.
DOCKER = f"""\
printf '%s\\n' "$*" >>"$DOCKER_LOG"
if [ "$1" = push ]; then
  echo "The push refers to repository [$2]"
  echo "main: digest: {DIGEST} size: 1573"
fi
"""


def push(stub_bin, tmp_path, tags, *args):
    stub_bin.add("docker", DOCKER)
    env = stub_bin.env(DOCKER_LOG=str(tmp_path / "docker.log"))
    if tags is not None:
        env["TAGS"] = tags
    else:
        env.pop("TAGS", None)
    return subprocess.run([str(PUSH), *args], env=env, text=True, capture_output=True, timeout=60)


def test_push_tags_tags_and_pushes_each_name(stub_bin, tmp_path):
    out = push(stub_bin, tmp_path, "reg/orders:main\n\nreg/orders:sha-0123456\n", "orders:ci")
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == [f"pushed reg/orders:main {DIGEST}", f"pushed reg/orders:sha-0123456 {DIGEST}"]
    assert (tmp_path / "docker.log").read_text().splitlines() == [
        "tag orders:ci reg/orders:main", "push reg/orders:main",
        "tag orders:ci reg/orders:sha-0123456", "push reg/orders:sha-0123456"]


def test_push_tags_fails_when_there_is_no_name(stub_bin, tmp_path):
    out = push(stub_bin, tmp_path, "\n\n", "orders:ci")
    assert out.returncode == 1
    assert "push-tags: TAGS had no image names" in out.stderr
    assert not (tmp_path / "docker.log").exists()


def test_push_tags_stops_at_the_first_failed_push(stub_bin, tmp_path):
    stub_bin.add("docker", 'printf "%s\\n" "$*" >>"$DOCKER_LOG"; [ "$1" = push ] && { echo denied >&2; exit 1; }; exit 0\n')
    env = stub_bin.env(DOCKER_LOG=str(tmp_path / "docker.log"), TAGS="reg/a:1\nreg/a:2")
    out = subprocess.run([str(PUSH), "orders:ci"], env=env, text=True, capture_output=True, timeout=60)
    assert out.returncode != 0
    assert (tmp_path / "docker.log").read_text().splitlines() == ["tag orders:ci reg/a:1", "push reg/a:1"]


@pytest.mark.parametrize("args,tags,message", [
    ([], "reg/a:1", "usage: push-tags.sh <local image>"),
    (["orders:ci"], None, "TAGS must list the image names, one per line"),
])
def test_push_tags_usage(stub_bin, tmp_path, args, tags, message):
    out = push(stub_bin, tmp_path, tags, *args)
    assert out.returncode != 0 and message in out.stderr


def test_allowlist_dates_written_as_text():
    entries = gate.load_allowlist({"accepted": [{"id": "CVE-1", "reason": "r", "expires": "2026-07-01"}]})
    assert entries[0]["expires"] == dt.date(2026, 7, 1)
    with pytest.raises(gate.GateError, match="allowlist entry 1 expires is not a YYYY-MM-DD date"):
        gate.load_allowlist({"accepted": [{"id": "CVE-1", "reason": "r", "expires": "next week"}]})
    assert gate.load_allowlist(None) == []


CRITICAL = LESSON / "fixtures" / "reports" / "critical-fixed.json"


@pytest.mark.parametrize("fail_on", ["", " , "])
def test_a_gate_without_a_severity_is_an_error_not_a_pass(fail_on, capsys):
    """--fail-on "$UNSET" must not turn the gate off."""
    assert gate.main([str(CRITICAL), "--fail-on", fail_on]) == 2
    assert "--fail-on names no severity" in capsys.readouterr().err


@pytest.mark.parametrize("text,message", [
    ("accepted:\n  - id: [\n", "not valid YAML"),
    ("accepted:\n  - CVE-0000-1001\n", "allowlist entry 1 is not a mapping"),
    ("accepted: {id: CVE-0000-1001}\n", "accepted must be a list"),
    ("- id: CVE-0000-1001\n", "accepted must be a list"),
])
def test_an_unreadable_allowlist_exits_2(tmp_path, capsys, text, message):
    path = tmp_path / "allowlist.yaml"
    path.write_text(text)
    assert gate.main([str(CRITICAL), "--allowlist", str(path)]) == 2
    assert message in capsys.readouterr().err


def test_an_expiry_with_a_time_counts_as_its_date():
    (entry,) = gate.load_allowlist({"accepted": [{"id": "CVE-1", "reason": "r", "expires": dt.datetime(2099, 12, 31, 8)}]})
    assert entry["expires"] == dt.date(2099, 12, 31)


def test_a_renewed_entry_counts_when_the_old_one_is_still_listed(tmp_path, capsys):
    path = tmp_path / "allowlist.yaml"
    path.write_text("accepted:\n  - {id: CVE-0000-1001, reason: first, expires: 2026-01-31}\n"
                    "  - {id: CVE-0000-1001, reason: renewed, expires: 2099-12-31}\n")
    assert gate.main([str(CRITICAL), "--allowlist", str(path), "--today", "2026-06-01"]) == 0
    assert "accepted until 2099-12-31: CVE-0000-1001 (renewed)" in capsys.readouterr().out


def test_gate_runs_as_a_program(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [str(GATE_PY), str(LESSON / "fixtures" / "reports" / "clean.json")])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(GATE_PY), run_name="__main__")
    assert done.value.code == 0
    assert "gate: PASS (0 blocking CRITICAL)" in capsys.readouterr().out
