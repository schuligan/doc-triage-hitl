"""Domain models for the triage pipeline.

All types are immutable-friendly Pydantic models. We never mutate a
classification or queue item in place; state transitions produce new objects
(see ``model_copy(update=...)`` usage in the store).
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


def utcnow_iso() -> str:
    """Return current UTC time as an ISO-8601 string (timezone-aware)."""
    return datetime.now(UTC).isoformat()


class Category(StrEnum):
    """Triage taxonomy.

    The ordering reflects increasing need for human attention:
    ``auto_approve`` is the only category eligible for fully automated handling.
    """

    AUTO_APPROVE = "auto_approve"
    NEEDS_MORE_INFO = "needs_more_info"
    MANUAL_REVIEW = "manual_review"
    REJECT = "reject"


class QueueStatus(StrEnum):
    """Lifecycle of an item inside the triage system."""

    AUTO_HANDLED = "auto_handled"  # routine, applied automatically, no human needed
    PENDING_REVIEW = "pending_review"  # waiting in the human queue
    APPROVED = "approved"  # human approved the model's call
    OVERRIDDEN = "overridden"  # human changed the category
    ESCALATED = "escalated"  # human kicked it up a level


class HumanDecision(StrEnum):
    """Actions a reviewer can take on a queued item."""

    APPROVE = "approve"
    OVERRIDE = "override"
    ESCALATE = "escalate"


class InboundItem(BaseModel):
    """A raw inbound document/message to be triaged."""

    item_id: str
    source_path: str
    title: str
    body: str


class Classification(BaseModel):
    """Structured output of the classifier for a single item."""

    category: Category
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str
    extracted_fields: dict[str, str] = Field(default_factory=dict)
    classifier: str = "mock"  # "mock" or the model id used


class TriageItem(BaseModel):
    """An inbound item plus its classification and routing state."""

    item: InboundItem
    classification: Classification
    status: QueueStatus
    auto_action: str | None = None  # routine action applied, if any
    human_decision: HumanDecision | None = None
    human_note: str | None = None
    final_category: Category | None = None  # set after a human acts
    created_at: str = Field(default_factory=utcnow_iso)
    updated_at: str = Field(default_factory=utcnow_iso)

    @property
    def effective_category(self) -> Category:
        """Category that currently governs the item (human call wins)."""
        return self.final_category or self.classification.category
