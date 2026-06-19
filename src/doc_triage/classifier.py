"""Classifiers that turn an inbound item into a structured ``Classification``.

Two implementations share one ``Classifier`` protocol:

* ``MockClassifier`` -- deterministic, offline, keyword/heuristic based. This is
  the default and the only path exercised in CI. It is intentionally explainable
  so the demo's routing behaviour is reproducible without any network or secret.
* ``LLMClassifier`` -- calls the Anthropic Messages API and parses a strict JSON
  response into the same ``Classification`` shape. Activated only when an API
  key and the ``anthropic`` SDK are both present.
"""

from __future__ import annotations

import json
import re
from typing import Protocol

from .config import Settings
from .models import Category, Classification, InboundItem

# Keyword heuristics for the deterministic mock. Order matters: the first
# category whose signals dominate wins. These are intentionally simple and
# transparent -- the mock is a stand-in, not a real model.
_REJECT_SIGNALS = ("fraudulent", "do not onboard", "sanctioned", "blocklist", "fake")
_INCOMPLETE_SIGNALS = ("missing", "incomplete", "not provided", "tbd", "left blank", "n/a")
_AMBIGUOUS_SIGNALS = ("unclear", "unsure", "conflicting", "mismatch", "cannot tell", "ambiguous")
_APPROVE_SIGNALS = ("verified", "matches", "confirmed", "valid", "all checks passed", "complete")

_FIELD_PATTERNS: dict[str, re.Pattern[str]] = {
    "applicant_name": re.compile(r"(?:applicant|name)\s*[:=]\s*(.+)", re.IGNORECASE),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "company": re.compile(r"(?:company|entity|business)\s*[:=]\s*(.+)", re.IGNORECASE),
    "country": re.compile(r"country\s*[:=]\s*(.+)", re.IGNORECASE),
}


class Classifier(Protocol):
    """Anything that maps an inbound item to a Classification."""

    name: str

    def classify(self, item: InboundItem) -> Classification: ...


def _extract_fields(text: str) -> dict[str, str]:
    """Pull a few obvious structured fields out of free text."""
    fields: dict[str, str] = {}
    for key, pattern in _FIELD_PATTERNS.items():
        match = pattern.search(text)
        if not match:
            continue
        # email pattern has no capture group; use the whole match
        value = match.group(1) if match.groups() else match.group(0)
        fields[key] = value.strip()
    return fields


def _count(text: str, signals: tuple[str, ...]) -> int:
    return sum(text.count(s) for s in signals)


class MockClassifier:
    """Deterministic, offline classifier driven by keyword heuristics."""

    name = "mock"

    def classify(self, item: InboundItem) -> Classification:
        text = f"{item.title}\n{item.body}".lower()
        fields = _extract_fields(f"{item.title}\n{item.body}")

        scores = {
            Category.REJECT: _count(text, _REJECT_SIGNALS),
            Category.NEEDS_MORE_INFO: _count(text, _INCOMPLETE_SIGNALS),
            Category.MANUAL_REVIEW: _count(text, _AMBIGUOUS_SIGNALS),
            Category.AUTO_APPROVE: _count(text, _APPROVE_SIGNALS),
        }

        top_category = max(scores, key=lambda c: scores[c])
        top_score = scores[top_category]

        # No signal at all -> uncertain, send to a human.
        if top_score == 0:
            return Classification(
                category=Category.MANUAL_REVIEW,
                confidence=0.40,
                rationale="No decisive signals found; routing to a human for review.",
                extracted_fields=fields,
                classifier=self.name,
            )

        # Confidence scales with how dominant the winning category is.
        total = sum(scores.values()) or 1
        dominance = top_score / total
        confidence = round(min(0.55 + 0.45 * dominance, 0.99), 2)

        # Anything flagged as rejectable stays low-confidence on purpose: we
        # want a human to confirm negative outcomes, not auto-reject people.
        if top_category is Category.REJECT:
            confidence = min(confidence, 0.6)

        rationale = (
            f"Matched {top_score} '{top_category.value}' signal(s) "
            f"({dominance:.0%} of all signals); extracted {len(fields)} field(s)."
        )
        return Classification(
            category=top_category,
            confidence=confidence,
            rationale=rationale,
            extracted_fields=fields,
            classifier=self.name,
        )


_SYSTEM_PROMPT = """You triage inbound onboarding documents for a fictional \
"Acme Onboarding" demo. Classify each document into exactly one category and \
return ONLY a JSON object (no prose, no markdown fence) with this schema:

{
  "category": one of ["auto_approve","needs_more_info","manual_review","reject"],
  "confidence": float between 0 and 1,
  "rationale": short string explaining the decision,
  "extracted_fields": object of string->string with any structured fields you find
}

Guidance:
- auto_approve: complete, internally consistent, all checks clearly pass.
- needs_more_info: a required detail is missing or left blank.
- manual_review: ambiguous, conflicting, or you are genuinely unsure.
- reject: clear red flags (fraud indicators, blocklist, sanctioned).
Be conservative: prefer manual_review over a confident wrong answer."""


class LLMClassifier:
    """Anthropic-backed classifier. Only constructed when a key is present."""

    def __init__(self, settings: Settings) -> None:
        import anthropic  # imported lazily so the SDK stays optional

        self._client = anthropic.Anthropic(api_key=settings.api_key)
        self._model = settings.model_id
        self.name = settings.model_id

    def classify(self, item: InboundItem) -> Classification:
        user_content = f"TITLE: {item.title}\n\nBODY:\n{item.body}"
        message = self._client.messages.create(
            model=self._model,
            max_tokens=512,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_content}],
        )
        raw = "".join(block.text for block in message.content if block.type == "text")
        return self._parse(raw)

    def _parse(self, raw: str) -> Classification:
        """Parse the model's JSON, failing safe to manual_review."""
        try:
            payload = json.loads(_strip_fence(raw))
            return Classification(
                category=Category(payload["category"]),
                confidence=float(payload["confidence"]),
                rationale=str(payload.get("rationale", "")),
                extracted_fields={
                    str(k): str(v) for k, v in payload.get("extracted_fields", {}).items()
                },
                classifier=self.name,
            )
        except (json.JSONDecodeError, KeyError, ValueError) as exc:
            return Classification(
                category=Category.MANUAL_REVIEW,
                confidence=0.0,
                rationale=f"Could not parse model output ({exc}); routing to a human.",
                extracted_fields={},
                classifier=self.name,
            )


def _strip_fence(text: str) -> str:
    """Remove a ```json ... ``` fence if the model added one."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    return text.strip()


def build_classifier(settings: Settings) -> Classifier:
    """Return the real classifier if possible, else the deterministic mock."""
    if settings.use_real_llm:
        return LLMClassifier(settings)
    return MockClassifier()
