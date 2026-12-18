"""pytest setup for the Helm section: puts helm/_lib on sys.path so tests can import helmkit.

Author: Animesh Kumar Dubey
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "_lib"))
