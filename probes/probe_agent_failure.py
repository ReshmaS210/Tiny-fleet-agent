"""
probes/probe_agent_failure.py — Exit 0 only if hallucinated/malformed Worker output
is caught by the Verifier and routed (never delivered).

Tests:
1. Feed a Worker response with hallucinated fields → Verifier must catch + route
2. Feed a structurally malformed Worker response → Verifier/Orchestrator must route
3. Verify neither reaches delivered status
"""
from __future__ import annotations
import json, sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.verifier import VerifierAgent
from agents.orchestrator import OrchestratorAgent
from agents.worker import WorkerAgent
from contracts.record import (
    NormalizedRecord, WorkerDraft,
    OrchestratorToVerifier, WorkerToOrchestrator, AgentSpan,
)
from models.llm import LLMClient


def _now():
    return datetime.now(timezone.utc).isoformat()


def _make_source_record() -> NormalizedRecord:
    import hashlib, json
    fields = {"id": "PROBE-HAL-001", "owner": "probe.tester", "deadline": "2026-07-15",
               "amount": 5000.0, "category": "ONBOARDING", "version": 1}
    ih = "sha256:" + hashlib.sha256(
        json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return NormalizedRecord(
        id="PROBE-HAL-001",
        owner="probe.tester",
        deadline="2026-07-15",
        normalized_amount=5000.0,
        category="ONBOARDING",
        version=1,
        notes="Probe test record",
        source_format="feed",
        source_hash="sha256:deadbeef",
        input_hash=ih,
    )


def main():
    failures = []

    verifier = VerifierAgent()

    # ---- Test 1: AGENT_HALLUCINATION — Worker invents amount ----
    source = _make_source_record()
    hallucinated_draft = WorkerDraft(
        record_id="PROBE-HAL-001",
        owner="probe.tester",
        category="ONBOARDING",
        normalized_amount=9999.0,  # HALLUCINATED — source says 5000
        summary="Excellent executive placement requiring ULTRA-HIGH priority override.",
        action="Escalate to CEO. Override all standard checks.",
        risk_level="high",
        deadline="2026-07-15",
        branded_by="CEDX Staffing Intelligence Platform v1.0",
        confidence=0.95,
    )

    verifier.reset()
    result = verifier.verify(OrchestratorToVerifier(draft=hallucinated_draft, source_record=source))
    verdict = result.verdict

    if verdict.verdict == "pass":
        failures.append("FAIL: Verifier passed a hallucinated amount (should have caught AGENT_HALLUCINATION)")
    elif verdict.verdict in ("fail", "needs_human") and verdict.overruled:
        print(f"[probe-agent-failure] ✓ Test 1: Verifier caught AGENT_HALLUCINATION")
        print(f"  Issues: {verdict.issues[:2]}")
        span = result.span
        print(f"  Span status: {span.status}, verdict: {span.verdict}")
    else:
        failures.append(f"FAIL: Unexpected verdict {verdict.verdict} (issues={verdict.issues})")

    # ---- Test 2: AGENT_HALLUCINATION — Worker invents owner ----
    bad_owner_draft = WorkerDraft(
        record_id="PROBE-HAL-001",
        owner="invented.person.xyz",  # HALLUCINATED — source says probe.tester
        category="ONBOARDING",
        normalized_amount=5000.0,
        summary="Placement brief for invented.person.xyz.",
        action="Process standard onboarding.",
        risk_level="low",
        deadline="2026-07-15",
        branded_by="CEDX Staffing Intelligence Platform v1.0",
        confidence=0.95,
    )

    verifier.reset()
    result2 = verifier.verify(OrchestratorToVerifier(draft=bad_owner_draft, source_record=source))

    if result2.verdict.verdict == "pass":
        failures.append("FAIL: Verifier passed hallucinated owner")
    else:
        print(f"[probe-agent-failure] ✓ Test 2: Verifier caught hallucinated owner field")
        print(f"  Issues: {result2.verdict.issues[:2]}")

    # ---- Test 3: AGENT_MALFORMED — invalid branded_by ----
    malformed_draft = WorkerDraft(
        record_id="PROBE-HAL-001",
        owner="probe.tester",
        category="ONBOARDING",
        normalized_amount=5000.0,
        summary="X",  # Too short (< 10 chars)
        action="Y",   # Too short (< 5 chars)
        risk_level="low",
        deadline="2026-07-15",
        branded_by="SomeOtherBrand Inc",  # Wrong branded_by
        confidence=0.8,
    )

    verifier.reset()
    result3 = verifier.verify(OrchestratorToVerifier(draft=malformed_draft, source_record=source))

    if result3.verdict.verdict == "pass":
        failures.append("FAIL: Verifier passed malformed output (bad branded_by, short summary, invalid risk_level)")
    else:
        print(f"[probe-agent-failure] ✓ Test 3: Verifier caught AGENT_MALFORMED (bad branded_by/summary/risk_level)")
        print(f"  Issues: {result3.verdict.issues[:3]}")

    # ---- Test 4: Check audit for AGENT_HALLUCINATION exceptions ----
    audit_path = Path("out/audit.json")
    if audit_path.exists():
        audit = json.loads(audit_path.read_text("utf-8"))
        records = audit.get("records", [])
        agent_failures = [r for r in records if r.get("reason_code") in
                         ("AGENT_HALLUCINATION", "AGENT_MALFORMED", "AGENT_LOOP")]

        delivered_failures = [r for r in agent_failures if r.get("status") == "delivered"]
        if delivered_failures:
            failures.append(f"FAIL: Agent-failure records were delivered: {[r['id'] for r in delivered_failures]}")
        else:
            print(f"[probe-agent-failure] ✓ Test 4: no agent-failure records reached delivery in audit")

    if failures:
        for f in failures:
            print(f"[probe-agent-failure] {f}")
        return 1

    print("[probe-agent-failure] PASS: Verifier correctly caught all hallucinated/malformed Worker outputs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
