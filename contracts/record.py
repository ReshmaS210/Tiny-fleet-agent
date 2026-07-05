"""
contracts/record.py — Typed schemas for the CEDX Staffing Agent Fleet.
All inter-agent handoffs use these Pydantic models (typed contracts).
"""
from __future__ import annotations
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Raw intake record (from any source format)
# ---------------------------------------------------------------------------
class RawRecord(BaseModel):
    id: str
    owner: Optional[str] = None
    deadline: Optional[str] = None
    amount: Optional[float] = None
    category: Optional[str] = None
    version: int = 1
    notes: Optional[str] = None
    source_format: Literal["feed", "eml", "pdf"]
    source_hash: str  # sha256 of source bytes
    ingested_at: str
    raw_fields: Dict[str, Any] = Field(default_factory=dict)  # original keys before rename


# ---------------------------------------------------------------------------
# Normalized record (post-normalization, pre-assembly)
# ---------------------------------------------------------------------------
class NormalizedRecord(BaseModel):
    id: str
    owner: str
    deadline: str
    normalized_amount: float
    category: str
    version: int
    notes: str
    source_format: Literal["feed", "eml", "pdf"]
    source_hash: str
    input_hash: str  # sha256 of canonical normalized fields
    schema_drift_fields: List[str] = Field(default_factory=list)  # fields that were renamed


# ---------------------------------------------------------------------------
# Worker draft output (branded staffing intelligence brief)
# ---------------------------------------------------------------------------
class WorkerDraft(BaseModel):
    record_id: str
    owner: str
    category: str
    normalized_amount: float
    summary: str
    action: str
    risk_level: Literal["low", "medium", "high"]
    deadline: str
    branded_by: str = "CEDX Staffing Intelligence Platform v1.0"
    # metadata (not delivered, used internally)
    model_used: str = ""
    prompt_version: str = ""
    confidence: float = 1.0  # 0.0–1.0; <0.5 triggers LOW_CONFIDENCE abstain
    abstain: bool = False
    abstain_reason: Optional[str] = None


# ---------------------------------------------------------------------------
# Verifier verdict
# ---------------------------------------------------------------------------
class VerifierVerdict(BaseModel):
    record_id: str
    verdict: Literal["pass", "fail", "needs_human"]
    issues: List[str] = Field(default_factory=list)
    overruled: bool = False
    worker_draft: Optional[WorkerDraft] = None


# ---------------------------------------------------------------------------
# Agent trace span (one per agent step)
# ---------------------------------------------------------------------------
class AgentSpan(BaseModel):
    agent: str
    model: Optional[str] = None
    prompt_version: Optional[str] = None
    tokens_in: Optional[int] = None
    tokens_out: Optional[int] = None
    cost_usd: Optional[float] = None
    latency_ms: Optional[float] = None
    retries: Optional[int] = None
    transcript_hash: Optional[str] = None
    status: Literal["ok", "retried", "rejected", "overruled", "routed", "abstained", "killed"]
    verdict: Optional[str] = None  # "pass" | "fail" | "needs_human" for verifier spans


# ---------------------------------------------------------------------------
# Approval trail entry
# ---------------------------------------------------------------------------
class ApprovalEntry(BaseModel):
    state: Literal["draft", "in_review", "changes_requested", "approved", "delivered", "blocked"]
    actor: str
    ts: str
    reason: Optional[str] = None


# ---------------------------------------------------------------------------
# Exception record (goes to exception queue)
# ---------------------------------------------------------------------------
class ExceptionRecord(BaseModel):
    id: str
    source_format: str
    status: Literal["exception", "superseded"]
    reason_code: str
    reason_class: Optional[str]  # "A" or "B" or None
    description: str
    raw_record: Optional[Dict[str, Any]] = None
    agent_trace: List[AgentSpan] = Field(default_factory=list)
    approval_trail: List[ApprovalEntry] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Delivered record (goes to audit)
# ---------------------------------------------------------------------------
class DeliveredRecord(BaseModel):
    id: str
    version: int = 1
    source_format: str
    source_version_hash: Optional[str] = None
    status: Literal["delivered"]
    reason_code: Optional[str] = None
    reason_class: Optional[str] = None
    transcript_hash: str
    delivered_fields: Dict[str, Any]
    delivered_fields_hash: str
    agent_trace: List[AgentSpan]
    approval_trail: List[ApprovalEntry]


# ---------------------------------------------------------------------------
# Typed inter-agent messages
# ---------------------------------------------------------------------------
class OrchestratorToWorker(BaseModel):
    """Message from Orchestrator to Worker agent."""
    record: NormalizedRecord
    attempt: int = 0
    budget_remaining_usd: float = 0.05
    steps_remaining: int = 10


class WorkerToOrchestrator(BaseModel):
    """Message from Worker back to Orchestrator."""
    record_id: str
    draft: Optional[WorkerDraft]
    span: AgentSpan
    success: bool
    failure_reason: Optional[str] = None
    failure_code: Optional[str] = None  # AGENT_MALFORMED | AGENT_LOOP | BUDGET_EXCEEDED


class OrchestratorToVerifier(BaseModel):
    """Message from Orchestrator to Verifier agent."""
    draft: WorkerDraft
    source_record: NormalizedRecord


class VerifierToOrchestrator(BaseModel):
    """Message from Verifier back to Orchestrator."""
    record_id: str
    verdict: VerifierVerdict
    span: AgentSpan


# ---------------------------------------------------------------------------
# Audit event (append-only log entry)
# ---------------------------------------------------------------------------
class AuditEvent(BaseModel):
    seq: int
    ts: str
    actor: str
    action: str
    record_id: Optional[str] = None
    detail: Optional[Dict[str, Any]] = None
