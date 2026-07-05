"""
models/router.py — Model router: cheap vs strong per-record decision.

Policy (justified in DECISIONS.md):
  - DEFAULT: cheap model (gpt-4o-mini) for all clean, routine records
  - ESCALATE to strong model (gpt-4o) when:
      * attempt > 0 (retry after malformed/low-quality output)
      * normalized_amount >= AMENDMENT_THRESHOLD (high-value, high-stakes)
      * category indicates high-risk (currently: none by default, configurable)
  - BUDGET_EXCEEDED raised if projected cost > MAX_COST_USD_PER_RECORD

This is intentionally rule-based so it generalizes to any held-out data.
"""
from __future__ import annotations
import os
from contracts.record import NormalizedRecord

CHEAP_MODEL = os.environ.get("CHEAP_MODEL", "gpt-4o-mini")
STRONG_MODEL = os.environ.get("STRONG_MODEL", "gpt-4o")

# Budget ceiling per record (env-overridable)
MAX_COST_USD_PER_RECORD = float(os.environ.get("MAX_COST_USD_PER_RECORD", "0.05"))
MAX_STEPS_PER_RECORD = int(os.environ.get("MAX_STEPS_PER_RECORD", "10"))

# Model cost per token (input, output) in USD
MODEL_COSTS = {
    "gpt-4o-mini":      (0.15e-6, 0.60e-6),
    "gpt-4o":           (2.50e-6, 10.0e-6),
    "claude-3-5-haiku": (0.80e-6, 4.00e-6),
    "gemini-1.5-flash": (0.075e-6, 0.30e-6),
}


def pick_model(record: NormalizedRecord, attempt: int, amendment_threshold: float) -> str:
    """
    Choose cheap or strong model based on record characteristics.
    Returns model name string.
    """
    # Escalate on retry
    if attempt > 0:
        return STRONG_MODEL
    # Escalate on high-value records (amendment threshold)
    if record.normalized_amount >= amendment_threshold:
        return STRONG_MODEL
    # Default: cheap
    return CHEAP_MODEL


def estimate_cost(model: str, tokens_in: int, tokens_out: int) -> float:
    """Estimate cost in USD for a given model + token counts."""
    cin, cout = MODEL_COSTS.get(model, (2.50e-6, 10.0e-6))
    return tokens_in * cin + tokens_out * cout


def check_budget(model: str, tokens_in: int, tokens_out: int, cumulative_cost: float) -> bool:
    """
    Returns True if this call would stay within budget.
    Returns False → caller should raise BUDGET_EXCEEDED.
    """
    projected = cumulative_cost + estimate_cost(model, tokens_in, tokens_out)
    return projected <= MAX_COST_USD_PER_RECORD


def would_exceed_budget(model: str, cumulative_cost: float) -> bool:
    """
    Pre-flight check: would calling this model at all risk exceeding budget?
    Assumes ~500 tokens in, ~300 tokens out as a conservative estimate.
    """
    projected = cumulative_cost + estimate_cost(model, 500, 300)
    return projected > MAX_COST_USD_PER_RECORD
