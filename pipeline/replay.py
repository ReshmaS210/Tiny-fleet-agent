"""
pipeline/replay.py — Reconstruct one delivered output's data lineage from the log.

Usage:
    python -m pipeline.replay --id REC-001
    make replay ID=REC-001
"""
from __future__ import annotations
import json, sys
from pathlib import Path


def replay_record(record_id: str, audit_path: str = "out/audit.json",
                  transcripts_dir: str = "transcripts") -> int:
    p = Path(audit_path)
    if not p.exists():
        print(f"ERROR: Audit file not found: {audit_path}")
        return 1

    audit = json.loads(p.read_text("utf-8"))
    records = audit.get("records", [])
    events = audit.get("events", [])

    target = next((r for r in records if r.get("id") == record_id), None)
    if target is None:
        print(f"ERROR: Record {record_id!r} not found in audit")
        return 1

    print("=" * 70)
    print(f"  DATA LINEAGE REPLAY — Record {record_id}")
    print("=" * 70)

    # 1. Source info
    print(f"\n[1] SOURCE")
    print(f"    Format        : {target.get('source_format')}")
    print(f"    Version       : {target.get('version', 1)}")
    print(f"    Source Hash   : {target.get('source_version_hash', 'N/A')}")

    # 2. Audit events for this record
    rec_events = [e for e in events if e.get("record_id") == record_id]
    if rec_events:
        print(f"\n[2] AUDIT EVENTS ({len(rec_events)} for this record)")
        for e in rec_events:
            print(f"    seq={e.get('seq'):3d} | {e.get('ts','')[:19]} | {e.get('actor'):30s} | {e.get('action')}")

    # 3. Agent trace lineage
    trace = target.get("agent_trace", [])
    print(f"\n[3] AGENT PROCESSING LINEAGE ({len(trace)} spans)")
    total_cost = 0.0
    for span in trace:
        cost = span.get("cost_usd") or 0.0
        total_cost += cost
        print(f"    {span.get('agent'):15s} [{span.get('status'):10s}] model={span.get('model') or 'N/A'}")
        if span.get("verdict"):
            print(f"      → verifier verdict: {span.get('verdict')}")
        if cost > 0:
            print(f"      → cost=${cost:.6f}  latency={span.get('latency_ms', 0):.0f}ms")

    # 4. Transcript
    tx_hash = target.get("transcript_hash")
    if tx_hash:
        stem = tx_hash.split(":")[-1]
        tx_path = Path(transcripts_dir) / f"{stem}.json"
        print(f"\n[4] LLM TRANSCRIPT")
        print(f"    Hash    : {tx_hash}")
        if tx_path.exists():
            tx = json.loads(tx_path.read_text("utf-8"))
            print(f"    Agent   : {tx.get('agent')}")
            print(f"    Model   : {tx.get('model')}")
            print(f"    Version : {tx.get('prompt_version')}")
            print(f"    Tokens  : {tx.get('tokens_in')}in / {tx.get('tokens_out')}out")
            print(f"    Cost    : ${tx.get('cost_usd', 0):.6f}")
            # Verify hash integrity
            import hashlib
            response = tx.get("response", {})
            raw = json.dumps(response, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            computed_hash = "sha256:" + hashlib.sha256(raw).hexdigest()
            stored_hash = tx.get("response_hash", "")
            integrity = "✓ VALID" if computed_hash == stored_hash else "✗ TAMPERED"
            print(f"    Integrity: {integrity}")
        else:
            print(f"    (transcript file not found at {tx_path})")

    # 5. Delivered fields
    df = target.get("delivered_fields")
    if df:
        print(f"\n[5] DELIVERED OUTPUT")
        for k, v in df.items():
            print(f"    {k:24s}: {v}")
        dfh = target.get("delivered_fields_hash")
        if dfh:
            import hashlib
            raw = json.dumps(df, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            computed = "sha256:" + hashlib.sha256(raw).hexdigest()
            integrity = "✓ VALID" if computed == dfh else "✗ TAMPERED"
            print(f"    [Hash integrity: {integrity}]")

    # 6. Approval chain
    trail = target.get("approval_trail", [])
    print(f"\n[6] APPROVAL CHAIN ({len(trail)} entries)")
    for e in trail:
        print(f"    [{e.get('state', '?').upper():20s}] {e.get('actor', '?'):30s} @ {e.get('ts', '')[:19]}")

    print(f"\n    Total lineage cost: ${total_cost:.6f}")
    print()
    return 0


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Replay data lineage for one record")
    ap.add_argument("--id", required=True, help="Record ID (e.g. REC-001)")
    ap.add_argument("--audit", default="out/audit.json")
    ap.add_argument("--transcripts", default="transcripts")
    args = ap.parse_args()
    sys.exit(replay_record(args.id, args.audit, args.transcripts))


if __name__ == "__main__":
    main()
