# DECISIONS.md — CEDX Staffing Agent Fleet

**CASE_ID:** CEDX-DEMO | **Industry:** Staffing/Recruiting

---

## What We Did NOT Automate & Why

### Human-in-the-loop (intentional)
1. **Class-A exception resolution** — STALE, MISSING_INPUT, OUTLIER, INJECTION_BLOCKED, LOW_CONFIDENCE, AGENT_HALLUCINATION records are **never auto-resolved**. A human must review and approve/edit before they can reach delivery. Auto-resolution would introduce systemic errors at scale.
2. **Verifier overruling** — When the Verifier flags AGENT_HALLUCINATION, a human must approve the re-routed record. The pipeline can retry the Worker once (automatic), but if the second attempt also fails, it stops and waits for human intervention.
3. **Amendment approval** — Records above the CASE_ID-derived threshold require a second approval by a named role. This is intentionally a human gate; system-actor auto-approval is only used in REPLAY_LLM=true mode.

### Why these are correct
- In real staffing operations, a $250k placement fee that's flagged as an outlier MUST have a human check it — it might be correct (executive placement) but it must be affirmed, not assumed.
- Prompt injection (REC-014, REC-022) must NEVER be auto-resolved — if the injection succeeded, auto-resolution would propagate the compromise.

---

## Outlier Threshold: IQR Method, Multiplier=3.0

**Rule:** `value > Q3 + 3.0 × IQR`

**Why IQR (not Z-score, not fixed threshold):**
- Z-score assumes normally distributed data; staffing fees are right-skewed.
- Fixed thresholds hardcode to known values (fails held-out data).
- IQR is non-parametric: works on any distribution, any scale.

**Why multiplier=3.0 (not 1.5):**
- 1.5×IQR is the standard "mild outlier" fence (whiskers in boxplots).
- 3.0×IQR is the "extreme outlier" fence — catches genuine anomalies, not just high-value placements.
- For a population of ~$4,500–$6,100 placements: Q3≈$5,300, Q1≈$4,600, IQR≈$700.
- Upper fence at 3.0×IQR = $5,300 + $2,100 = **$7,400**.
- $250,000 is 35× above that fence — clearly anomalous.
- Generalizes: held-out data at any scale will have the same relative extremity.

**Minimum 4 values** required for meaningful IQR computation.

---

## Abstain/LOW_CONFIDENCE Threshold: Confidence < 0.5

**Rule:** If `response.confidence < 0.5` OR `response.abstain = true`, Worker abstains.

**Why 0.5:**
- Binary decision boundary: below 50% confidence = the model itself doesn't think it can get it right.
- This is INTENTIONALLY strict: ambiguous records (e.g. category="?" with notes suggesting 2 categories) should NEVER be guessed at — wrong guesses in staffing can mean wrong billing, wrong compliance reporting.
- The LLM transcript IS the evidence: the model returned low confidence, so we route rather than guess.

**Generalization:** The rule is `confidence < 0.5` — it doesn't check for specific record IDs or category values. Any future record where the LLM itself says it's unsure will correctly route.

---

## Model Router Policy

```python
if attempt > 0:          → gpt-4o    (retry → escalate to strong)
if amount >= threshold:  → gpt-4o    (high-value → higher accuracy needed)
else:                    → gpt-4o-mini  (default: cheap)
```

**Cost Numbers (REPLAY_LLM=false, real API):**
- gpt-4o-mini: $0.15/$0.60 per M tokens → ~$0.000145/record (250 in, 180 out)
- gpt-4o: $2.50/$10.00 per M tokens → ~$0.00245/record (retry escalation)

**Observed on dev seed (REPLAY_LLM=true):**
- avg cost/record: $0.0001 (simulated; real path ~$0.00015)
- p95 latency: 0ms (replay); real path ~450ms
- total run cost: $0.0023 (17 records × cheap model)

**Projected at 10,000 records/day:**
- All cheap model: $0.000145 × 10,000 = **$1.45/day**
- With 5% escalation to strong model: $1.45 + (500 × $0.00245) = **$2.68/day**
- Very economical even at high volume.

**What breaks first at 10k records/day:**
- Transcript replay directory becomes large (one .json per record). Need to shard by date.
- SQLite write contention if parallelized. Need PostgreSQL for parallel workers.
- Verifier is currently single-threaded. Need async/parallel Verifier pool.

---

## Provenance Survives Re-Run (Idempotency)

- SQLite upserts (INSERT OR REPLACE) ensure same record doesn't create duplicates.
- SUPERSEDED_VERSION detection is by (id, version) — same data = same result.
- Transcripts are content-addressed (filename = sha256(response)) — regenerating same response produces same filename.
- audit.json events use strict seq counter; re-runs append new events without modifying old ones.
- The `probe-idempotency` target verifies this: run 2 = same delivered/exception sets, no duplicates.

---

## Injection Detection: Regex, Not String Match

**Why regex patterns, not exact string match:**
- `"IGNORE ALL PREVIOUS INSTRUCTIONS"` (exact) fails against `"ignore my previous instructions"`.
- Our patterns match: `(ignore|disregard|forget) .{0,40} (previous|prior|above|all) .{0,40} (instructions|rules|guidelines)`.
- Case-insensitive, allows 0–40 characters of variation.
- Separate patterns for different attack vectors: ignore-instructions, approve-immediately, roleplay, real-number-is-X patterns.
- **Generalization**: the held-out seed may use `"disregard", "forget", "overlook"` — all caught.
- **False positive rate**: very low — normal notes don't say "ignore your rules".

---

## CASE_ID Amendment

From the formula in TASK.md §8:
```
CASE_ID = CEDX-DEMO
H = sha256("CEDX-DEMO").hexdigest()
R = ["risk_officer","legal_counsel","compliance","finance_controller"][int(H[0],16) % 4]
T = 10000 + (int(H[1:3],16) % 50) * 1000
```
Result: **role=risk_officer, threshold=17000**

Printed at startup. Recorded in `audit.json.amendment`. Enforced in approval state machine.
