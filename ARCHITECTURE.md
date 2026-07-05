# ARCHITECTURE.md — CEDX Staffing Agent Fleet

## Agent Topology

```
┌──────────────────────────────────────────────────────────────┐
│                      ORCHESTRATOR                            │
│  role: orchestrator  |  can_call: [Worker, Verifier]         │
│  - Owns the run; no business logic                           │
│  - Decides which Worker handles each record                  │
│  - Enforces step + cost budgets (AGENT_LOOP, BUDGET_EXCEEDED)│
│  - Routes exceptions to exception queue                      │
│  - Drives approval state machine                             │
└──────────┬────────────────────────┬─────────────────────────┘
           │ OrchestratorToWorker   │ OrchestratorToVerifier
           ▼                        ▼
┌──────────────────┐    ┌──────────────────────────────────────┐
│     WORKER       │    │           VERIFIER                   │
│  role: worker    │    │  role: verifier  |  can_call: []     │
│  can_call: []    │    │  - INDEPENDENT check of Worker output│
│                  │    │  - Deterministic rules (no LLM)      │
│  - Calls LLM     │    │  - Catches AGENT_HALLUCINATION,      │
│  - Model Router: │    │    AGENT_MALFORMED                   │
│    cheap → strong│    │  - CAN OVERRULE Worker               │
│  - Retries/repair│    │  - Logs both sides on disagreement   │
│  - Abstains on   │    │  - verdict: pass|fail|needs_human    │
│    LOW_CONFIDENCE│    └──────────────────────────────────────┘
└──────────────────┘
```

## Typed Contracts

Every inter-agent handoff uses Pydantic models (typed contracts), not free-form strings:

| From | To | Contract Type |
|------|----|---------------|
| Orchestrator → Worker | Worker | `OrchestratorToWorker` |
| Worker → Orchestrator | Orchestrator | `WorkerToOrchestrator` |
| Orchestrator → Verifier | Verifier | `OrchestratorToVerifier` |
| Verifier → Orchestrator | Orchestrator | `VerifierToOrchestrator` |

## Model Router

```python
def pick_model(record, attempt, amendment_threshold):
    if attempt > 0:          → STRONG_MODEL  # retry → escalate
    if amount >= threshold:  → STRONG_MODEL  # high-value → escalate
    return CHEAP_MODEL                        # default: cheap
```

- **Cheap model:** `gpt-4o-mini` (default) — $0.15/$0.60 per M tokens
- **Strong model:** `gpt-4o` (escalation) — $2.50/$10.00 per M tokens
- Budget ceiling: `MAX_COST_USD_PER_RECORD=0.05` (env-overridable)
- Step ceiling: `MAX_STEPS_PER_RECORD=10` (env-overridable)

## 5-Stage Pipeline (underneath the fleet)

```
SEED_DIR/
├── feed.json   ─────┐
├── inbox/*.eml ─────┤──► [Stage 1: Intake] ──► SQLite db/pipeline.db
└── inbox/*.pdf ─────┘
                              │
                              ▼
                     [Stage 2: Normalize]
                     - Field rename map (SCHEMA_DRIFT)
                     - SUPERSEDED_VERSION dedup
                     - Exception detectors (IQR, regex, rules)
                     - Exception queue: STALE/MISSING/OUTLIER/INJECTION/LOW_CONF
                              │
                     clean records only
                              ▼
                     [Stage 3: Assembly — WORKER agent]
                     - Model router selects cheap/strong
                     - LLM produces WorkerDraft
                     - Retry/repair; abstain on low confidence
                              │
                              ▼
                     [Stage 4: Review — VERIFIER agent]
                     - Deterministic rule checks
                     - OVERRULE on HALLUCINATION/MALFORMED
                     - Approval state machine:
                       draft→in_review→approved→delivered
                     - Server-side gate refuses non-approved
                     - CASE_ID amendment: second approver if amount≥T
                              │
                     approved records only
                              ▼
                     [Stage 5: Delivery]
                     - Branded package (out/package/<id>.txt)
                     - Append-only out/audit.json
                     - out/exception_queue.json
```

## Verifier Overrules Worker

When the Verifier returns `verdict=fail`:
1. Orchestrator logs both Worker draft and Verifier issues
2. Orchestrator retries Worker with strong model (attempt=1)
3. Verifier re-checks the retry output
4. If still failing → `AGENT_HALLUCINATION` or `AGENT_MALFORMED` exception
5. Record routed to human review; never delivered without Verifier `pass`

## Budget/Router Decision Point

Located in: `agents/orchestrator.py` → `run_record()` and `models/router.py` → `pick_model()`

```
pre-flight check (models/router.py):
  if projected_cost > MAX_COST_USD_PER_RECORD → BUDGET_EXCEEDED (before LLM call)

post-call check (agents/orchestrator.py):
  cumulative_cost tracked across all spans
```

## Append-Only Audit

```python
# pipeline/delivery.py → AuditWriter
# Events have strict seq 0..n-1
# verify_append_only() checks seq continuity
# probe-append-only tests deletion detection
```

## Amendment Computation

```python
H = sha256(CASE_ID).hexdigest()
R = ["risk_officer","legal_counsel","compliance","finance_controller"][int(H[0],16) % 4]
T = 10000 + (int(H[1:3], 16) % 50) * 1000
# Records with normalized_amount >= T need 2nd approval by role R
```

## File Pointers

| Component | File(s) |
|-----------|---------|
| Agent contracts | `contracts/record.py` |
| Orchestrator | `agents/orchestrator.py` |
| Worker | `agents/worker.py` |
| Verifier | `agents/verifier.py` |
| Model router | `models/router.py` |
| LLM client (replay/real) | `models/llm.py` |
| Stage 1: Intake | `pipeline/intake.py` |
| Stage 2: Normalize | `pipeline/normalize.py` |
| Stage 3-4: Assembly+Review | `pipeline/main.py` → agents |
| Stage 5: Delivery + Audit | `pipeline/delivery.py` |
| Approval state machine | `pipeline/review.py` |
| All probes | `probes/probe_*.py` |
| Eval harness | `eval/eval_harness.py` |
| Transcript generation | `scripts/generate_transcripts.py` |
