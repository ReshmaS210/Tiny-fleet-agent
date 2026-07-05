"""
pipeline/main.py — Entry point: orchestrates all 5 stages.

Usage:
    python -m pipeline.main
    make demo
    docker compose up

Environment variables:
    REPLAY_LLM     true (default) | false
    SEED_DIR       seed (default)
    CASE_ID        CEDX-DEMO (default)
    PIPELINE_NOW   2026-06-26 (default — used for STALE detection)
"""
from __future__ import annotations
import os, sys, time
from pathlib import Path

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.orchestrator import OrchestratorAgent
from agents.worker import WorkerAgent
from agents.verifier import VerifierAgent
from models.llm import LLMClient
from pipeline.intake import run_intake
from pipeline.normalize import run_normalize
from pipeline.review import run_review, compute_amendment
from pipeline.delivery import run_delivery
from contracts.record import DeliveredRecord, ExceptionRecord


def main():
    t_start = time.monotonic()

    seed_dir = os.environ.get("SEED_DIR", "seed")
    case_id = os.environ.get("CASE_ID", "CEDX-DEMO")
    pipeline_now = os.environ.get("PIPELINE_NOW", "2026-06-26")
    replay = os.environ.get("REPLAY_LLM", "true").lower() != "false"

    amend_role, amend_threshold = compute_amendment(case_id)

    print("=" * 65)
    print("  CEDX STAFFING INTELLIGENCE PLATFORM — Multi-Agent Fleet")
    print("=" * 65)
    print(f"  CASE_ID      : {case_id}")
    print(f"  SEED_DIR     : {seed_dir}")
    print(f"  PIPELINE_NOW : {pipeline_now}")
    print(f"  REPLAY_LLM   : {replay}")
    print(f"  AMENDMENT    : role={amend_role} threshold={amend_threshold}")
    print("=" * 65)

    # ---- STAGE 1: INTAKE ----
    print("\n[Stage 1/5] Intake ...")
    raw_records = run_intake(seed_dir)

    # ---- STAGE 2: NORMALIZE + EXCEPTION QUEUE ----
    print("\n[Stage 2/5] Normalize + Exception Detection ...")
    clean_records, data_exceptions = run_normalize(raw_records, pipeline_now=pipeline_now)

    # ---- STAGE 3+4 SETUP: Initialize Agents ----
    print("\n[Stage 3/5] Assembly (Worker Agent) ...")
    llm = LLMClient(transcripts_dir="transcripts")
    worker = WorkerAgent(llm_client=llm, amendment_threshold=amend_threshold)
    verifier = VerifierAgent()
    orchestrator = OrchestratorAgent(
        worker=worker,
        verifier=verifier,
        amendment_threshold=amend_threshold,
    )

    pre_delivery: list[DeliveredRecord] = []
    agent_exceptions: list[ExceptionRecord] = []

    for norm_record in clean_records:
        print(f"  → Processing {norm_record.id} ({norm_record.category}, ${norm_record.normalized_amount:,.0f})", end="")
        result = orchestrator.run_record(norm_record)
        if isinstance(result, DeliveredRecord):
            pre_delivery.append(result)
            print(f" ✓ ready for review")
        else:
            agent_exceptions.append(result)
            print(f" ✗ exception: {result.reason_code}")

    # ---- STAGE 4: REVIEW + APPROVAL ----
    print("\n[Stage 4/5] Review + Approval State Machine ...")
    approved_records, review_blocked = run_review(
        pre_delivery, case_id=case_id, auto_approve=True
    )

    # Combine all exceptions
    all_exceptions = data_exceptions + agent_exceptions + review_blocked

    # ---- STAGE 5: DELIVERY ----
    print("\n[Stage 5/5] Delivery + Audit ...")
    all_agents = [orchestrator, worker, verifier]
    audit_path = run_delivery(
        delivered=approved_records,
        exceptions=all_exceptions,
        agents=all_agents,
        case_id=case_id,
        seed_dir=seed_dir,
        pipeline_now=pipeline_now,
    )

    elapsed = time.monotonic() - t_start
    print(f"\n✓ Pipeline complete in {elapsed:.1f}s")
    print(f"  Delivered  : {len(approved_records)} records")
    print(f"  Exceptions : {len(all_exceptions)} records")
    print(f"  Audit      : {audit_path}")
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())
