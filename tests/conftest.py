"""Shared fixtures. All tests run in MOCK mode with no network access."""

from __future__ import annotations

import pytest

from doc_triage.classifier import MockClassifier
from doc_triage.models import Category, Classification, InboundItem
from doc_triage.store import TriageStore


@pytest.fixture(autouse=True)
def _no_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guarantee mock mode regardless of the developer's environment."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture
def store(tmp_path) -> TriageStore:
    return TriageStore(state_dir=tmp_path / "state")


@pytest.fixture
def mock_classifier() -> MockClassifier:
    return MockClassifier()


def make_item(item_id: str, title: str, body: str) -> InboundItem:
    return InboundItem(item_id=item_id, source_path=f"mem://{item_id}", title=title, body=body)


def make_classification(category: Category, confidence: float) -> Classification:
    return Classification(
        category=category,
        confidence=confidence,
        rationale="test",
        extracted_fields={},
        classifier="mock",
    )
