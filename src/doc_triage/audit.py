"""Append-only JSONL audit log.

Every meaningful event -- a classification, an auto-action, or a human decision
-- is appended as one JSON line with a UTC timestamp. The log is append-only by
construction: we only ever open in ``"a"`` mode.
"""

from __future__ import annotations

import json
from pathlib import Path

from .models import utcnow_iso


class AuditLog:
    """Thin wrapper around an append-only JSONL file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, event: str, item_id: str, **details: object) -> dict:
        """Append one audit entry and return it."""
        entry = {
            "ts": utcnow_iso(),
            "event": event,
            "item_id": item_id,
            **details,
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def entries(self) -> list[dict]:
        """Read all audit entries (oldest first)."""
        if not self.path.exists():
            return []
        with self.path.open("r", encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]
