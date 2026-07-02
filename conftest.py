"""Ensure the repo root is importable so `pytest` works without PYTHONPATH."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
