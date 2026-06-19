"""Ingestion parses sample formats; the CLI happy path runs end to end in mock mode."""

from __future__ import annotations

from pathlib import Path

from doc_triage.cli import main
from doc_triage.ingest import ingest_folder

SAMPLE_DIR = Path(__file__).resolve().parents[1] / "sample_data"


def test_ingest_reads_all_sample_formats():
    items = ingest_folder(SAMPLE_DIR)
    ids = {i.item_id for i in items}
    assert "01_clean_application" in ids
    assert "03_incomplete_application" in ids  # json
    assert all(i.title and i.body for i in items)


def test_json_ingest_uses_title_and_body(tmp_path):
    path = tmp_path / "case.json"
    path.write_text('{"title": "Hello", "body": "world"}', encoding="utf-8")
    items = ingest_folder(tmp_path)
    assert items[0].title == "Hello"
    assert items[0].body == "world"


def test_cli_full_happy_path(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    state = str(tmp_path / "state")

    assert main(["--state-dir", state, "ingest", str(SAMPLE_DIR)]) == 0
    assert main(["--state-dir", state, "run"]) == 0
    out = capsys.readouterr().out
    assert "MOCK MODE" in out

    assert main(["--state-dir", state, "queue"]) == 0

    # Review + approve the ambiguous sample item.
    rc = main(
        ["--state-dir", state, "review", "04_ambiguous_case", "--decision", "approve"]
    )
    assert rc == 0
    assert "Recorded" in capsys.readouterr().out

    assert main(["--state-dir", state, "audit"]) == 0
    assert "Audit log" in capsys.readouterr().out


def test_cli_run_without_ingest_fails_cleanly(tmp_path, capsys):
    rc = main(["--state-dir", str(tmp_path / "empty"), "run"])
    assert rc == 1
    assert "ingest" in capsys.readouterr().out.lower()


def test_cli_review_override_requires_category(tmp_path, capsys):
    state = str(tmp_path / "state")
    main(["--state-dir", state, "ingest", str(SAMPLE_DIR)])
    main(["--state-dir", state, "run"])
    capsys.readouterr()
    rc = main(["--state-dir", state, "review", "04_ambiguous_case", "--decision", "override"])
    assert rc == 1
    assert "category" in capsys.readouterr().out.lower()
