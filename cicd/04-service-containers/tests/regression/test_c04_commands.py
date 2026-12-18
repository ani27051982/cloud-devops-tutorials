"""Regression test for the service-containers lesson: the docker commands each job's services turn into.

Author: Animesh Kumar Dubey
"""

import shlex
from pathlib import Path

import cicdkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
WF = cicdkit.load_workflow(LESSON / "workflows" / "integration-db.yml")
s2d = cicdkit.load_module(LESSON / "scripts" / "services_to_docker.py")


def test_docker_commands():
    out = {}
    for job_id, job in WF["jobs"].items():
        p = s2d.plan(job, prefix=job_id)
        out[job_id] = {"commands": [shlex.join(p["network"])] + [shlex.join(s["argv"]) for s in p["services"]],
                       "steps_run": p["steps_run"], "steps_reach": p["steps_reach"]}
    golden(__file__, "docker-commands.json", out)
