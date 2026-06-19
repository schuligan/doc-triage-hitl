"""Orchestration: classify ingested items, route them, persist, and audit.

Kept free of CLI/printing concerns so it is straightforward to test.
"""

from __future__ import annotations

from .classifier import Classifier
from .models import InboundItem, QueueStatus, TriageItem
from .routing import route
from .store import TriageStore


def run_triage(
    inbound: list[InboundItem],
    classifier: Classifier,
    store: TriageStore,
) -> list[TriageItem]:
    """Classify and route each inbound item; persist and audit every step."""
    results: list[TriageItem] = []
    for item in inbound:
        classification = classifier.classify(item)
        store.audit.record(
            "classified",
            item.item_id,
            category=classification.category.value,
            confidence=classification.confidence,
            classifier=classification.classifier,
            rationale=classification.rationale,
        )

        triage_item = route(item, classification)
        store.upsert(triage_item)

        if triage_item.status is QueueStatus.AUTO_HANDLED:
            store.audit.record(
                "auto_handled",
                item.item_id,
                category=classification.category.value,
                action=triage_item.auto_action,
            )
        else:
            store.audit.record(
                "queued",
                item.item_id,
                category=classification.category.value,
                confidence=classification.confidence,
            )

        results.append(triage_item)
    return results


def summarize(results: list[TriageItem]) -> dict[str, int]:
    """Count results by terminal status for a quick run summary."""
    summary: dict[str, int] = {}
    for triage_item in results:
        key = triage_item.status.value
        summary[key] = summary.get(key, 0) + 1
    return summary
