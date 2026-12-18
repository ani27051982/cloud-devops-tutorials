"""Regression: the deploy commands and the first draft's findings.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from gcf_lesson import deploy_config
from gcf_lesson.checks import check_function, gcloud_command


def test_deploy_commands():
    golden(__file__, "deploy-commands.json",
           {n: gcloud_command(deploy_config(n)) for n in ("create-order", "on-order-created")})


def test_first_draft_report():
    golden(__file__, "first-draft-report.json", check_function(deploy_config("first-draft")))
