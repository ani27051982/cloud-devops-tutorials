"""Unit: probe replay and the HTTP scale arithmetic, with no network.

Author: Animesh Kumar Dubey
"""

import pytest

from aca_lesson import load
from aca_lesson.probes import Probe, probes, replicas_for, run, summary


def scripted(*statuses):
    it = iter(statuses)
    return lambda url, timeout: next(it)


def no_sleep(_):
    return None


def test_probes_read_from_yaml_with_defaults():
    c = load("containerapp")["properties"]["template"]["containers"][0]
    p = probes(c)
    assert set(p) == {"Startup", "Liveness", "Readiness"}
    assert p["Startup"].budget == 60 and p["Startup"].path == "/healthz/ready"
    draft = probes(load("first-draft")["properties"]["template"]["containers"][0])
    assert draft["Liveness"].timeout == 1  # the platform default when the YAML leaves it out


def test_passes_on_first_success_after_failures():
    p = Probe("Startup", "/healthz/ready", 8080, 2, 5, 1, 0)
    assert run(p, "http://x", get=scripted(503, 0, 503, 200), sleep=no_sleep) == (True, 4, [503, 0, 503, 200])


def test_fails_after_threshold_in_a_row():
    p = Probe("Liveness", "/healthz/live", 8080, 1, 3, 1, 0)
    assert run(p, "http://x", get=scripted(503, 503, 503, 200), sleep=no_sleep) == (False, 3, [503, 503, 503])


def test_redirect_counts_as_success_and_404_does_not():
    p = Probe("Readiness", "/r", 8080, 1, 1, 1, 0)
    assert run(p, "http://x", get=scripted(302), sleep=no_sleep)[0] is True
    assert run(p, "http://x", get=scripted(404), sleep=no_sleep)[0] is False


def test_url_joins_path():
    seen = []
    p = Probe("Readiness", "/healthz/ready", 8080, 1, 1, 1, 0)
    run(p, "http://h:1/", get=lambda url, t: seen.append(url) or 200, sleep=no_sleep)
    assert seen == ["http://h:1/healthz/ready"]


@pytest.mark.parametrize("inflight,want", [(0, 2), (60, 2), (101, 3), (499, 10), (5000, 10)])
def test_http_scaler(inflight, want):
    s = summary(load("containerapp"))
    assert replicas_for(inflight, s["concurrent_requests_per_replica"], *s["replicas"]) == want
