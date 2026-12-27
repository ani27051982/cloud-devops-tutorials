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
    ("CMD /orders", None),  # busybox execs it, dash (Debian, Ubuntu) stays PID 1
    ("CMD exec /orders", True),
    ("CMD cd /srv && exec /orders", True),
    ("CMD exec /orders $(cat /args)", True),
    ("CMD /orders $(cat /args)", None),
    ("CMD exec /orders | tee /tmp/log", False),
    ("CMD migrate | tee /tmp/log && exec /orders", True),  # that pipe is over when exec runs
    ("CMD exec /orders $(sort /args | uniq)", True),       # and this one belongs to the substitution
    ("CMD sidecar & exec /orders", True),
    ("CMD sidecar & /orders", None),
    ("CMD /orders & wait", False),
    ("CMD /orders &", False),
    ("CMD /orders 2>&1 | tee /tmp/log", False),
    ("CMD trap 'echo bye' TERM; /orders", False),
    ("CMD echo starting && /orders", None),
    ("CMD test -f /ready || exec /orders", None),  # exec runs only if the test fails
    ('CMD ["sh", "-c", "/orders 2>&1 | tee /tmp/log"]', False),
    ('CMD ["/bin/bash", "-ec", "cd /srv; exec /orders"]', True),
    ('CMD ["/bin/sh", "-c", "/orders"]', None),
    ('ENTRYPOINT ["/bin/sh", "-c"]\nCMD ["/orders | cat"]', False),
    ('ENTRYPOINT ["/entrypoint.sh"]', None),  # copied from a file: not in the Dockerfile
    ('ENTRYPOINT ["/bin/sh", "/entrypoint.sh"]', None),
    ('CMD ["/old"]\nENTRYPOINT ["/orders"]\nCMD ["--port", "8080"]', True),
    ('ENTRYPOINT ["/orders"]\nENTRYPOINT ["sh", "-c", "/orders | cat"]', False),
    ('ENTRYPOINT ["/sbin/tini", "--", "/orders"]', True),
    ('ENTRYPOINT ["dumb-init", "/orders"]', True),
    ("COPY <<'EOF' /e.sh\n#!/bin/sh\n/orders\nEOF\nENTRYPOINT [\"/e.sh\"]", False),
    ("COPY <<'EOF' /e.sh\n#!/bin/sh\nexec /orders \"$@\"\nEOF\nENTRYPOINT [\"/e.sh\"]", True),
])
def test_rules(tmp_path, body, expected):
    assert verdict(tmp_path, body) is expected


def test_only_the_last_entrypoint_counts(tmp_path):
    f = tmp_path / "Dockerfile"
    f.write_text('FROM busybox:1.37.0 AS s\nCMD ["/old"]\nENTRYPOINT ["/orders"]\nCMD ["--port", "8080"]\n')
    assert pid1.check(f)["s"]["pid1"] == "/orders (exec form)"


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
