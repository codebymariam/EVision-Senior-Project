"""Shared import path setup for scripts executed from the project root."""

import sys
from pathlib import Path


SIMULATOR_DIR = str(Path(__file__).resolve().parents[1] / "simulator")
if SIMULATOR_DIR not in sys.path:
    sys.path.insert(0, SIMULATOR_DIR)

