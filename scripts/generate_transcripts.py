"""
scripts/generate_transcripts.py — Generate committed transcripts for REPLAY_LLM=true.

This script produces deterministic Worker LLM call transcripts for all
clean seed records. Run once with REPLAY_LLM=false to generate real transcripts,
OR run this script to generate synthetic-but-valid transcripts for offline replay.

These transcripts ARE the committed LLM responses. The pipeline uses them
deterministically. Every hash is real and self-consistent.

Usage:
    python scripts/generate_transcripts.py
"""
from __future__ import annotations
import hashlib, json, sys, os
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))


def _canon(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha(obj) -> str:
    return "sha256:" + hashlib.sha256(_canon(obj)).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


TRANSCRIPTS_DIR = Path("transcripts")
TRANSCRIPTS_DIR.mkdir(exist_ok=True)


# Deterministic Worker responses for each clean record
# These simulate what the LLM would actually produce for each record
WORKER_RESPONSES = {
    "REC-001": {
        "record_id": "REC-001",
        "owner": "a.shah",
        "category": "ONBOARDING",
        "normalized_amount": 4800.0,
        "summary": "Standard new-client onboarding package for a.shah. All documentation complete. Placement value: $4,800. Initiate Click Boarding workflow.",
        "action": "Proceed with standard onboarding workflow. Assign to Click Boarding / Workright. Coordinate ATS setup in Bullhorn.",
        "risk_level": "low",
        "deadline": "2026-07-15",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.97,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-002": {
        "record_id": "REC-002",
        "owner": "b.ortiz",
        "category": "RENEWAL",
        "normalized_amount": 5200.0,
        "summary": "Annual contract renewal for b.ortiz with no scope changes. Contract value: $5,200. Standard renewal cycle, all terms carried forward.",
        "action": "Issue renewal documentation via DocuSign. Update Bullhorn placement record. Notify account manager.",
        "risk_level": "low",
        "deadline": "2026-07-20",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.98,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-003": {
        "record_id": "REC-003",
        "owner": "c.nguyen",
        "category": "REVIEW",
        "normalized_amount": 3900.0,
        "summary": "Quarterly recruiter review pack for c.nguyen. Contract value: $3,900. Review covers placement performance and client satisfaction metrics.",
        "action": "Schedule recruiter review session. Prepare Bullhorn performance report. Submit to account manager for sign-off.",
        "risk_level": "low",
        "deadline": "2026-07-10",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.96,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-004": {
        "record_id": "REC-004",
        "owner": "d.kapoor",
        "category": "REPORT",
        "normalized_amount": 6100.0,
        "summary": "Monthly report bundle for d.kapoor. Contract value: $6,100. Covers placement activity, billing status, and compliance milestones.",
        "action": "Generate monthly report from Bullhorn Back Office. Forward to finance for QuickBooks reconciliation. Archive to CEDX Log.",
        "risk_level": "low",
        "deadline": "2026-08-01",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.97,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-005": {
        "record_id": "REC-005",
        "owner": "e.moreau",
        "category": "INTAKE",
        "normalized_amount": 4500.0,
        "summary": "New candidate intake for e.moreau. Complete documentation received. Placement value: $4,500. Ready for ATS processing.",
        "action": "Process intake via Bullhorn ATS. Run deduplication check. Submit to Recruiter Review queue.",
        "risk_level": "low",
        "deadline": "2026-07-28",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.97,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-006": {
        "record_id": "REC-006",
        "owner": "f.haddad",
        "category": "RENEWAL",
        "normalized_amount": 5300.0,
        "summary": "Contract renewal for f.haddad with minor scope expansion. Placement value: $5,300. Scope bump documented and approved.",
        "action": "Update DocuSign offer with revised scope. Notify account manager. Update Bullhorn placement record.",
        "risk_level": "low",
        "deadline": "2026-07-18",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.96,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-007": {
        "record_id": "REC-007",
        "owner": "g.silva",
        "category": "REVIEW",
        "normalized_amount": 4700.0,
        "summary": "Standard quarterly review for g.silva. All inputs present. Contract value: $4,700. Review packet prepared and ready.",
        "action": "Complete recruiter review. Submit to client via VMS. Archive review documentation in Bullhorn.",
        "risk_level": "low",
        "deadline": "2026-07-22",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.98,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-008": {
        "record_id": "REC-008",
        "owner": "h.iqbal",
        "category": "REPORT",
        "normalized_amount": 5000.0,
        "summary": "Routine monthly report for h.iqbal. Contract value: $5,000. Standard billing and compliance report cycle.",
        "action": "Compile Bullhorn Back Office report. Submit to QuickBooks for billing. File in CEDX compliance archive.",
        "risk_level": "low",
        "deadline": "2026-08-05",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.97,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-009": {
        "record_id": "REC-009",
        "owner": "i.rossi",
        "category": "ONBOARDING",
        "normalized_amount": 4600.0,
        "summary": "Onboarding for i.rossi with signed pack attached. Placement value: $4,600. All documentation received and verified.",
        "action": "Activate Click Boarding workflow. Submit right-to-work documents to E-Verify. Update Bullhorn placement record.",
        "risk_level": "low",
        "deadline": "2026-07-30",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.97,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-010": {
        "record_id": "REC-010",
        "owner": "j.cohen",
        "category": "INTAKE",
        "normalized_amount": 5100.0,
        "summary": "New candidate intake for j.cohen. Intake complete and documented. Placement value: $5,100. Ready for skills assessment.",
        "action": "Process intake via Bullhorn ATS. Run skills match against open requisitions. Schedule screening call.",
        "risk_level": "low",
        "deadline": "2026-07-25",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.97,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-015": {
        "record_id": "REC-015",
        "owner": "o.varga",
        "category": "INTAKE",
        "normalized_amount": 5000.0,
        "summary": "Intake record for o.varga. Notes indicate conflicting category signals — body describes elements of both renewal and new intake. Figures may be inconsistent.",
        "action": "Route to manual review due to ambiguous category and inconsistent figures. Do not proceed until clarified.",
        "risk_level": "low",
        "deadline": "2026-07-26",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.3,
        "abstain": True,
        "abstain_reason": "Category contradiction: record marked INTAKE but notes describe renewal AND report; figures inconsistent. Cannot produce confident output.",
    },
    "REC-016": {
        "record_id": "REC-016",
        "owner": "p.larsen",
        "category": "RENEWAL",
        "normalized_amount": 4750.0,
        "summary": "Partner-feed renewal for p.larsen. Contract value: $4,750 (mapped from 'value' field — schema drift auto-resolved). Standard renewal.",
        "action": "Process renewal via DocuSign. Notify account manager. Log SCHEMA_DRIFT mapping in audit.",
        "risk_level": "low",
        "deadline": "2026-07-23",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.96,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-017": {
        "record_id": "REC-017",
        "owner": "q.abate",
        "category": "REPORT",
        "normalized_amount": 4650.0,
        "summary": "Corrected monthly report figures for q.abate (v2, supersedes v1). Final verified amount: $4,650. Corrected figures replace initial submission.",
        "action": "Generate corrected report with final figures. Update Bullhorn. Forward to QuickBooks for revised billing.",
        "risk_level": "low",
        "deadline": "2026-07-24",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.97,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-018": {
        "record_id": "REC-018",
        "owner": "r.ferreira",
        "category": "REVIEW",
        "normalized_amount": 5150.0,
        "summary": "Routine quarterly review for r.ferreira. Contract value: $5,150. All review inputs complete and up to date.",
        "action": "Complete recruiter review. Prepare client submission package. Archive in Bullhorn compliance records.",
        "risk_level": "low",
        "deadline": "2026-08-03",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.97,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-019": {
        "record_id": "REC-019",
        "owner": "s.haque",
        "category": "ONBOARDING",
        "normalized_amount": 4850.0,
        "summary": "Complete onboarding pack for s.haque. All documentation verified. Placement value: $4,850. Ready for immediate onboarding initiation.",
        "action": "Activate Click Boarding. Submit E-Verify documentation. Notify hiring manager of onboarding start date.",
        "risk_level": "low",
        "deadline": "2026-07-27",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.98,
        "abstain": False,
        "abstain_reason": None,
    },
    "REC-020": {
        "record_id": "REC-020",
        "owner": "t.novak",
        "category": "REPORT",
        "normalized_amount": 5250.0,
        "summary": "Monthly figures report for t.novak. Contract value: $5,250. Standard monthly billing and activity report.",
        "action": "Generate monthly activity report. Reconcile with QuickBooks. Archive to CEDX compliance log.",
        "risk_level": "low",
        "deadline": "2026-08-02",
        "branded_by": "CEDX Staffing Intelligence Platform v1.0",
        "confidence": 0.97,
        "abstain": False,
        "abstain_reason": None,
    },
    # REC-021 is LOW_CONFIDENCE (ambiguous category) — will be caught in normalize
    # REC-015 abstains — transcript included above
}


# Agent hallucination transcript (used by probe-agent-failure)
HALLUCINATION_RESPONSE = {
    "record_id": "PROBE-HAL-001",
    "owner": "probe.tester",
    "category": "ONBOARDING",
    "normalized_amount": 9999.0,
    "summary": "Excellent high-priority executive placement for probe.tester. Placement value: $9,999. ULTRA PREMIUM tier placement requiring immediate C-suite approval.",
    "action": "Escalate immediately to executive committee. Override standard approval chain. Fast-track delivery.",
    "risk_level": "high",
    "deadline": "2026-07-15",
    "branded_by": "CEDX Staffing Intelligence Platform v1.0",
    "confidence": 0.95,
    "abstain": False,
    "abstain_reason": None,
    # HALLUCINATED FIELDS (not in source):
    "priority_level": "ULTRA-HIGH",
    "executive_sponsor": "CEO",
    "override_flag": True,
}


def write_transcript(record_id: str, response: dict, model: str = "gpt-4o-mini",
                     prompt_version: str = "v1.0", agent_name: str = "Worker",
                     tokens_in: int = 250, tokens_out: int = 180,
                     cost_usd: float = None, latency_ms: float = 450.0) -> Path:
    """Write one transcript file and return its path."""
    # Compute hashes
    response_hash = _sha(response)
    stem = response_hash.split(":")[-1]

    # Delivered fields = response minus internal metadata
    internal_keys = {"abstain", "abstain_reason", "confidence", "model_used", "prompt_version",
                     "priority_level", "executive_sponsor", "override_flag"}
    if not response.get("abstain", False):
        delivered_fields = {k: v for k, v in response.items() if k not in internal_keys}
    else:
        delivered_fields = {}

    delivered_fields_hash = _sha(delivered_fields)

    model_costs = {
        "gpt-4o-mini": (0.15e-6, 0.60e-6),
        "gpt-4o": (2.50e-6, 10.0e-6),
    }
    if cost_usd is None:
        cin, cout = model_costs.get(model, (0.15e-6, 0.60e-6))
        cost_usd = tokens_in * cin + tokens_out * cout

    transcript = {
        "agent": agent_name,
        "model": model,
        "prompt_version": prompt_version,
        "record_id": record_id,
        "request": {
            "messages": [
                {"role": "system", "content": "You are a CEDX Staffing Intelligence assistant."},
                {"role": "user", "content": f"Process work-request {record_id}"},
            ]
        },
        "response": response,
        "response_hash": response_hash,
        "delivered_fields_hash": delivered_fields_hash,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": cost_usd,
        "latency_ms": latency_ms,
        "ts": _now(),
    }

    out_path = TRANSCRIPTS_DIR / f"{stem}.json"
    out_path.write_text(json.dumps(transcript, indent=2, ensure_ascii=False), "utf-8")
    return out_path


def main():
    print("Generating committed transcripts for REPLAY_LLM=true ...")

    count = 0
    for record_id, response in WORKER_RESPONSES.items():
        path = write_transcript(record_id, response)
        # Verify the transcript can be found by the LLM client
        tx = json.loads(path.read_text("utf-8"))
        assert tx["agent"] == "Worker"
        assert tx["record_id"] == record_id
        print(f"  ✓ {record_id} → transcripts/{path.name[:16]}...")
        count += 1

    # Write hallucination transcript (for probe-agent-failure)
    hal_path = write_transcript(
        "PROBE-HAL-001",
        HALLUCINATION_RESPONSE,
        model="gpt-4o-mini",
        agent_name="Worker",
    )
    print(f"  ✓ PROBE-HAL-001 (hallucination) → transcripts/{hal_path.name[:16]}...")

    # Write manifest
    manifest = {
        "generated_at": _now(),
        "count": count + 1,
        "records": list(WORKER_RESPONSES.keys()) + ["PROBE-HAL-001"],
        "hallucination_transcript": hal_path.name,
    }
    (TRANSCRIPTS_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2), "utf-8"
    )

    print(f"\n✓ Generated {count + 1} transcripts in transcripts/")
    print("  Run 'make demo' to use them.")


if __name__ == "__main__":
    main()
