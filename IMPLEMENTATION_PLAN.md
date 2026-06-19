# Implementation Plan — doc-triage-hitl

## Goals

1. Demonstrate a realistic **LLM-in-the-loop triage pipeline**: ingest →
   classify (structured output) → route → human review → audit.
2. Make the **human-in-the-loop** boundary explicit and defensible: the system
   automates only the lowest-risk outcome and routes everything else to a person.
3. Run **fully offline with zero secrets** (deterministic mock classifier) so
   tests and the demo work in CI, while a real Anthropic-backed path activates
   when a key is present.
4. Keep the code **modular, typed, and auditable** — small files, no magic
   numbers, immutable state transitions, comprehensive tests.

## Non-goals

- A production queue/store (no DB, no auth, no concurrency control).
- A "real" classifier in the mock path — the mock is an explainable stand-in.
- Any real compliance/KYC content; this is a generic synthetic demo.

---

## Taxonomy design

Four categories ordered by increasing need for human attention:

| Category | Intent | Why it routes the way it does |
|---|---|---|
| `auto_approve` | Routine, complete, consistent | Cheap to get slightly wrong, easy to reverse → eligible for automation |
| `needs_more_info` | A required field is missing | Needs a person to chase the applicant |
| `manual_review` | Ambiguous / conflicting / unsure | Judgement call — exactly what humans are for |
| `reject` | Clear red flags | High-impact, hard to reverse → human must confirm |

Modelled as a `StrEnum` in `models.py` so it serialises cleanly to JSON and is
the single source of truth shared by the classifier, router, store, and CLI.

---

## Routing / confidence policy

One rule, centralised in `config.py` + `routing.py` for auditability:

```
auto-handle  ⇔  category ∈ AUTO_HANDLE_CATEGORIES ({auto_approve})
                AND confidence ≥ AUTO_HANDLE_CONFIDENCE (0.85)
```

Everything else → `pending_review` in the human queue.

Design decisions:

- **Allow-list, not deny-list.** Only categories explicitly in
  `AUTO_HANDLE_CATEGORIES` can be automated. Adding a risky category to
  automation is a deliberate, visible config change.
- **Rejections are never auto-applied** — even at confidence 1.0 they queue. The
  mock additionally caps `reject` confidence at 0.6 to reflect "flag, don't
  decide".
- **No-signal → `manual_review` at low confidence**, never a confident guess.
- `is_auto_handleable()` is a pure predicate so the policy is unit-testable in
  isolation from I/O.

---

## HITL design

- `run` classifies + routes; auto-handled items get a routine action applied and
  logged, queued items wait.
- The **reviewer CLI** (`queue`, `review`) lets a person see the item, the
  model's category/confidence/rationale, and the extracted fields, then:
  - **approve** — accept the model's call (`status=approved`),
  - **override** — set a different `final_category` (`status=overridden`),
  - **escalate** — bump to a senior reviewer (`status=escalated`).
- `effective_category` always reflects the human's decision when present, so a
  human override authoritatively wins over the model.
- **Immutable transitions**: `apply_decision` builds a *new* `TriageItem` via
  `model_copy(update=...)` and rewrites the snapshot — the stored object is never
  mutated in place. Guard rails reject decisions on non-pending items and
  overrides without a target category.

---

## Audit design

- Append-only **JSONL** (`audit.jsonl`), opened only in `"a"` mode.
- One line per event with a timezone-aware UTC timestamp:
  `ingested`, `classified`, `auto_handled`, `queued`, `human_decision`.
- `human_decision` entries capture `from_category`, `final_category`, the
  decision, and the reviewer note — enough to reconstruct *who decided what and
  why* (the reviewer identity field is a natural extension).
- Append-only-ness is verified by a test (`test_audit_is_append_only_across_runs`).

---

## Architecture / module boundaries

```
ingest.py    folder → InboundItem            (no policy, just parsing)
classifier.py InboundItem → Classification   (Mock | LLM behind one Protocol)
routing.py   Classification → routed TriageItem (pure policy)
store.py     persistence + immutable decisions + audit wiring
pipeline.py  orchestration (classify→route→persist→audit), print-free
cli.py       argparse + rich presentation only
config.py    settings + policy constants (the only place thresholds live)
```

Separation of concerns keeps `pipeline.py` trivially testable and keeps all
presentation in `cli.py`.

---

## Mock vs. real LLM

- `Settings.use_real_llm` is true only when `ANTHROPIC_API_KEY` is set **and**
  the `anthropic` SDK imports. Otherwise `build_classifier` returns the mock.
- The CLI prints an explicit mode banner on `run`.
- The LLM path uses a strict system prompt requesting JSON-only output and
  **fails safe to `manual_review`** if parsing fails — a malformed model
  response can never silently auto-approve.

---

## Trade-offs

| Decision | Pro | Con / accepted limitation |
|---|---|---|
| JSON/JSONL files, no DB | Inspectable, zero infra, easy to demo | Not concurrent-safe; rewrites whole snapshot |
| Keyword mock classifier | Deterministic, offline, explainable | Not representative of real LLM nuance |
| Single auto-handle category | Conservative, safe default | Lower automation rate than a tuned system |
| Whole-snapshot rewrite on update | Simple, immutable semantics | O(n) writes; fine at demo scale |
| argparse over a CLI framework | No extra deps | Less ergonomic than Typer/Click |

---

## Phased plan (as built)

1. **Domain + policy** — `models.py`, `config.py` (taxonomy, settings, thresholds).
2. **Classification** — `classifier.py` (mock + LLM behind one protocol).
3. **Routing + audit + persistence** — `routing.py`, `audit.py`, `store.py`.
4. **Orchestration + CLI** — `pipeline.py`, `cli.py`, `triage` entrypoint.
5. **Synthetic data** — 6 sample items covering every outcome + edge cases.
6. **Tests** — routing, classifier determinism, store/override/audit,
   ingest/CLI happy path (all offline, mock mode).
7. **Docs** — README (hook, Mermaid flow, quickstart, examples) + this plan.

## Testing strategy

- All tests force mock mode (`conftest` deletes any env key) → no network.
- Coverage spans: high-conf auto vs low-conf queue, reject-never-auto, human
  approve/override/escalate state transitions, override-needs-category guard,
  audit append behaviour, persistence across store instances, and a full CLI
  ingest→run→queue→review→audit walk.
