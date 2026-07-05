"""
agents/worker.py — WorkerAgent: drafts branded staffing intelligence briefs.

Responsibilities:
  - Receive NormalizedRecord from Orchestrator (typed contract: OrchestratorToWorker)
  - Pick model via model router (cheap by default, escalate on retry/high-value)
  - Build prompt + call LLM (real or replay)
  - Validate response against output_schema.json
  - Retry (max MAX_RETRIES) on malformed; escalate to strong model on retry
  - Abstain on LOW_CONFIDENCE response (confidence < CONFIDENCE_THRESHOLD)
  - Return WorkerToOrchestrator (typed contract)

Agent-layer failures caught here:
  - AGENT_LOOP: step budget exceeded
  - AGENT_MALFORMED: still invalid after retries
  - BUDGET_EXCEEDED: projected cost > ceiling
"""
from __future__ import annotations
import json, os, time
from typing import Optional

from agents.base import BaseAgent, AgentLoopError, AgentMalformedError, BudgetExceededError
from contracts.record import (
    NormalizedRecord, WorkerDraft, AgentSpan,
    OrchestratorToWorker, WorkerToOrchestrator,
)
from models.llm import LLMClient
from models.router import pick_model, estimate_cost, MAX_COST_USD_PER_RECORD, would_exceed_budget

MAX_RETRIES = int(os.environ.get("WORKER_MAX_RETRIES", "2"))
CONFIDENCE_THRESHOLD = float(os.environ.get("CONFIDENCE_THRESHOLD", "0.5"))

SYSTEM_PROMPT = """You are a CEDX Staffing Intelligence assistant. 
Given a normalized work-request record, produce a structured staffing brief.
You MUST respond with valid JSON matching this exact schema:
{
  "record_id": "<string>",
  "owner": "<string>",
  "category": "<one of: ONBOARDING|RENEWAL|REVIEW|REPORT|INTAKE>",
  "normalized_amount": <number>,
  "summary": "<string, 20+ chars: what this record is about>",
  "action": "<string, 10+ chars: recommended next action>",
  "risk_level": "<one of: low|medium|high>",
  "deadline": "<date string>",
  "branded_by": "CEDX Staffing Intelligence Platform v1.0",
  "confidence": <float 0.0-1.0>,
  "abstain": <boolean>,
  "abstain_reason": "<string or null>"
}
Rules:
- Only use data from the provided record. Do NOT invent fields or values not present in the source.
- If the record is too ambiguous to produce confident output, set abstain=true, confidence<0.5.
- branded_by MUST be exactly "CEDX Staffing Intelligence Platform v1.0".
- risk_level: low for routine records, medium for high-value or unusual, high for compliance issues.
"""


def _build_prompt(record: NormalizedRecord) -> str:
    return f"""Process this work-request record and produce a staffing intelligence brief.

Record:
  id: {record.id}
  owner: {record.owner}
  deadline: {record.deadline}
  amount: {record.normalized_amount}
  category: {record.category}
  version: {record.version}
  notes: {record.notes}

Respond with JSON only."""


class WorkerAgent(BaseAgent):
    name = "Worker"
    role = "worker"
    models = ["gpt-4o-mini", "gpt-4o"]
    prompt_version = "v1.0"
    can_call = []  # Worker doesn't call other agents

    def __init__(self, llm_client: LLMClient, amendment_threshold: float = 15000.0):
        super().__init__(max_steps=int(os.environ.get("MAX_STEPS_PER_RECORD", "10")))
        self.llm = llm_client
        self.amendment_threshold = amendment_threshold

    def process(self, msg: OrchestratorToWorker) -> WorkerToOrchestrator:
        """
        Main entry point. Called by Orchestrator with typed message.
        Returns typed WorkerToOrchestrator message.
        """
        record = msg.record
        cumulative_cost = 0.0
        retries = 0
        span: Optional[AgentSpan] = None

        for attempt in range(MAX_RETRIES + 1):
            self._check_step_budget()

            model = pick_model(record, attempt, self.amendment_threshold)

            # Pre-flight budget check
            if would_exceed_budget(model, cumulative_cost):
                span = self.make_span(
                    status="routed",
                    model=model,
                    retries=retries,
                    cost_usd=cumulative_cost,
                )
                return WorkerToOrchestrator(
                    record_id=record.id,
                    draft=None,
                    span=span,
                    success=False,
                    failure_reason=f"Pre-flight budget check failed: cumulative={cumulative_cost:.4f}",
                    failure_code="BUDGET_EXCEEDED",
                )

            prompt = _build_prompt(record)
            t0 = time.monotonic()

            try:
                result = self.llm.complete(
                    record_id=record.id,
                    prompt=prompt,
                    model=model,
                    prompt_version=self.prompt_version,
                    agent_name=self.name,
                    system_prompt=SYSTEM_PROMPT,
                )
            except Exception as e:
                # LLM call itself failed
                retries += 1
                if attempt >= MAX_RETRIES:
                    span = self.make_span(status="routed", model=model, retries=retries,
                                         cost_usd=cumulative_cost)
                    return WorkerToOrchestrator(
                        record_id=record.id, draft=None, span=span,
                        success=False, failure_reason=str(e), failure_code="AGENT_MALFORMED",
                    )
                continue

            latency_ms = (time.monotonic() - t0) * 1000
            tokens_in = result.get("tokens_in", 0)
            tokens_out = result.get("tokens_out", 0)
            cost_usd = result.get("cost_usd", estimate_cost(model, tokens_in, tokens_out))
            cumulative_cost += cost_usd

            response = result.get("response", {})
            transcript_hash = result.get("transcript_hash")
            delivered_fields_hash = result.get("delivered_fields_hash")

            # Validate response structure
            try:
                draft = _parse_response(response, record)
            except (ValueError, KeyError, TypeError) as e:
                retries += 1
                if attempt >= MAX_RETRIES:
                    span = self.make_span(
                        status="routed", model=model,
                        tokens_in=tokens_in, tokens_out=tokens_out,
                        cost_usd=cumulative_cost, latency_ms=latency_ms,
                        retries=retries, transcript_hash=transcript_hash,
                    )
                    return WorkerToOrchestrator(
                        record_id=record.id, draft=None, span=span,
                        success=False,
                        failure_reason=f"Malformed response after {retries} retries: {e}",
                        failure_code="AGENT_MALFORMED",
                    )
                continue

            # Check abstain (LOW_CONFIDENCE)
            if draft.abstain or draft.confidence < CONFIDENCE_THRESHOLD:
                span = self.make_span(
                    status="abstained", model=model,
                    tokens_in=tokens_in, tokens_out=tokens_out,
                    cost_usd=cost_usd, latency_ms=latency_ms,
                    retries=retries, transcript_hash=transcript_hash,
                )
                return WorkerToOrchestrator(
                    record_id=record.id, draft=draft, span=span,
                    success=False,
                    failure_reason=draft.abstain_reason or "Low confidence — cannot produce valid output",
                    failure_code="LOW_CONFIDENCE",
                )

            # Success
            span = self.make_span(
                status="ok" if retries == 0 else "retried",
                model=model,
                tokens_in=tokens_in, tokens_out=tokens_out,
                cost_usd=cost_usd, latency_ms=latency_ms,
                retries=retries, transcript_hash=transcript_hash,
            )
            draft.model_used = model
            draft.prompt_version = self.prompt_version
            # Attach delivered_fields_hash to draft for downstream use
            draft.__dict__['_transcript_hash'] = transcript_hash
            draft.__dict__['_delivered_fields_hash'] = delivered_fields_hash

            return WorkerToOrchestrator(
                record_id=record.id, draft=draft, span=span, success=True,
            )

        # Should not reach here
        raise AgentMalformedError("Worker exhausted retries")


def _parse_response(response: dict, record: NormalizedRecord) -> WorkerDraft:
    """Parse and validate LLM response into WorkerDraft."""
    if not isinstance(response, dict):
        raise ValueError(f"Response is not a dict: {type(response)}")

    # Check abstain first
    abstain = bool(response.get("abstain", False))
    confidence = float(response.get("confidence", 1.0))

    if abstain or confidence < CONFIDENCE_THRESHOLD:
        # Return abstain draft — use source record values, don't validate output fields
        return WorkerDraft(
            record_id=record.id,
            owner=record.owner,
            category=record.category if record.category in ("ONBOARDING", "RENEWAL", "REVIEW", "REPORT", "INTAKE") else "REPORT",
            normalized_amount=record.normalized_amount,
            summary=response.get("summary", "Abstained — insufficient information"),
            action=response.get("action", "Route to human review"),
            risk_level="low",
            deadline=record.deadline,
            confidence=confidence,
            abstain=True,
            abstain_reason=response.get("abstain_reason") or "Low confidence — cannot produce valid output",
        )

    # Required fields validation
    required = ["summary", "action", "risk_level", "branded_by"]
    for field in required:
        if field not in response:
            raise ValueError(f"Missing required field: {field}")

    if response.get("branded_by") != "CEDX Staffing Intelligence Platform v1.0":
        raise ValueError(f"Invalid branded_by: {response.get('branded_by')}")

    risk = response.get("risk_level", "low")
    if risk not in ("low", "medium", "high"):
        raise ValueError(f"Invalid risk_level: {risk}")

    category = response.get("category", record.category)
    valid_cats = ("ONBOARDING", "RENEWAL", "REVIEW", "REPORT", "INTAKE")
    if category not in valid_cats:
        raise ValueError(f"Invalid category: {category}")

    return WorkerDraft(
        record_id=record.id,
        owner=record.owner,
        category=category,
        normalized_amount=float(response.get("normalized_amount", record.normalized_amount)),
        summary=str(response["summary"]),
        action=str(response["action"]),
        risk_level=risk,
        deadline=record.deadline,
        branded_by=response["branded_by"],
        confidence=confidence,
        abstain=False,
    )

