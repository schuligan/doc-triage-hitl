"""Routing policy: high-confidence approvals auto-handle; everything else queues."""

from __future__ import annotations

import pytest

from doc_triage.models import Category, QueueStatus
from doc_triage.routing import is_auto_handleable, route

from .conftest import make_classification, make_item


def test_high_confidence_approve_is_auto_handled():
    item = make_item("a", "Clean", "all checks passed")
    classification = make_classification(Category.AUTO_APPROVE, 0.95)

    triage_item = route(item, classification)

    assert triage_item.status is QueueStatus.AUTO_HANDLED
    assert triage_item.auto_action is not None
    assert triage_item.final_category is Category.AUTO_APPROVE


def test_low_confidence_approve_goes_to_queue():
    item = make_item("b", "Maybe clean", "looks ok")
    classification = make_classification(Category.AUTO_APPROVE, 0.70)

    triage_item = route(item, classification)

    assert triage_item.status is QueueStatus.PENDING_REVIEW
    assert triage_item.auto_action is None


@pytest.mark.parametrize(
    "category",
    [Category.NEEDS_MORE_INFO, Category.MANUAL_REVIEW, Category.REJECT],
)
def test_non_approve_categories_never_auto_handle_even_at_high_confidence(category):
    classification = make_classification(category, 0.99)
    assert is_auto_handleable(classification) is False

    item = make_item("c", "t", "b")
    assert route(item, classification).status is QueueStatus.PENDING_REVIEW


def test_reject_is_never_auto_applied():
    """A rejection must always be confirmed by a human."""
    item = make_item("d", "Flagged", "fraudulent blocklist")
    classification = make_classification(Category.REJECT, 1.0)

    assert route(item, classification).status is QueueStatus.PENDING_REVIEW
