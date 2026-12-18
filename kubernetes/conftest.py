"""pytest configuration for the kubernetes/ section: puts kubernetes/_lib on sys.path.

Author: Animesh Kumar Dubey

The lessons share a few helpers on top of tools/testkit.py (kustomize, kubeconform,
a namespace that dumps its state when a test fails, in-cluster load generators).
They live in kubernetes/_lib/k8slesson.py so no shared file has to change.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "_lib"))
