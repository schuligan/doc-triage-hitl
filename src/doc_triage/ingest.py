"""Ingest a folder of synthetic inbound items into ``InboundItem`` objects.

Supported formats:

* ``.md`` / ``.txt`` -- first non-empty line (or leading ``# heading``) becomes
  the title; the rest is the body.
* ``.json`` -- an object with optional ``title`` and a ``body``/``content``
  field (falls back to the pretty-printed JSON if neither is present).

The ``item_id`` is the file stem, which keeps ids stable and human-readable.
"""

from __future__ import annotations

import json
from pathlib import Path

from .models import InboundItem

_TEXT_SUFFIXES = {".md", ".txt"}
_SUPPORTED = _TEXT_SUFFIXES | {".json"}


def _parse_text(path: Path) -> InboundItem:
    raw = path.read_text(encoding="utf-8").strip()
    lines = raw.splitlines()
    title = ""
    body = raw
    if lines:
        first = lines[0].strip()
        title = first.lstrip("#").strip() if first else path.stem
        body = "\n".join(lines[1:]).strip() or raw
    return InboundItem(
        item_id=path.stem,
        source_path=str(path),
        title=title or path.stem,
        body=body,
    )


def _parse_json(path: Path) -> InboundItem:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        title = str(data.get("title") or path.stem)
        body = data.get("body") or data.get("content")
        body_str = str(body) if body is not None else json.dumps(data, indent=2)
    else:
        title = path.stem
        body_str = json.dumps(data, indent=2)
    return InboundItem(item_id=path.stem, source_path=str(path), title=title, body=body_str)


def parse_file(path: Path) -> InboundItem:
    """Parse a single supported file into an InboundItem."""
    if path.suffix == ".json":
        return _parse_json(path)
    return _parse_text(path)


def ingest_folder(folder: Path) -> list[InboundItem]:
    """Load every supported file in ``folder`` (sorted by name)."""
    if not folder.is_dir():
        raise NotADirectoryError(f"Not a directory: {folder}")
    items = [
        parse_file(p)
        for p in sorted(folder.iterdir())
        if p.is_file() and p.suffix in _SUPPORTED
    ]
    return items
