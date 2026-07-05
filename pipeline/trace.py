"""
pipeline/trace.py — Reconstruct one record's full agent decision path from the audit log.

Usage:
    python -m pipeline.trace --id REC-001
    make trace ID=REC-001
"""
from __future__ import annotations
import json, sys
from pathlib import Path


def trace_record(record_id: str, audit_path: str = "out/audit.json") -> int:
    p = Path(audit_path)
    if not p.exists():
        print(f"ERROR: Audit file not found: {audit_path}")
        return 1

    audit = json.loads(p.read_text("utf-8"))
    records = audit.get("records", [])

    target = next((r for r in records if r.get("id") == record_id), None)
    if target is None:
        print(f"ERROR: Record {record_id!r} not found in {audit_path}")
        print(f"Available IDs: {sorted(set(r.get('id') for r in records))}")
        return 1

    print("=" * 70)
    print(f"  AGENT TRACE — Record {record_id}")
    print("=" * 70)
    print(f"  Status       : {target.get('status', '?').upper()}")
    print(f"  Source Format: {target.get('source_format', '?')}")
    if target.get('reason_code'):
        print(f"  Reason Code  : {target.get('reason_code')}")
        print(f"  Reason Class : {target.get('reason_class') or 'agent-layer'}")
    if target.get('transcript_hash'):
        print(f"  Transcript   : {target.get('transcript_hash')}")
    if target.get('delivered_fields_hash'):
        print(f"  Fields Hash  : {target.get('delivered_fields_hash')}")
    print()

    trace = target.get("agent_trace", [])
    if not trace:
        print("  (no agent trace spans)")
    else:
        print(f"  Agent Spans ({len(trace)} total):")
        print("  " + "-" * 66)
        for i, span in enumerate(trace):
            agent = span.get("agent", "?")
            model = span.get("model") or "(no model)"
            status = span.get("status", "?")
            verdict = span.get("verdict")
            cost = span.get("cost_usd")
            lat = span.get("latency_ms")
            tokens_in = span.get("tokens_in")
            tokens_out = span.get("tokens_out")
            retries = span.get("retries")
            tx_hash = span.get("transcript_hash")

            print(f"  [{i+1}] {agent:15s} | status={status:10s} | model={model}")
            if verdict:
                print(f"       verdict={verdict}", end="")
                if verdict == "pass":
                    print(" ✓", end="")
                elif verdict == "fail":
                    print(" ✗ (OVERRULED)", end="")
                print()
            if cost is not None:
                print(f"       cost=${cost:.6f}", end="")
                if lat:
                    print(f"  latency={lat:.0f}ms", end="")
                if tokens_in:
                    print(f"  tokens={tokens_in}in/{tokens_out}out", end="")
                print()
            if retries:
                print(f"       retries={retries}")
            if tx_hash:
                print(f"       transcript={tx_hash[:30]}...")
            print()

    # Approval trail
    trail = target.get("approval_trail", [])
    if trail:
        print(f"  Approval Trail ({len(trail)} entries):")
        print("  " + "-" * 66)
        for e in trail:
            state = e.get("state", "?")
            actor = e.get("actor", "?")
            ts = e.get("ts", "?")[:19]
            reason = e.get("reason") or ""
            print(f"  [{state.upper():20s}] {actor:30s} @ {ts}")
            if reason:
                print(f"    reason: {reason}")

    # Delivered fields
    if target.get("delivered_fields"):
        print(f"\n  Delivered Fields:")
        print("  " + "-" * 66)
        for k, v in target["delivered_fields"].items():
            print(f"  {k:24s}: {v}")

    print()
    return 0


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Print agent trace for one record")
    ap.add_argument("--id", required=True, help="Record ID (e.g. REC-001)")
    ap.add_argument("--audit", default="out/audit.json")
    args = ap.parse_args()
    sys.exit(trace_record(args.id, args.audit))


if __name__ == "__main__":
    main()
