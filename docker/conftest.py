"""pytest configuration for the docker/ section: puts docker/_lib on sys.path.

Author: Animesh Kumar Dubey
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "_lib"))
