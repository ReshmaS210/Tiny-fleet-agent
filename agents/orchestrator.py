"""
agents/orchestrator.py — OrchestratorAgent: owns the run, delegates, enforces budgets.

Responsibilities:
  - Receive normalized clean records from the pipeline
  - Decide which Worker agent handles each record
  - Enforce per-record step + cost budgets (AGENT_LOOP, BUDGET_EXCEEDED)
  - Send each record through Worker → Verifier
  - Route exceptions (agent failures) to exception queue
  - On Verifier rejection: retry Worker once with strong model, then route to human
  - Return typed results: list of (DeliveredRecord | ExceptionRecord)

This agent owns the fleet topology. Business logic lives in Worker + Verifier.
"""
from __future__ import annotations
import os, time
from typing import List, Optional, Tuple, Union

from agents.base import BaseAgent, AgentLoopError, BudgetExceededError
from agents.worker import WorkerAgent
from agents.verifier import VerifierAgent
from contracts.record import (
    NormalizedRecord, WorkerDraft, AgentSpan, ApprovalEntry,
    OrchestratorToWorker, WorkerToOrchestrator,
    OrchestratorToVerifier, VerifierToOrchestrator,
    ExceptionRecord, DeliveredRecord,
)
from models.router import MAX_COST_USD_PER_RECORD, MAX_STEPS_PER_RECORD
import hashlib, json
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canon(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha(obj) -> str:
    return "sha256:" + hashlib.sha256(_canon(obj)).hexdigest()


class OrchestratorAgent(BaseAgent):
    name = "Orchestrator"
    role = "orchestrator"
    models = []  # Orchestrator is rule-based; no LLM calls
    prompt_version = "v1.0"
    can_call = ["Worker", "Verifier"]  # typed can_call list

    def __init__(self, worker: WorkerAgent, verifier: VerifierAgent,
                 amendment_threshold: float = 15000.0):
        super().__init__(max_steps=MAX_STEPS_PER_RECORD * 3)  # orchestrator budget is wider
        self.worker = worker
        self.verifier = verifier
        self.amendment_threshold = amendment_threshold

    def run_record(
        self, record: NormalizedRecord
    ) -> Union[DeliveredRecord, ExceptionRecord]:
        """
        Process one normalized record through Worker → Verifier → delivery/exception.
        Returns DeliveredRecord or ExceptionRecord.
        """
        cumulative_cost = 0.0
        steps = 0
        all_spans: List[AgentSpan] = []

        # Add orchestrator intake span
        intake_span = self.make_span(status="ok")
        all_spans.append(intake_span)

        # --- Step budget wrapper ---
        def _inc_step():
            nonlocal steps
            steps += 1
            if steps > MAX_STEPS_PER_RECORD:
                raise AgentLoopError(f"Record {record.id} exceeded {MAX_STEPS_PER_RECORD} steps")

        try:
            # ---- WORKER CALL (attempt 1) ----
            _inc_step()
            self.worker.reset()
            worker_msg = OrchestratorToWorker(
                record=record,
                attempt=0,
                budget_remaining_usd=MAX_COST_USD_PER_RECORD - cumulative_cost,
                steps_remaining=MAX_STEPS_PER_RECORD - steps,
            )
            worker_result: WorkerToOrchestrator = self.worker.process(worker_msg)
            worker_span = worker_result.span
            all_spans.append(worker_span)
            cumulative_cost += (worker_span.cost_usd or 0.0)

            # Check for worker-side agent failures
            if not worker_result.success:
                failure_code = worker_result.failure_code or "AGENT_MALFORMED"

                if failure_code == "LOW_CONFIDENCE":
                    return self._make_exception(
                        record, "LOW_CONFIDENCE", "A",
                        worker_result.failure_reason or "Worker abstained — low confidence",
                        all_spans,
                    )
                elif failure_code == "BUDGET_EXCEEDED":
                    return self._make_exception(
                        record, "BUDGET_EXCEEDED", None,
                        worker_result.failure_reason or "Budget exceeded",
                        all_spans,
                    )
                elif failure_code == "AGENT_MALFORMED":
                    # One retry with strong model
                    _inc_step()
                    self.worker.reset()
                    retry_msg = OrchestratorToWorker(
                        record=record, attempt=1,
                        budget_remaining_usd=MAX_COST_USD_PER_RECORD - cumulative_cost,
                        steps_remaining=MAX_STEPS_PER_RECORD - steps,
                    )
                    retry_result: WorkerToOrchestrator = self.worker.process(retry_msg)
                    all_spans.append(retry_result.span)
                    cumulative_cost += (retry_result.span.cost_usd or 0.0)

                    if not retry_result.success:
                        return self._make_exception(
                            record, "AGENT_MALFORMED", None,
                            "Worker malformed after retry",
                            all_spans,
                        )
                    worker_result = retry_result

            draft = worker_result.draft
            assert draft is not None

            # ---- VERIFIER CALL ----
            _inc_step()
            self.verifier.reset()
            verifier_msg = OrchestratorToVerifier(draft=draft, source_record=record)
            verifier_result: VerifierToOrchestrator = self.verifier.verify(verifier_msg)
            verifier_span = verifier_result.span
            all_spans.append(verifier_span)

            verdict = verifier_result.verdict

            if verdict.verdict == "pass":
                # Verifier approved → move to delivery
                return self._make_delivered(record, draft, all_spans, worker_result)

            elif verdict.verdict == "fail":
                # Verifier OVERRULED Worker — log both sides
                # Classify: hallucination vs malformed
                hallucination = any("HALLUCINATION" in i for i in verdict.issues)
                reason_code = "AGENT_HALLUCINATION" if hallucination else "AGENT_MALFORMED"

                # Retry with strong model once
                _inc_step()
                self.worker.reset()
                retry_msg2 = OrchestratorToWorker(
                    record=record, attempt=1,
                    budget_remaining_usd=MAX_COST_USD_PER_RECORD - cumulative_cost,
                    steps_remaining=MAX_STEPS_PER_RECORD - steps,
                )
                retry_result2: WorkerToOrchestrator = self.worker.process(retry_msg2)
                all_spans.append(retry_result2.span)
                cumulative_cost += (retry_result2.span.cost_usd or 0.0)

                if retry_result2.success and retry_result2.draft:
                    # Verify the retry output
                    _inc_step()
                    self.verifier.reset()
                    v2_msg = OrchestratorToVerifier(
                        draft=retry_result2.draft, source_record=record
                    )
                    v2_result: VerifierToOrchestrator = self.verifier.verify(v2_msg)
                    all_spans.append(v2_result.span)

                    if v2_result.verdict.verdict == "pass":
                        return self._make_delivered(record, retry_result2.draft, all_spans, retry_result2)

                # Still failing → route to human
                return self._make_exception(
                    record, reason_code, None,
                    f"Verifier overruled Worker (issues: {'; '.join(verdict.issues[:3])}). "
                    f"Retry also failed. Routed to human.",
                    all_spans,
                )

            else:  # needs_human
                return self._make_exception(
                    record, "UNVERIFIED_ANOMALY", "A",
                    f"Verifier flagged record for human review: {'; '.join(verdict.issues[:3])}",
                    all_spans,
                )

        except AgentLoopError as e:
            loop_span = self.make_span(status="killed")
            all_spans.append(loop_span)
            return self._make_exception(record, "AGENT_LOOP", None, str(e), all_spans)

        except BudgetExceededError as e:
            budget_span = self.make_span(status="routed")
            all_spans.append(budget_span)
            return self._make_exception(record, "BUDGET_EXCEEDED", None, str(e), all_spans)

    def _make_delivered(
        self,
        record: NormalizedRecord,
        draft: WorkerDraft,
        spans: List[AgentSpan],
        worker_result: WorkerToOrchestrator,
    ) -> DeliveredRecord:
        """Build a DeliveredRecord (pre-approval — will go through state machine)."""
        delivered_fields = {
            "record_id": draft.record_id,
            "owner": draft.owner,
            "category": draft.category,
            "normalized_amount": draft.normalized_amount,
            "summary": draft.summary,
            "action": draft.action,
            "risk_level": draft.risk_level,
            "deadline": draft.deadline,
            "branded_by": draft.branded_by,
        }
        delivered_fields_hash = _sha(delivered_fields)

        # Get transcript_hash from the draft's internal cache
        transcript_hash = draft.__dict__.get('_transcript_hash') or worker_result.span.transcript_hash

        # Preserve SCHEMA_DRIFT reason_code for auto-resolved field renames
        reason_code = None
        reason_class = None
        if record.schema_drift_fields:
            reason_code = "SCHEMA_DRIFT"
            reason_class = "B"

        return DeliveredRecord(
            id=record.id,
            version=record.version,
            source_format=record.source_format,
            source_version_hash=record.source_hash,
            status="delivered",
            reason_code=reason_code,
            reason_class=reason_class,
            transcript_hash=transcript_hash,
            delivered_fields=delivered_fields,
            delivered_fields_hash=delivered_fields_hash,
            agent_trace=spans,
            approval_trail=[
                ApprovalEntry(state="draft", actor="Worker", ts=_now(), reason="Draft created"),
                ApprovalEntry(state="in_review", actor="Verifier", ts=_now(), reason="Sent for verification"),
            ],
        )

    def _make_exception(
        self,
        record: NormalizedRecord,
        reason_code: str,
        reason_class: Optional[str],
        description: str,
        spans: List[AgentSpan],
    ) -> ExceptionRecord:
        return ExceptionRecord(
            id=record.id,
            source_format=record.source_format,
            status="exception",
            reason_code=reason_code,
            reason_class=reason_class,
            description=description,
            agent_trace=spans,
            approval_trail=[
                ApprovalEntry(state="blocked", actor="Orchestrator", ts=_now(),
                              reason=f"{reason_code}: {description[:80]}"),
            ],
        )
