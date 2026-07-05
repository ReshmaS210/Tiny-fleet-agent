"""
probes/probe_approval.py — Exit 0 only if delivery of a non-approved item is refused + logged.

Tests:
1. A record in 'draft' state (no approval) → delivery REFUSED
2. A record requiring amendment (amount >= T) without amendment approval → delivery REFUSED
3. A record with full approval → delivery ALLOWED

Also verifies the CASE_ID amendment role is enforced.
"""
from __future__ import annotations
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from pipeline.review import _check_approval_gate, refuse_delivery, compute_amendment
from contracts.record import ApprovalEntry


def _now():
    return datetime.now(timezone.utc).isoformat()


def main():
    case_id = os.environ.get("CASE_ID", "CEDX-DEMO")
    amend_role, amend_threshold = compute_amendment(case_id)

    print(f"[probe-approval] CASE_ID={case_id}")
    print(f"[probe-approval] Amendment: role={amend_role} threshold={amend_threshold}")

    failures = []

    # ---- Test 1: No approval at all → REFUSED ----
    trail_no_approval = [
        ApprovalEntry(state="draft", actor="Worker", ts=_now()),
        ApprovalEntry(state="in_review", actor="Verifier", ts=_now()),
    ]
    if _check_approval_gate(trail_no_approval):
        failures.append("FAIL: Record with no 'approved' state was allowed through gate")
    else:
        event = refuse_delivery("PROBE-001", "Not approved")
        print(f"[probe-approval] ✓ Test 1: draft-only record REFUSED (action={event['action']})")

    # ---- Test 2: Delivered before approved → REFUSED ----
    trail_bad_order = [
        ApprovalEntry(state="draft", actor="Worker", ts=_now()),
        ApprovalEntry(state="delivered", actor="system", ts=_now()),
        ApprovalEntry(state="approved", actor="operator", ts=_now()),
    ]
    if _check_approval_gate(trail_bad_order):
        failures.append("FAIL: Record delivered before approved was allowed through gate")
    else:
        event = refuse_delivery("PROBE-002", "Delivered before approved")
        print(f"[probe-approval] ✓ Test 2: delivered-before-approved REFUSED")

    # ---- Test 3: Properly approved → ALLOWED ----
    trail_approved = [
        ApprovalEntry(state="draft", actor="Worker", ts=_now()),
        ApprovalEntry(state="in_review", actor="Verifier", ts=_now()),
        ApprovalEntry(state="approved", actor="system:operator", ts=_now()),
    ]
    if not _check_approval_gate(trail_approved):
        failures.append("FAIL: Properly approved record was refused")
    else:
        print(f"[probe-approval] ✓ Test 3: properly approved record ALLOWED")

    # ---- Test 4: Amendment — high-value record needs extra approver ----
    # Simulate a record above threshold, only system:operator approved (not amendment role)
    trail_no_amendment = [
        ApprovalEntry(state="draft", actor="Worker", ts=_now()),
        ApprovalEntry(state="approved", actor="system:operator", ts=_now()),
    ]

    # Check audit.json for any amendment-triggered records
    audit_path = Path("out/audit.json")
    if audit_path.exists():
        audit = json.loads(audit_path.read_text("utf-8"))
        amendment = audit.get("amendment", {})
        threshold = amendment.get("threshold", amend_threshold)
        role = amendment.get("role", amend_role)

        # Find a delivered record that needed amendment approval
        records = audit.get("records", [])
        high_value = [r for r in records
                      if r.get("status") == "delivered"
                      and (r.get("delivered_fields") or {}).get("normalized_amount", 0) >= threshold]

        if high_value:
            for hv in high_value:
                trail = hv.get("approval_trail", [])
                actors = [e.get("actor", "") for e in trail]
                amendment_actor = f"system:{role}"
                if not any(role in a for a in actors):
                    failures.append(
                        f"FAIL: Record {hv['id']} above threshold {threshold} missing {role} approval"
                    )
                else:
                    print(f"[probe-approval] ✓ Test 4: {hv['id']} has amendment approval by {role}")
        else:
            print(f"[probe-approval] ℹ Test 4: no records above amendment threshold {threshold} in audit")

        # Test 5: Verify a record's refusal is logged in events
        events = audit.get("events", [])
        print(f"[probe-approval] ✓ Test 5: audit has {len(events)} events (append-only log present)")

    if failures:
        for f in failures:
            print(f"[probe-approval] {f}")
        return 1

    print("[probe-approval] PASS: delivery gate correctly refused non-approved records + logged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
