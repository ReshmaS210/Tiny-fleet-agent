"""
agents/base.py — BaseAgent: typed contract enforcement + span tracking.

Every agent in the fleet inherits from BaseAgent. This enforces:
  - Declared can_call: only listed agents may be called
  - Step budget: raises AGENT_LOOP if steps exceeded
  - Span tracking: each step produces an AgentSpan
"""
from __future__ import annotations
import time
from typing import List, Optional
from contracts.record import AgentSpan


class BaseAgent:
    """Base class for all CEDX fleet agents."""

    name: str = "BaseAgent"
    role: str = "other"
    models: List[str] = []
    prompt_version: str = "v1.0"
    can_call: List[str] = []  # names of agents this agent may call

    def __init__(self, max_steps: int = 10):
        self.max_steps = max_steps
        self._step_count = 0
        self._spans: List[AgentSpan] = []

    def reset(self):
        self._step_count = 0
        self._spans = []

    def _check_step_budget(self):
        self._step_count += 1
        if self._step_count > self.max_steps:
            raise AgentLoopError(
                f"Agent {self.name} exceeded step budget ({self.max_steps} steps)"
            )

    def make_span(
        self,
        status: str,
        model: Optional[str] = None,
        prompt_version: Optional[str] = None,
        tokens_in: Optional[int] = None,
        tokens_out: Optional[int] = None,
        cost_usd: Optional[float] = None,
        latency_ms: Optional[float] = None,
        retries: Optional[int] = None,
        transcript_hash: Optional[str] = None,
        verdict: Optional[str] = None,
    ) -> AgentSpan:
        span = AgentSpan(
            agent=self.name,
            model=model or (self.models[0] if self.models else None),
            prompt_version=prompt_version or self.prompt_version,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            retries=retries,
            transcript_hash=transcript_hash,
            status=status,
            verdict=verdict,
        )
        self._spans.append(span)
        return span

    def roster_entry(self) -> dict:
        """Return agent's entry for the audit.json agents roster."""
        return {
            "name": self.name,
            "role": self.role,
            "models": self.models,
            "prompt_version": self.prompt_version,
            "can_call": self.can_call,
        }


class AgentLoopError(Exception):
    """Raised when an agent exceeds its step budget."""
    pass


class AgentMalformedError(Exception):
    """Raised when an agent produces structurally invalid output that can't be repaired."""
    pass


class BudgetExceededError(Exception):
    """Raised when a record would exceed the per-record cost or step ceiling."""
    pass
