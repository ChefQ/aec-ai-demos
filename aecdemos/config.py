"""Central configuration: LLM instances, model choices, and runtime flags.

Design goals for the demo:
  * The rule-based guardrail and the graph loader must run with NO API key.
  * Only LLM *generation* / *synthesis* needs ANTHROPIC_API_KEY.
  * Everything is switchable via a .env file (see .env.example).
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# Load .env from the repo root (parent of this package) if present.
REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
DATA_DIR = Path(os.getenv("AEC_DATA_DIR", REPO_ROOT / "data"))
LADYBUG_DB_PATH = str(DATA_DIR / "ladybug_db")
CHROMA_DIR = str(DATA_DIR / "chroma")
DOCS_DIR = DATA_DIR / "docs"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# LLM provider selection.
#   AEC_LLM_PROVIDER = "anthropic" (default) | "openai"
#   * Synthesis / final answers: high-capability model.
#   * Fast path (cypher gen, verification): fast model.
# Defaults to the latest, most capable Claude models; can be pointed at OpenAI.
# ---------------------------------------------------------------------------
PROVIDER = os.getenv("AEC_LLM_PROVIDER", "anthropic").lower()

_DEFAULT_MODELS = {
    "anthropic": ("claude-opus-4-8", "claude-haiku-4-5-20251001"),
    "openai": ("gpt-4o", "gpt-4o-mini"),
    "gemini": ("gemini-2.5-flash", "gemini-2.5-flash"),
}
_def_synth, _def_fast = _DEFAULT_MODELS.get(PROVIDER, _DEFAULT_MODELS["anthropic"])
SYNTH_MODEL = os.getenv("AEC_SYNTH_MODEL", _def_synth)
FAST_MODEL = os.getenv("AEC_FAST_MODEL", _def_fast)

DEBUG_MODE = os.getenv("AEC_DEBUG", "1") == "1"

_KEY_ENV = {
    "openai": "OPENAI_API_KEY",
    "gemini": "GOOGLE_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
}


def _provider_key() -> str:
    return os.getenv(_KEY_ENV.get(PROVIDER, "ANTHROPIC_API_KEY"), "")


def have_llm() -> bool:
    """True when the selected provider's API key is available."""
    return bool(_provider_key())


@lru_cache(maxsize=None)
def get_llm(fast: bool = False, temperature: float = 0.0):
    """Return a cached chat model for the configured provider.

    Raises a clear error if no key is configured, so offline components
    (guardrail rule checks, graph loading, retrieval eval) still work without one.
    """
    if not have_llm():
        key_name = _KEY_ENV.get(PROVIDER, "ANTHROPIC_API_KEY")
        raise RuntimeError(
            f"{key_name} is not set. Copy .env.example to .env and add your key. "
            "Note: the rule-based guardrail, graph loader, and retrieval eval run WITHOUT a key."
        )
    model = FAST_MODEL if fast else SYNTH_MODEL
    if PROVIDER == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=model, temperature=temperature)
    if PROVIDER == "gemini":
        # Free API keys: https://aistudio.google.com  (pip install langchain-google-genai)
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(model=model, temperature=temperature)
    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(model=model, temperature=temperature, max_tokens=2048)
