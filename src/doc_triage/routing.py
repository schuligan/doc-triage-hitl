"""Routing policy: decide whether a classified item is auto-handled or queued.

The single rule, expressed in one place for auditability:

    auto-handle  <=>  category is in AUTO_HANDLE_CATEGORIES
                      AND confidence >= AUTO_HANDLE_CONFIDENCE

Everything else lands in the human review queue. Negative outcomes (reject) are
*never* auto-applied -- a human always confirms a rejection.
"""

from __future__ import annotations

from .config import AUTO_HANDLE_CATEGORIES, AUTO_HANDLE_CONFIDENCE
from .models import Category, Classification, InboundItem, QueueStatus, TriageItem

# Human-readable routine action applied to an auto-handled item.
_AUTO_ACTIONS: dict[Category, str] = {
    Category.AUTO_APPROVE: "marked application approved; onboarding unblocked",
}


def is_auto_handleable(classification: Classification) -> bool:
    """Pure predicate for the auto-handle rule (easy to unit-test)."""
    return (
        classification.category.value in AUTO_HANDLE_CATEGORIES
        and classification.confidence >= AUTO_HANDLE_CONFIDENCE
    )


def route(item: InboundItem, classification: Classification) -> TriageItem:
    """Build a routed ``TriageItem`` from an item and its classification."""
    if is_auto_handleable(classification):
        action = _AUTO_ACTIONS.get(classification.category, "auto-handled")
        return TriageItem(
            item=item,
            classification=classification,
            status=QueueStatus.AUTO_HANDLED,
            auto_action=action,
            final_category=classification.category,
        )

    return TriageItem(
        item=item,
        classification=classification,
        status=QueueStatus.PENDING_REVIEW,
    )
