# doc-triage-hitl

**LLM-driven document & inbox triage with a human-in-the-loop review queue.**

High-volume inbound queues — onboarding applications, document checks, support
mail — force an uncomfortable trade-off: process fast enough to keep up, stay
accurate enough to avoid costly mistakes, and stay accountable enough to satisfy
an auditor. Pure automation is fast but brittle on the long tail; pure manual
review is accurate but does not scale.

`doc-triage-hitl` splits the difference the way real operations teams do:

- **Automate the routine.** Clearly-good, high-confidence items are actioned
  automatically and logged.
- **Route the exceptions.** Anything ambiguous, low-confidence, or negative goes
  to a **human review queue** — a person stays in the loop where judgement
  matters.
- **Record everything.** Every classification, auto-action, and human decision
  is appended to a tamper-evident audit log.

> **Note:** This is a **generic, fully synthetic demo** (fictional "Acme
> Onboarding" scenario with made-up people and companies). It is not tied to any
> employer, customer, or real compliance program. See [About](#about).

---

## Why humans stay in the loop

An LLM classifier is a probabilistic component. It is excellent at sorting the
bulk of a queue and terrible to trust blindly on the cases that matter most —
the ambiguous ones and the rejections. The policy here encodes that reality:

- **Only one outcome is ever auto-applied: a routine approval, and only above a
  confidence floor.** Approving a clean application is cheap to get slightly
  wrong and easy to reverse.
- **Rejections are never automated.** A negative outcome (declining someone) is
  high-impact and hard to reverse, so a human always confirms it — the
  classifier's job there is to *flag*, not to *decide*.
- **Uncertainty routes to a person, not to a guess.** When the model has no
  decisive signal, the item is queued rather than force-fit into a category.

---

## Triage + HITL flow

```mermaid
flowchart TD
    A[Inbound folder<br/>md / txt / json] -->|ingest| B[InboundItem records]
    B -->|run| C{Classify<br/>LLM or deterministic mock}
    C --> D[Classification<br/>category · confidence · rationale · fields]
    D --> E{Routing policy}

    E -->|category = auto_approve<br/>AND confidence ≥ 0.85| F[Auto-handle<br/>apply routine action]
    E -->|everything else<br/>low-conf · ambiguous · reject| G[Human review queue]

    F --> H[(Audit log<br/>JSONL, append-only)]

    G --> R{Reviewer CLI}
    R -->|approve| I[Approved]
    R -->|override → new category| J[Overridden]
    R -->|escalate| K[Escalated]

    I --> H
    J --> H
    K --> H

    style F fill:#1f7a3d,color:#fff
    style G fill:#a06a00,color:#fff
    style H fill:#333,color:#fff
    style R fill:#1f4f7a,color:#fff
```

---

## Taxonomy

| Category | Meaning | Auto-handled? |
|---|---|---|
| `auto_approve` | Complete, consistent, all checks pass | ✅ only if confidence ≥ 0.85 |
| `needs_more_info` | A required detail is missing / blank | ❌ → queue |
| `manual_review` | Ambiguous, conflicting, or model unsure | ❌ → queue |
| `reject` | Clear red flags (fraud, blocklist) | ❌ → queue (human confirms) |

---

## Quickstart

Runs **fully offline with no API key** in deterministic mock mode.

```bash
# 1. Setup
python3 -m venv .venv && source .venv/bin/activate
pip install -e .            # installs the `triage` command + deps

# 2. Ingest the synthetic sample documents
triage ingest sample_data

# 3. Classify + route (auto-handle the easy ones, queue the rest)
triage run

# 4. See what needs a human
triage queue

# 5. Inspect one item and the model's reasoning, then act on it
triage review 04_ambiguous_case
triage review 04_ambiguous_case --decision approve
triage review 05_flagged_case  --decision override --category manual_review \
    --note "investigate; do not auto-reject"

# 6. Read the full audit trail
triage audit
```

State (queue + audit log) is written under `.triage_state/` by default; pass
`--state-dir <path>` to change it.

### Enabling the real LLM

```bash
cp .env.example .env          # then set ANTHROPIC_API_KEY
pip install -e ".[llm]"       # installs the anthropic SDK
export ANTHROPIC_API_KEY=sk-... MODEL_ID=claude-opus-4-8
triage run                    # banner switches from MOCK MODE to LLM MODE
```

Without a key, `triage run` prints
`[MOCK MODE — set ANTHROPIC_API_KEY for real LLM]` and uses the deterministic
classifier — so CI and demos need zero secrets.

---

## Example runs (expected shape)

**`triage run`** — routing across the 6 sample items:

```
[MOCK MODE — set ANTHROPIC_API_KEY for real LLM]
ID                         Category          Conf.  Status          Action / note
01_clean_application       auto_approve      0.99   auto_handled    marked application approved...
02_address_proof_note      auto_approve      0.99   auto_handled    marked application approved...
03_incomplete_application  needs_more_info   0.93   pending_review  → human review queue
04_ambiguous_case          manual_review     0.99   pending_review  → human review queue
05_flagged_case            reject            0.60   pending_review  → human review queue
06_unclear_note            manual_review     0.40   pending_review  → human review queue
Summary: auto_handled=2, pending_review=4
```

**`triage queue`** — the four items awaiting a person:

```
Human review queue (4)
ID                         Suggested        Conf.  Title
03_incomplete_application  needs_more_info  0.93   Onboarding application — Initech
04_ambiguous_case          manual_review    0.99   ID summary — conflicting details
05_flagged_case            reject           0.60   Flagged onboarding — review required
06_unclear_note            manual_review    0.40   Inbound note — no clear context
```

**`triage review 05_flagged_case --decision override --category manual_review`**:

```
Recorded 'override' on 05_flagged_case → status=overridden, final_category=manual_review.
```

**`triage audit`** — append-only JSONL, one line per event
(`ingested`, `classified`, `auto_handled`, `queued`, `human_decision`):

```
Audit log (19 entries)
2026-...  ingested        01_clean_application   title=..., source=...
2026-...  classified      01_clean_application   category=auto_approve, confidence=0.99, ...
2026-...  auto_handled    01_clean_application   category=auto_approve, action=marked application...
2026-...  queued          05_flagged_case        category=reject, confidence=0.6
2026-...  human_decision  05_flagged_case        decision=override, from_category=reject, final_category=manual_review, ...
```

---

## Stack

- **Python 3.11+**
- **pydantic v2** — typed, validated domain models and structured classifier output
- **rich** — readable CLI tables/panels
- **anthropic** *(optional)* — real LLM classifier; the tool degrades to a
  deterministic mock when absent
- **pytest** — offline, no-network test suite (mock mode)
- **ruff** — linting

No database: state is plain JSON + append-only JSONL on disk, which keeps the
demo inspectable and dependency-light.

---

## Project layout

```
src/doc_triage/
  models.py      # typed domain models + taxonomy (StrEnum) — single source of truth
  config.py      # settings + routing/confidence policy constants (no magic numbers)
  classifier.py  # MockClassifier (default) + LLMClassifier (Anthropic), one protocol
  routing.py     # the auto-handle-vs-queue policy as pure, testable functions
  audit.py       # append-only JSONL audit log
  ingest.py      # folder → InboundItem (md/txt/json)
  store.py       # file-backed state; immutable decision application
  pipeline.py    # orchestration: classify → route → persist → audit
  cli.py         # `triage` entrypoint (ingest/run/queue/review/audit)
sample_data/     # 6 synthetic inbound items (one per outcome + edge cases)
tests/           # routing, classifier, store/pipeline, ingest/CLI (all offline)
```

---

## Roadmap

- Pluggable taxonomies / policies via config file (per-tenant routing rules)
- Confidence calibration + a "second opinion" pass for borderline items
- Reviewer assignment, SLAs, and queue prioritisation
- Web UI for the review queue on top of the same store
- Batch metrics: auto-handle rate, override rate, time-in-queue
- Structured-output via tool/JSON-schema enforcement on the LLM path

---

## About

A personal portfolio project, built with AI assistance (Claude Code). It uses
**entirely synthetic, fictional data** — names like Alex/Jordan/Sam and
companies like Globex Ltd and Initech are placeholders, and every document is
made up for this demo. It is a **generic regulated-document-triage example** and
is **not** derived from, nor tied to, any employer, customer, or real
compliance process. No real keys or secrets are included; the real LLM path
reads `ANTHROPIC_API_KEY` from the environment only.

## License

[MIT](LICENSE) © 2026 schuligan

## Origin

This is a **clean-room, generic version** of tooling I build and use locally for real operational and process work. The internal originals stay private; this public version is sanitized — synthetic data only, no proprietary logic — and generalized so anyone (including me) can reuse it via [Claude Code](https://claude.com/claude-code). Built and maintained AI-assisted.
