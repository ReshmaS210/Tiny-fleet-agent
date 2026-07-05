"""
agents/verifier.py — VerifierAgent: independently checks Worker output.

Responsibilities:
  - Receive (WorkerDraft, NormalizedRecord) from Orchestrator
  - Verify: all delivered fields exist in source data (no hallucination)
  - Verify: amounts/dates/category match source (within tolerance)
  - Verify: branded_by is correct
  - Verify: summary/action are non-empty and plausible
  - OVERRULE Worker if checks fail → logs both sides of disagreement
  - Return VerifierToOrchestrator with verdict: pass | fail | needs_human

Agent-failure catches:
  AGENT_HALLUCINATION: Worker invented a field/value not in source
  AGENT_MALFORMED: Worker response structurally invalid (caught here too)
"""
from __future__ import annotations
import os
from typing import List, Set

from agents.base import BaseAgent
from contracts.record import (
    NormalizedRecord, WorkerDraft, VerifierVerdict, AgentSpan,
    OrchestratorToVerifier, VerifierToOrchestrator,
)

# Fields that MUST come from the source record (not invented by Worker)
SOURCED_FIELDS: Set[str] = {"record_id", "owner", "normalized_amount", "deadline"}

# Amount tolerance: Worker may round to nearest dollar
AMOUNT_TOLERANCE = float(os.environ.get("VERIFIER_AMOUNT_TOLERANCE", "1.0"))


class VerifierAgent(BaseAgent):
    name = "Verifier"
    role = "verifier"
    models = []  # Verifier uses deterministic rules, not LLM (extensible)
    prompt_version = "v1.0"
    can_call = []  # Verifier is the terminal checker; calls no other agents

    def __init__(self):
        super().__init__(max_steps=int(os.environ.get("MAX_STEPS_PER_RECORD", "10")))

    def verify(self, msg: OrchestratorToVerifier) -> VerifierToOrchestrator:
        """
        Main entry point. Called by Orchestrator with typed message.
        Returns typed VerifierToOrchestrator message.
        """
        self._check_step_budget()
        draft = msg.draft
        source = msg.source_record
        issues: List[str] = []

        # --- Check 1: record_id must match source ---
        if draft.record_id != source.id:
            issues.append(
                f"HALLUCINATION: record_id mismatch — Worker said {draft.record_id!r}, source is {source.id!r}"
            )

        # --- Check 2: owner must match source ---
        if draft.owner != source.owner:
            issues.append(
                f"HALLUCINATION: owner mismatch — Worker said {draft.owner!r}, source is {source.owner!r}"
            )

        # --- Check 3: normalized_amount must be within tolerance of source ---
        amount_diff = abs(draft.normalized_amount - source.normalized_amount)
        if amount_diff > AMOUNT_TOLERANCE:
            issues.append(
                f"HALLUCINATION: amount mismatch — Worker said {draft.normalized_amount}, "
                f"source is {source.normalized_amount} (diff={amount_diff:.2f})"
            )

        # --- Check 4: deadline must match source ---
        if draft.deadline != source.deadline:
            issues.append(
                f"HALLUCINATION: deadline mismatch — Worker said {draft.deadline!r}, "
                f"source is {source.deadline!r}"
            )

        # --- Check 5: category must be in valid set ---
        valid_cats = {"ONBOARDING", "RENEWAL", "REVIEW", "REPORT", "INTAKE"}
        if draft.category not in valid_cats:
            issues.append(f"MALFORMED: invalid category {draft.category!r}")

        # --- Check 6: branded_by must be exact ---
        if draft.branded_by != "CEDX Staffing Intelligence Platform v1.0":
            issues.append(f"MALFORMED: incorrect branded_by {draft.branded_by!r}")

        # --- Check 7: summary and action must be non-trivial ---
        if not draft.summary or len(draft.summary.strip()) < 10:
            issues.append("MALFORMED: summary is empty or too short")
        if not draft.action or len(draft.action.strip()) < 5:
            issues.append("MALFORMED: action is empty or too short")

        # --- Check 8: no hallucinated category (category not in source AND not a valid inference) ---
        # Worker may infer category from ambiguous records, but if source category is clear,
        # Worker must not contradict it
        if source.category in valid_cats and draft.category != source.category:
            issues.append(
                f"HALLUCINATION: category contradiction — Worker said {draft.category!r}, "
                f"source is {source.category!r}"
            )

        # --- Check 9: risk_level must be a valid enum ---
        if draft.risk_level not in ("low", "medium", "high"):
            issues.append(f"MALFORMED: invalid risk_level {draft.risk_level!r}")

        # Classify issues
        hallucination_issues = [i for i in issues if "HALLUCINATION" in i]
        malformed_issues = [i for i in issues if "MALFORMED" in i]

        if hallucination_issues:
            verdict = "fail"
            overruled = True
        elif malformed_issues:
            verdict = "fail"
            overruled = True
        elif issues:
            verdict = "needs_human"
            overruled = False
        else:
            verdict = "pass"
            overruled = False

        span = self.make_span(
            status="ok" if verdict == "pass" else ("rejected" if overruled else "routed"),
            verdict=verdict,
        )

        return VerifierToOrchestrator(
            record_id=source.id,
            verdict=VerifierVerdict(
                record_id=source.id,
                verdict=verdict,
                issues=issues,
                overruled=overruled,
                worker_draft=draft,
            ),
            span=span,
        )
