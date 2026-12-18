"""The HEALTHCHECK as Docker stores it in the image config (nanoseconds), computed from the Dockerfile.

Author: Animesh Kumar Dubey

The integration test compares the built image's Config.Healthcheck with this file.
"""

import json
import re
from pathlib import Path

from dockerlib import stages
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
NS = {"ms": 10**6, "s": 10**9, "m": 60 * 10**9}


def expected_config() -> dict:
    hc = [a for k, a in stages(LESSON / "Dockerfile")[-1]["instructions"] if k == "HEALTHCHECK"][0]
    opts = dict(re.findall(r"--([\w-]+)=(\S+)", hc))

    def ns(v: str) -> int:
        m = re.fullmatch(r"(\d+)(ms|s|m)", v)
        return int(m[1]) * NS[m[2]]

    return {"Test": ["CMD", *json.loads(hc.split(" CMD ", 1)[1])], "Interval": ns(opts["interval"]),
            "Timeout": ns(opts["timeout"]), "StartPeriod": ns(opts["start-period"]),
            "StartInterval": ns(opts["start-interval"]), "Retries": int(opts["retries"])}


def test_healthcheck_config():
    golden(__file__, "healthcheck_config.json", expected_config())
