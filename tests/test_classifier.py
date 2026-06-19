"""The deterministic mock classifier produces stable, explainable output."""

from __future__ import annotations

from doc_triage.classifier import MockClassifier
from doc_triage.config import Settings
from doc_triage.models import Category

from .conftest import make_item


def test_clean_item_classified_as_auto_approve(mock_classifier: MockClassifier):
    item = make_item("clean", "Clean app", "All checks passed and verified, documents valid.")
    result = mock_classifier.classify(item)
    assert result.category is Category.AUTO_APPROVE
    assert result.confidence > 0.5


def test_incomplete_item_classified_as_needs_more_info(mock_classifier: MockClassifier):
    item = make_item("inc", "App", "Proof of address is missing and DOB left blank, incomplete.")
    result = mock_classifier.classify(item)
    assert result.category is Category.NEEDS_MORE_INFO


def test_ambiguous_item_classified_as_manual_review(mock_classifier: MockClassifier):
    item = make_item("amb", "ID", "The name is unclear, there is a mismatch and it is conflicting.")
    result = mock_classifier.classify(item)
    assert result.category is Category.MANUAL_REVIEW


def test_flagged_item_classified_as_reject_with_capped_confidence(mock_classifier: MockClassifier):
    item = make_item("flag", "Flagged", "This is a fraudulent fake document on the blocklist.")
    result = mock_classifier.classify(item)
    assert result.category is Category.REJECT
    # Rejections stay low-confidence on purpose so a human confirms them.
    assert result.confidence <= 0.6


def test_no_signal_defaults_to_manual_review(mock_classifier: MockClassifier):
    item = make_item("vague", "Hi", "Following up on the thing, can someone look?")
    result = mock_classifier.classify(item)
    assert result.category is Category.MANUAL_REVIEW
    assert result.confidence < 0.85  # never auto-handleable


def test_classification_is_deterministic(mock_classifier: MockClassifier):
    item = make_item("x", "App", "All checks passed and verified.")
    first = mock_classifier.classify(item)
    second = mock_classifier.classify(item)
    assert first.model_dump() == second.model_dump()


def test_fields_are_extracted(mock_classifier: MockClassifier):
    item = make_item(
        "fields",
        "Application",
        "Applicant: Alex Rivera\nCompany: Globex Ltd\nEmail: alex@example.com\nall checks passed",
    )
    result = mock_classifier.classify(item)
    assert result.extracted_fields.get("email") == "alex@example.com"
    assert "company" in result.extracted_fields


def test_settings_without_key_do_not_use_real_llm():
    settings = Settings(api_key=None, model_id="claude-opus-4-8")
    assert settings.use_real_llm is False
