"""Persistent state for triage items and the human review queue.

State lives under a working directory (``.triage_state/`` by default):

* ``items.json``   -- the full set of ``TriageItem`` records (keyed by id).
* ``inbound.json`` -- the ingested inbound items awaiting a ``run``.
* ``audit.jsonl``  -- the append-only audit log (managed by ``AuditLog``).

All updates are immutable: applying a human decision produces a *new*
``TriageItem`` via ``model_copy`` and rewrites the snapshot; we never mutate the
stored object in place.
"""

from __future__ import annotations

import json
from pathlib import Path

from .audit import AuditLog
from .models import (
    Category,
    HumanDecision,
    InboundItem,
    QueueStatus,
    TriageItem,
    utcnow_iso,
)

DEFAULT_STATE_DIR = Path(".triage_state")


class TriageStore:
    """File-backed store for inbound items, triage items, and the audit log."""

    def __init__(self, state_dir: Path = DEFAULT_STATE_DIR) -> None:
        self.state_dir = state_dir
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.items_path = state_dir / "items.json"
        self.inbound_path = state_dir / "inbound.json"
        self.audit = AuditLog(state_dir / "audit.jsonl")

    # --- inbound ---------------------------------------------------------------

    def save_inbound(self, items: list[InboundItem]) -> None:
        payload = [i.model_dump() for i in items]
        self.inbound_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def load_inbound(self) -> list[InboundItem]:
        if not self.inbound_path.exists():
            return []
        data = json.loads(self.inbound_path.read_text(encoding="utf-8"))
        return [InboundItem(**d) for d in data]

    # --- triage items ----------------------------------------------------------

    def load_items(self) -> dict[str, TriageItem]:
        if not self.items_path.exists():
            return {}
        data = json.loads(self.items_path.read_text(encoding="utf-8"))
        return {k: TriageItem(**v) for k, v in data.items()}

    def save_items(self, items: dict[str, TriageItem]) -> None:
        payload = {k: v.model_dump() for k, v in items.items()}
        self.items_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def get_item(self, item_id: str) -> TriageItem | None:
        return self.load_items().get(item_id)

    def queue(self) -> list[TriageItem]:
        """Items currently awaiting a human (pending review), oldest first."""
        items = self.load_items().values()
        pending = [t for t in items if t.status is QueueStatus.PENDING_REVIEW]
        return sorted(pending, key=lambda t: t.created_at)

    # --- mutations (always produce new objects) --------------------------------

    def upsert(self, triage_item: TriageItem) -> None:
        items = self.load_items()
        items[triage_item.item.item_id] = triage_item
        self.save_items(items)

    def apply_decision(
        self,
        item_id: str,
        decision: HumanDecision,
        *,
        note: str | None = None,
        override_category: Category | None = None,
    ) -> TriageItem:
        """Apply a reviewer's decision, returning the updated item.

        Raises ``KeyError`` if the item does not exist and ``ValueError`` if the
        item is not pending review or an override lacks a target category.
        """
        items = self.load_items()
        current = items.get(item_id)
        if current is None:
            raise KeyError(f"Unknown item: {item_id}")
        if current.status is not QueueStatus.PENDING_REVIEW:
            raise ValueError(
                f"Item '{item_id}' is not pending review (status={current.status.value})."
            )

        new_status, final_category = _resolve_decision(current, decision, override_category)

        updated = current.model_copy(
            update={
                "status": new_status,
                "human_decision": decision,
                "human_note": note,
                "final_category": final_category,
                "updated_at": utcnow_iso(),
            }
        )
        items[item_id] = updated
        self.save_items(items)

        self.audit.record(
            "human_decision",
            item_id,
            decision=decision.value,
            from_category=current.classification.category.value,
            final_category=final_category.value,
            note=note,
        )
        return updated


def _resolve_decision(
    current: TriageItem,
    decision: HumanDecision,
    override_category: Category | None,
) -> tuple[QueueStatus, Category]:
    """Map a decision to a (status, final_category) pair."""
    if decision is HumanDecision.APPROVE:
        return QueueStatus.APPROVED, current.classification.category
    if decision is HumanDecision.ESCALATE:
        return QueueStatus.ESCALATED, current.classification.category
    if decision is HumanDecision.OVERRIDE:
        if override_category is None:
            raise ValueError("Override requires a target category.")
        return QueueStatus.OVERRIDDEN, override_category
    raise ValueError(f"Unhandled decision: {decision}")  # pragma: no cover
