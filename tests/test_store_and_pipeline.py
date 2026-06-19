"""Human overrides update state correctly and the audit log appends every event."""

from __future__ import annotations

import pytest

from doc_triage.classifier import MockClassifier
from doc_triage.models import Category, HumanDecision, QueueStatus
from doc_triage.pipeline import run_triage, summarize
from doc_triage.store import TriageStore

from .conftest import make_item


def _run_samples(store: TriageStore) -> dict:
    inbound = [
        make_item("clean", "Clean", "All checks passed and verified, documents valid."),
        make_item("amb", "Ambiguous", "Name is unclear, mismatch, conflicting, unsure."),
        make_item("flag", "Flagged", "Fraudulent fake document on the blocklist."),
    ]
    results = run_triage(inbound, MockClassifier(), store)
    return summarize(results)


def test_run_auto_handles_clean_and_queues_others(store: TriageStore):
    summary = _run_samples(store)
    assert summary.get(QueueStatus.AUTO_HANDLED.value) == 1
    assert summary.get(QueueStatus.PENDING_REVIEW.value) == 2
    assert len(store.queue()) == 2


def test_human_approve_updates_status(store: TriageStore):
    _run_samples(store)
    updated = store.apply_decision("amb", HumanDecision.APPROVE)
    assert updated.status is QueueStatus.APPROVED
    assert updated.effective_category is Category.MANUAL_REVIEW
    # No longer in the pending queue.
    assert all(t.item.item_id != "amb" for t in store.queue())


def test_human_override_changes_final_category(store: TriageStore):
    _run_samples(store)
    updated = store.apply_decision(
        "flag",
        HumanDecision.OVERRIDE,
        override_category=Category.MANUAL_REVIEW,
        note="needs deeper investigation, not an outright reject",
    )
    assert updated.status is QueueStatus.OVERRIDDEN
    assert updated.final_category is Category.MANUAL_REVIEW
    assert updated.effective_category is Category.MANUAL_REVIEW
    assert updated.human_note is not None


def test_override_without_category_raises(store: TriageStore):
    _run_samples(store)
    with pytest.raises(ValueError):
        store.apply_decision("flag", HumanDecision.OVERRIDE)


def test_cannot_decide_on_auto_handled_item(store: TriageStore):
    _run_samples(store)
    with pytest.raises(ValueError):
        store.apply_decision("clean", HumanDecision.APPROVE)


def test_decision_on_unknown_item_raises(store: TriageStore):
    _run_samples(store)
    with pytest.raises(KeyError):
        store.apply_decision("does-not-exist", HumanDecision.APPROVE)


def test_escalate_sets_status(store: TriageStore):
    _run_samples(store)
    updated = store.apply_decision("amb", HumanDecision.ESCALATE, note="kick up to senior reviewer")
    assert updated.status is QueueStatus.ESCALATED


def test_audit_log_appends_every_event(store: TriageStore):
    _run_samples(store)
    store.apply_decision("amb", HumanDecision.APPROVE)

    events = [e["event"] for e in store.audit.entries()]
    # classified+queued/auto per item, plus the human decision.
    assert events.count("classified") == 3
    assert "auto_handled" in events
    assert "queued" in events
    assert "human_decision" in events


def test_audit_is_append_only_across_runs(store: TriageStore):
    _run_samples(store)
    count_after_run = len(store.audit.entries())
    store.apply_decision("amb", HumanDecision.APPROVE)
    assert len(store.audit.entries()) == count_after_run + 1


def test_state_persists_to_disk(tmp_path):
    store = TriageStore(state_dir=tmp_path / "s")
    _run_samples(store)
    # New store instance reading the same dir sees the persisted items.
    reopened = TriageStore(state_dir=tmp_path / "s")
    assert len(reopened.load_items()) == 3
    assert len(reopened.queue()) == 2
