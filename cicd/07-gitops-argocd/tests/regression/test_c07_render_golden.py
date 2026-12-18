"""Regression test for the GitOps lesson: what Argo CD renders from the repository, as a golden file.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import cicdkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


def test_rendered_orders():
    golden(__file__, "orders.yaml", cicdkit.kustomize_build(LESSON / "gitops-repo" / "apps" / "orders"))
