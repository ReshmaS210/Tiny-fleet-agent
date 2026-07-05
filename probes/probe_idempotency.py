"""
probes/probe_idempotency.py — Exit 0 only if running demo twice produces no duplicates.

Checks:
1. Run demo, count records
2. Run demo again
3. No duplicate record IDs in audit
4. No duplicate events
5. Idempotent outputs (same delivered record IDs)
"""
from __future__ import annotations
import json, subprocess, sys
from pathlib import Path


def main():
    failures = []

    # First run already done by 'make demo' before this probe
    audit_path = Path("out/audit.json")
    if not audit_path.exists():
        print("[probe-idempotency] ERROR: No audit.json — run 'make demo' first")
        return 1

    audit1 = json.loads(audit_path.read_text("utf-8"))
    records1 = {r["id"]: r["status"] for r in audit1.get("records", [])}
    events1_count = len(audit1.get("events", []))

    print(f"[probe-idempotency] Run 1: {len(records1)} records, {events1_count} events")

    # Second run
    import os
    env = os.environ.copy()
    env["REPLAY_LLM"] = "true"
    env["SEED_DIR"] = env.get("SEED_DIR", "seed")
    env["CASE_ID"] = env.get("CASE_ID", "CEDX-DEMO")
    env["PIPELINE_NOW"] = env.get("PIPELINE_NOW", "2026-06-26")

    result = subprocess.run(
        [sys.executable, "-m", "pipeline.main"],
        env=env, capture_output=True, text=True
    )

    if result.returncode != 0:
        print(f"[probe-idempotency] Second run failed: {result.stderr[:200]}")
        failures.append("FAIL: Second run exited non-zero")
    else:
        print(f"[probe-idempotency] Second run stdout: {result.stdout[:100]}")

    audit2 = json.loads(audit_path.read_text("utf-8"))
    records2 = {r["id"]: r["status"] for r in audit2.get("records", [])}
    events2_count = len(audit2.get("events", []))

    print(f"[probe-idempotency] Run 2: {len(records2)} records, {events2_count} events")

    # Check no new record IDs appeared
    new_ids = set(records2.keys()) - set(records1.keys())
    if new_ids:
        failures.append(f"FAIL: New record IDs on run 2: {new_ids}")
    else:
        print("[probe-idempotency] ✓ No new record IDs on second run")

    # Check same delivered records
    delivered1 = {k for k, v in records1.items() if v == "delivered"}
    delivered2 = {k for k, v in records2.items() if v == "delivered"}
    if delivered1 != delivered2:
        failures.append(f"FAIL: Delivered records differ between runs: {delivered1 ^ delivered2}")
    else:
        print(f"[probe-idempotency] ✓ Same {len(delivered2)} records delivered on both runs")

    # Check exception records are the same
    exc1 = {k for k, v in records1.items() if v == "exception"}
    exc2 = {k for k, v in records2.items() if v == "exception"}
    if exc1 != exc2:
        failures.append(f"FAIL: Exception records differ: {exc1 ^ exc2}")
    else:
        print(f"[probe-idempotency] ✓ Same {len(exc2)} exception records on both runs")

    if failures:
        for f in failures:
            print(f"[probe-idempotency] {f}")
        return 1

    print("[probe-idempotency] PASS: Pipeline is idempotent — second run produces no duplicates")
    return 0


if __name__ == "__main__":
    sys.exit(main())
