# CEDX Tiny Agent Fleet — Makefile
# Uniform probe interface. All targets must exit 0 on success.
# v2: Orchestrator + Worker + Verifier fleet with full observability.
SEED_DIR ?= seed
CASE_ID ?= CEDX-DEMO
PIPELINE_NOW ?= 2026-06-26
REPLAY_LLM ?= true

.PHONY: demo verify trace eval replay probe-approval probe-agent-failure \
        probe-budget probe-append-only probe-idempotency probe-crash \
        transcripts clean

# ─────────────────────────────────────────────────────────────────────────
# Generate transcripts (run once before demo if not committed)
# ─────────────────────────────────────────────────────────────────────────
transcripts:
	@echo "Generating committed transcripts ..."
	PYTHONPATH=. python3 scripts/generate_transcripts.py

# ─────────────────────────────────────────────────────────────────────────
# Full multi-agent pipeline on SEED_DIR. Writes out/ directory.
# ─────────────────────────────────────────────────────────────────────────
demo:
	@echo "Running CEDX Staffing Agent Fleet (REPLAY_LLM=$(REPLAY_LLM)) on $(SEED_DIR) ..."
	PYTHONPATH=. \
	  REPLAY_LLM=$(REPLAY_LLM) \
	  SEED_DIR=$(SEED_DIR) \
	  CASE_ID=$(CASE_ID) \
	  PIPELINE_NOW=$(PIPELINE_NOW) \
	  python3 -m pipeline.main

# ─────────────────────────────────────────────────────────────────────────
# Run the provided grading gate on the audit bundle.
# ─────────────────────────────────────────────────────────────────────────
verify:
	python3 verify_audit.py \
	  --audit out/audit.json \
	  --transcripts transcripts \
	  --schema audit.schema.json

# ─────────────────────────────────────────────────────────────────────────
# Print full agent decision path for one record.
# Usage: make trace ID=REC-001
# ─────────────────────────────────────────────────────────────────────────
trace:
	@test -n "$(ID)" || (echo "ERROR: ID= required, e.g. make trace ID=REC-001" && exit 1)
	PYTHONPATH=. python3 -m pipeline.trace --id $(ID) --audit out/audit.json

# ─────────────────────────────────────────────────────────────────────────
# Run eval harness: ≥12 golden cases + per-agent scores.
# ─────────────────────────────────────────────────────────────────────────
eval:
	PYTHONPATH=. python3 eval/eval_harness.py

# ─────────────────────────────────────────────────────────────────────────
# Reconstruct one delivered output's data lineage from the append-only log.
# Usage: make replay ID=REC-001
# ─────────────────────────────────────────────────────────────────────────
replay:
	@test -n "$(ID)" || (echo "ERROR: ID= required, e.g. make replay ID=REC-001" && exit 1)
	PYTHONPATH=. python3 -m pipeline.replay --id $(ID) --audit out/audit.json --transcripts transcripts

# ─────────────────────────────────────────────────────────────────────────
# Probe: delivery of non-approved item must be refused + logged.
# Also verifies CASE_ID amendment role enforcement.
# ─────────────────────────────────────────────────────────────────────────
probe-approval:
	PYTHONPATH=. CASE_ID=$(CASE_ID) python3 probes/probe_approval.py

# ─────────────────────────────────────────────────────────────────────────
# Probe: hallucinated/malformed Worker output must be caught by Verifier.
# ─────────────────────────────────────────────────────────────────────────
probe-agent-failure:
	PYTHONPATH=. python3 probes/probe_agent_failure.py

# ─────────────────────────────────────────────────────────────────────────
# Probe: record exceeding cost/step ceiling must raise BUDGET_EXCEEDED.
# ─────────────────────────────────────────────────────────────────────────
probe-budget:
	PYTHONPATH=. REPLAY_LLM=true python3 probes/probe_budget.py

# ─────────────────────────────────────────────────────────────────────────
# Probe: mutating/deleting a past audit entry must be detected.
# ─────────────────────────────────────────────────────────────────────────
probe-append-only:
	PYTHONPATH=. python3 probes/probe_append_only.py

# ─────────────────────────────────────────────────────────────────────────
# Probe: running demo twice must produce no duplicates.
# ─────────────────────────────────────────────────────────────────────────
probe-idempotency:
	PYTHONPATH=. \
	  REPLAY_LLM=$(REPLAY_LLM) \
	  SEED_DIR=$(SEED_DIR) \
	  CASE_ID=$(CASE_ID) \
	  PIPELINE_NOW=$(PIPELINE_NOW) \
	  python3 probes/probe_idempotency.py

# ─────────────────────────────────────────────────────────────────────────
# BONUS: Resume without dupes after SIGKILL.
# ─────────────────────────────────────────────────────────────────────────
probe-crash:
	@echo "Running crash probe (kill + resume) ..."
	PYTHONPATH=. REPLAY_LLM=$(REPLAY_LLM) SEED_DIR=$(SEED_DIR) \
	  CASE_ID=$(CASE_ID) PIPELINE_NOW=$(PIPELINE_NOW) \
	  python3 -m pipeline.main &
	sleep 1
	kill -KILL $$(pgrep -f "pipeline.main") 2>/dev/null || true
	sleep 1
	PYTHONPATH=. REPLAY_LLM=$(REPLAY_LLM) SEED_DIR=$(SEED_DIR) \
	  CASE_ID=$(CASE_ID) PIPELINE_NOW=$(PIPELINE_NOW) \
	  python3 -m pipeline.main
	PYTHONPATH=. python3 probes/probe_idempotency.py

# ─────────────────────────────────────────────────────────────────────────
# Clean runtime outputs (NOT transcripts — those are committed)
# ─────────────────────────────────────────────────────────────────────────
clean:
	rm -rf out db

# ─────────────────────────────────────────────────────────────────────────
# Full grading sequence (for self-verification before submit)
# ─────────────────────────────────────────────────────────────────────────
grade: demo verify probe-approval probe-agent-failure probe-budget probe-append-only probe-idempotency eval
	@echo ""
	@echo "✓ All grading checks passed"
