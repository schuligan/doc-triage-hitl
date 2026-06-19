"""``triage`` command-line entrypoint.

Subcommands:
    ingest <folder>   Load synthetic inbound items into state.
    run               Classify + route ingested items (auto-handle vs. queue).
    queue             List items awaiting human review.
    review <id>       Show an item + the model's reasoning; approve/override/escalate.
    audit             Print the audit log.

Mock mode is the default. When ANTHROPIC_API_KEY is absent (or the anthropic SDK
is not installed) the tool prints a clear MOCK banner and uses the deterministic
classifier so everything runs offline with no secrets.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .classifier import build_classifier
from .config import load_settings
from .models import Category, HumanDecision, QueueStatus, TriageItem
from .pipeline import run_triage, summarize
from .store import DEFAULT_STATE_DIR, TriageStore

console = Console()

_STATUS_STYLE = {
    QueueStatus.AUTO_HANDLED: "green",
    QueueStatus.PENDING_REVIEW: "yellow",
    QueueStatus.APPROVED: "green",
    QueueStatus.OVERRIDDEN: "magenta",
    QueueStatus.ESCALATED: "red",
}


def _banner_for_mode() -> None:
    settings = load_settings()
    if not settings.use_real_llm:
        console.print(
            "[bold yellow][MOCK MODE — set ANTHROPIC_API_KEY for real LLM][/bold yellow]"
        )
    else:
        console.print(f"[bold green][LLM MODE — model={settings.model_id}][/bold green]")


def _store(args: argparse.Namespace) -> TriageStore:
    return TriageStore(Path(args.state_dir))


# --- subcommands ----------------------------------------------------------------


def cmd_ingest(args: argparse.Namespace) -> int:
    from .ingest import ingest_folder

    store = _store(args)
    folder = Path(args.folder)
    try:
        items = ingest_folder(folder)
    except (NotADirectoryError, FileNotFoundError) as exc:
        console.print(f"[red]ingest failed:[/red] {exc}")
        return 1

    if not items:
        console.print(f"[yellow]No supported files found in {folder}.[/yellow]")
        return 1

    store.save_inbound(items)
    for item in items:
        store.audit.record("ingested", item.item_id, title=item.title, source=item.source_path)
    console.print(f"[green]Ingested {len(items)} item(s)[/green] from {folder}.")
    for item in items:
        console.print(f"  • [cyan]{item.item_id}[/cyan] — {item.title}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    _banner_for_mode()
    store = _store(args)
    inbound = store.load_inbound()
    if not inbound:
        console.print("[yellow]Nothing to run. Did you 'triage ingest <folder>' first?[/yellow]")
        return 1

    classifier = build_classifier(load_settings())
    results = run_triage(inbound, classifier, store)

    table = Table(title="Triage results", show_lines=False)
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Category")
    table.add_column("Conf.", justify="right")
    table.add_column("Status")
    table.add_column("Action / note")
    for triage_item in results:
        status = triage_item.status
        action = triage_item.auto_action or "→ human review queue"
        table.add_row(
            triage_item.item.item_id,
            triage_item.classification.category.value,
            f"{triage_item.classification.confidence:.2f}",
            f"[{_STATUS_STYLE.get(status, 'white')}]{status.value}[/]",
            action,
        )
    console.print(table)

    summary = summarize(results)
    parts = ", ".join(f"{k}={v}" for k, v in sorted(summary.items()))
    console.print(f"[bold]Summary:[/bold] {parts}")
    pending = summary.get(QueueStatus.PENDING_REVIEW.value, 0)
    if pending:
        console.print(f"[yellow]{pending} item(s) need a human. Run 'triage queue'.[/yellow]")
    return 0


def cmd_queue(args: argparse.Namespace) -> int:
    store = _store(args)
    pending = store.queue()
    if not pending:
        console.print("[green]Queue is empty — nothing awaiting review.[/green]")
        return 0

    table = Table(title=f"Human review queue ({len(pending)})")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Suggested", no_wrap=True)
    table.add_column("Conf.", justify="right")
    table.add_column("Title")
    for triage_item in pending:
        table.add_row(
            triage_item.item.item_id,
            triage_item.classification.category.value,
            f"{triage_item.classification.confidence:.2f}",
            triage_item.item.title,
        )
    console.print(table)
    console.print(
        "Review one with: [bold]triage review <id> "
        "--decision approve|override|escalate[/bold]"
    )
    return 0


def _render_item(triage_item: TriageItem) -> None:
    c = triage_item.classification
    fields = "\n".join(f"  {k}: {v}" for k, v in c.extracted_fields.items()) or "  (none)"
    body = triage_item.item.body
    if len(body) > 800:
        body = body[:800] + "…"
    console.print(
        Panel(
            f"[bold]{triage_item.item.title}[/bold]\n\n{body}",
            title=f"Item: {triage_item.item.item_id}",
            border_style="cyan",
        )
    )
    console.print(
        Panel(
            f"Category:   [bold]{c.category.value}[/bold]\n"
            f"Confidence: {c.confidence:.2f}\n"
            f"Classifier: {c.classifier}\n"
            f"Rationale:  {c.rationale}\n"
            f"Extracted fields:\n{fields}",
            title="Model reasoning",
            border_style="magenta",
        )
    )


def cmd_review(args: argparse.Namespace) -> int:
    store = _store(args)
    triage_item = store.get_item(args.item_id)
    if triage_item is None:
        console.print(f"[red]No such item: {args.item_id}[/red]")
        return 1

    _render_item(triage_item)

    if args.decision is None:
        # Inspect-only mode: show state and how to act.
        console.print(
            f"Current status: [bold]{triage_item.status.value}[/bold]. "
            "Add --decision approve|override|escalate to act."
        )
        return 0

    try:
        decision = HumanDecision(args.decision)
    except ValueError:
        console.print(f"[red]Invalid decision: {args.decision}[/red]")
        return 1

    override_category = None
    if decision is HumanDecision.OVERRIDE:
        if not args.category:
            console.print("[red]--category is required when --decision override[/red]")
            return 1
        try:
            override_category = Category(args.category)
        except ValueError:
            valid = ", ".join(c.value for c in Category)
            console.print(f"[red]Invalid category '{args.category}'. Valid: {valid}[/red]")
            return 1

    try:
        updated = store.apply_decision(
            args.item_id,
            decision,
            note=args.note,
            override_category=override_category,
        )
    except (KeyError, ValueError) as exc:
        console.print(f"[red]Cannot apply decision:[/red] {exc}")
        return 1

    console.print(
        f"[green]Recorded[/green] '{decision.value}' on [cyan]{args.item_id}[/cyan] → "
        f"status=[bold]{updated.status.value}[/bold], "
        f"final_category=[bold]{updated.effective_category.value}[/bold]."
    )
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    store = _store(args)
    entries = store.audit.entries()
    if not entries:
        console.print("[yellow]Audit log is empty.[/yellow]")
        return 0

    table = Table(title=f"Audit log ({len(entries)} entries)")
    table.add_column("Timestamp", style="dim", no_wrap=True)
    table.add_column("Event", no_wrap=True)
    table.add_column("Item", style="cyan", no_wrap=True)
    table.add_column("Details")
    for entry in entries:
        details = {k: v for k, v in entry.items() if k not in {"ts", "event", "item_id"}}
        detail_str = ", ".join(f"{k}={v}" for k, v in details.items())
        table.add_row(entry["ts"], entry["event"], entry["item_id"], detail_str)
    console.print(table)
    return 0


# --- arg parsing ----------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="triage",
        description="LLM-driven document triage with a human-in-the-loop queue.",
    )
    parser.add_argument(
        "--state-dir",
        default=str(DEFAULT_STATE_DIR),
        help="Where to persist queue/audit state (default: .triage_state).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="Load synthetic inbound items from a folder.")
    p_ingest.add_argument("folder", help="Folder of inbound documents (md/txt/json).")
    p_ingest.set_defaults(func=cmd_ingest)

    p_run = sub.add_parser("run", help="Classify + route ingested items.")
    p_run.set_defaults(func=cmd_run)

    p_queue = sub.add_parser("queue", help="List items awaiting human review.")
    p_queue.set_defaults(func=cmd_queue)

    p_review = sub.add_parser("review", help="Show an item and optionally act on it.")
    p_review.add_argument("item_id", help="Item id to review.")
    p_review.add_argument(
        "--decision",
        choices=[d.value for d in HumanDecision],
        help="Action to take. Omit to just inspect.",
    )
    p_review.add_argument(
        "--category",
        help="Target category when --decision override.",
    )
    p_review.add_argument("--note", help="Optional reviewer note.")
    p_review.set_defaults(func=cmd_review)

    p_audit = sub.add_parser("audit", help="Print the audit log.")
    p_audit.set_defaults(func=cmd_audit)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
