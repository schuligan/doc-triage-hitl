"""Runtime configuration and tunable policy constants.

Centralising thresholds here keeps routing logic free of magic numbers and makes
the confidence policy auditable in one place.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

# --- Routing / confidence policy ------------------------------------------------

# An item may only be auto-handled if the model is at least this confident AND
# the category is in AUTO_HANDLE_CATEGORIES. Everything else goes to the queue.
AUTO_HANDLE_CONFIDENCE = 0.85

# Categories the system is allowed to action without a human. We deliberately
# keep this to the single lowest-risk outcome: routine approvals.
AUTO_HANDLE_CATEGORIES = frozenset({"auto_approve"})

# Default model id used when the real (LLM) classifier is active.
DEFAULT_MODEL_ID = "claude-opus-4-8"


@dataclass(frozen=True)
class Settings:
    """Immutable view of environment-driven settings."""

    api_key: str | None
    model_id: str

    @property
    def use_real_llm(self) -> bool:
        """True when a key is present and the anthropic SDK is importable."""
        if not self.api_key:
            return False
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False
        return True


def load_settings() -> Settings:
    """Read settings from the environment.

    Absence of ``ANTHROPIC_API_KEY`` is the normal, supported path: the tool
    degrades to a deterministic mock classifier so it runs offline with no
    secrets (ideal for CI and demos).
    """
    return Settings(
        api_key=os.environ.get("ANTHROPIC_API_KEY") or None,
        model_id=os.environ.get("MODEL_ID") or DEFAULT_MODEL_ID,
    )
