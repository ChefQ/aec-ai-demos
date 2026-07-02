"""Lightweight feedback loop — append user ratings to a JSONL log.

Mirrors the Sidian feedback mechanism (there it was pushed to a GitHub repo to
improve answers over time). Here we keep it local and simple.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from ..config import DATA_DIR

FEEDBACK_LOG = Path(DATA_DIR) / "feedback.jsonl"


def record_feedback(question: str, answer: str, rating: str, note: str = "") -> None:
    FEEDBACK_LOG.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": time.time(),
        "question": question,
        "answer": answer,
        "rating": rating,  # "up" | "down"
        "note": note,
    }
    with FEEDBACK_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def feedback_summary() -> dict:
    if not FEEDBACK_LOG.exists():
        return {"total": 0, "up": 0, "down": 0}
    up = down = 0
    for line in FEEDBACK_LOG.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line).get("rating")
            up += r == "up"
            down += r == "down"
        except Exception:
            continue
    return {"total": up + down, "up": up, "down": down}
