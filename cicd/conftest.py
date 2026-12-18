"""pytest setup for the CI/CD section: puts cicd/_lib on sys.path so tests can import cicdkit.

Author: Animesh Kumar Dubey
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "_lib"))
