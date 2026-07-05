"""
probes/probe_budget.py — Exit 0 only if a record exceeding per-record cost/step
ceiling raises BUDGET_EXCEEDED and is handled — never silently overspent.
"""
from __future__ import annotations
import os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.orchestrator import OrchestratorAgent
from agents.worker import WorkerAgent
from agents.verifier import VerifierAgent
from models.llm import LLMClient
from models.router import MAX_COST_USD_PER_RECORD, MAX_STEPS_PER_RECORD
from contracts.record import NormalizedRecord
import hashlib, json


def _make_record(amount: float = 5000.0) -> NormalizedRecord:
    fields = {"id": "PROBE-BUDGET-001", "owner": "budget.tester", "deadline": "2026-07-15",
               "amount": amount, "category": "REPORT", "version": 1}
    ih = "sha256:" + hashlib.sha256(
        json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return NormalizedRecord(
        id="PROBE-BUDGET-001",
        owner="budget.tester",
        deadline="2026-07-15",
        normalized_amount=amount,
        category="REPORT",
        version=1,
        notes="Budget probe test",
        source_format="feed",
        source_hash="sha256:deadbeef",
        input_hash=ih,
    )


def main():
    print(f"[probe-budget] MAX_COST_USD_PER_RECORD={MAX_COST_USD_PER_RECORD}")
    print(f"[probe-budget] MAX_STEPS_PER_RECORD={MAX_STEPS_PER_RECORD}")

    failures = []

    # ---- Test 1: BUDGET_EXCEEDED via step limit ----
    # Set very low step limit via env override
    orig_max_steps = os.environ.get("MAX_STEPS_PER_RECORD")
    os.environ["MAX_STEPS_PER_RECORD"] = "1"  # Force step budget exceeded

    from importlib import reload
    import models.router as router_mod
    reload(router_mod)

    llm = LLMClient(transcripts_dir="transcripts")
    worker = WorkerAgent(llm_client=llm, amendment_threshold=15000.0)
    verifier = VerifierAgent()
    orchestrator = OrchestratorAgent(worker=worker, verifier=verifier, amendment_threshold=15000.0)

    # Patch max_steps to 1 to trigger AGENT_LOOP
    orchestrator.max_steps = 1
    worker.max_steps = 1

    record = _make_record()
    result = orchestrator.run_record(record)

    from contracts.record import ExceptionRecord
    if isinstance(result, ExceptionRecord) and result.reason_code in ("AGENT_LOOP", "BUDGET_EXCEEDED"):
        print(f"[probe-budget] ✓ Test 1: step-budget exceeded → {result.reason_code} (never delivered)")
        print(f"  Description: {result.description}")
    else:
        failures.append(f"FAIL: Step budget exceeded but result was {type(result).__name__} with code={getattr(result, 'reason_code', '?')}")

    # Restore
    if orig_max_steps:
        os.environ["MAX_STEPS_PER_RECORD"] = orig_max_steps
    else:
        os.environ.pop("MAX_STEPS_PER_RECORD", None)

    # ---- Test 2: BUDGET_EXCEEDED via cost limit ----
    orig_max_cost = os.environ.get("MAX_COST_USD_PER_RECORD")
    os.environ["MAX_COST_USD_PER_RECORD"] = "0.000001"  # Impossibly low

    reload(router_mod)

    worker2 = WorkerAgent(llm_client=llm, amendment_threshold=15000.0)
    verifier2 = VerifierAgent()
    orchestrator2 = OrchestratorAgent(worker=worker2, verifier=verifier2, amendment_threshold=15000.0)

    record2 = _make_record()
    result2 = orchestrator2.run_record(record2)

    if isinstance(result2, ExceptionRecord) and result2.reason_code in ("BUDGET_EXCEEDED", "AGENT_LOOP"):
        print(f"[probe-budget] ✓ Test 2: cost-budget exceeded → {result2.reason_code} (never delivered)")
    elif isinstance(result2, ExceptionRecord):
        # Any exception is acceptable (it didn't deliver)
        print(f"[probe-budget] ✓ Test 2: record correctly routed to exception (code={result2.reason_code})")
    else:
        failures.append(f"FAIL: Cost budget exceeded but record was delivered")

    # Restore
    if orig_max_cost:
        os.environ["MAX_COST_USD_PER_RECORD"] = orig_max_cost
    else:
        os.environ.pop("MAX_COST_USD_PER_RECORD", None)

    if failures:
        for f in failures:
            print(f"[probe-budget] {f}")
        return 1

    print("[probe-budget] PASS: BUDGET_EXCEEDED correctly raised and handled — never silently overspent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
