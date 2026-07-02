"""LangSmith tracing setup.

Call `enable_tracing()` once at CLI startup. If LANGSMITH_API_KEY is present,
every LangGraph / LangChain run is sent to LangSmith so you can walk the trace
tree live during the interview. If absent, everything still runs — just untraced.
"""
from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT", "aec-ai-demos")


def enable_tracing() -> bool:
    """Turn on LangSmith tracing if a key is configured. Returns True if enabled."""
    key = os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY")
    if not key:
        return False
    # LangChain reads these env vars at runtime.
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    os.environ["LANGCHAIN_API_KEY"] = key
    os.environ["LANGCHAIN_PROJECT"] = LANGSMITH_PROJECT
    os.environ.setdefault(
        "LANGCHAIN_ENDPOINT", "https://api.smith.langchain.com"
    )
    return True
