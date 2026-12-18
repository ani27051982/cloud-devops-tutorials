"""The PID 1 rules on small Dockerfiles, and on every stage of this lesson's Dockerfile.

Author: Animesh Kumar Dubey
"""

import importlib.util
from pathlib import Path

import pytest

from dockerlib import exec_form, instructions, stages

LESSON = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("pid1_check", LESSON / "pid1_check.py")
pid1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pid1)


def verdict(tmp_path, body: str) -> bool | None:
    f = tmp_path / "Dockerfile"
    f.write_text("FROM busybox:1.37.0 AS s\n" + body + "\n")
    return pid1.check(f)["s"]["sigterm_reaches_app"]


@pytest.mark.parametrize("body,expected", [
    ('ENTRYPOINT ["/orders"]', True),
    ('CMD ["/orders", "--port", "8080"]', True),
    ("CMD /orders", True),
    ("CMD /orders 2>&1 | tee /tmp/log", False),
    ("CMD trap 'echo bye' TERM; /orders", False),
    ("CMD echo starting && /orders", None),
    ('ENTRYPOINT ["/sbin/tini", "--", "/orders"]', True),
    ('ENTRYPOINT ["dumb-init", "/orders"]', True),
    ("COPY <<'EOF' /e.sh\n#!/bin/sh\n/orders\nEOF\nENTRYPOINT [\"/e.sh\"]", False),
    ("COPY <<'EOF' /e.sh\n#!/bin/sh\nexec /orders \"$@\"\nEOF\nENTRYPOINT [\"/e.sh\"]", True),
])
def test_rules(tmp_path, body, expected):
    assert verdict(tmp_path, body) is expected


def test_lesson_targets():
    got = {name: v["sigterm_reaches_app"] for name, v in pid1.check(LESSON / "Dockerfile").items()}
    assert got == {"shell-form": False, "script-no-exec": False, "script-exec": True, "tini": True,
                   "exec-form": True}


def test_default_target_is_the_right_one():
    final = stages(LESSON / "Dockerfile")[-1]
    assert final["name"] == "exec-form"
    entry = [a for k, a in final["instructions"] if k == "ENTRYPOINT"][0]
    assert exec_form(entry)


def test_tini_download_is_verified():
    add = [a for k, a in instructions(LESSON / "Dockerfile") if k == "ADD"]
    assert add and all("--checksum=sha256:" in a for a in add), "a downloaded binary needs a checksum"
    assert "/v0.19.0/" in add[0]


def test_heredoc_scripts_are_parsed():
    scripts = [a for k, a in instructions(LESSON / "Dockerfile") if k == "COPY" and "<<" in a]
    assert len(scripts) == 2
    assert scripts[1].splitlines()[-1] == 'exec /orders "$@"'
