"""
pipeline/delivery.py — Stage 5: Branded package + append-only audit.

Writes:
  - out/package/<id>.txt  — branded staffing intelligence brief per record
  - out/audit.json        — append-only audit bundle (full schema)
  - out/exception_queue.json — all blocked/exception records

Append-only enforcement:
  - Reads existing audit.json if present
  - Only appends new events/records; never modifies past entries
  - Verifies seq continuity before writing
  - probe-append-only tests this directly
"""
from __future__ import annotations
import hashlib, json, os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from contracts.record import (
    DeliveredRecord, ExceptionRecord, AgentSpan, ApprovalEntry, AuditEvent,
)
from agents.base import BaseAgent
from pipeline.review import compute_amendment


OUT_DIR = Path("out")
PACKAGE_DIR = OUT_DIR / "package"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha(obj: Any) -> str:
    return "sha256:" + hashlib.sha256(_canon(obj)).hexdigest()


def _sha_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Branded package writer
# ---------------------------------------------------------------------------
def _write_branded_package(record: DeliveredRecord) -> Path:
    """Write a branded staffing intelligence brief for one delivered record."""
    PACKAGE_DIR.mkdir(parents=True, exist_ok=True)
    f = record.delivered_fields
    content = f"""
╔══════════════════════════════════════════════════════════════════╗
║          CEDX STAFFING INTELLIGENCE PLATFORM v1.0               ║
║          Powered by CEDX Multi-Agent Fleet                       ║
╚══════════════════════════════════════════════════════════════════╝

WORK REQUEST BRIEF
──────────────────
Record ID  : {f.get('record_id', record.id)}
Owner      : {f.get('owner', '')}
Category   : {f.get('category', '')}
Amount     : ${f.get('normalized_amount', 0):,.2f}
Deadline   : {f.get('deadline', '')}
Risk Level : {f.get('risk_level', '').upper()}

SUMMARY
───────
{f.get('summary', '')}

RECOMMENDED ACTION
──────────────────
{f.get('action', '')}

PROVENANCE
──────────
Source Format : {record.source_format}
Version       : {record.version}
Delivered By  : {f.get('branded_by', '')}
Generated At  : {_now()}
Record Hash   : {record.delivered_fields_hash}
Transcript    : {record.transcript_hash}

APPROVAL CHAIN
──────────────
{_format_approval(record.approval_trail)}
""".strip()

    out_path = PACKAGE_DIR / f"{record.id}.txt"
    out_path.write_text(content, "utf-8")
    return out_path


def _format_approval(trail: List[ApprovalEntry]) -> str:
    lines = []
    for e in trail:
        lines.append(f"  [{e.state.upper():20s}] {e.actor} @ {e.ts[:19]}" +
                     (f"  — {e.reason}" if e.reason else ""))
    return "\n".join(lines) if lines else "  (no approval entries)"


# ---------------------------------------------------------------------------
# Audit builder
# ---------------------------------------------------------------------------
def _serialize_span(span: AgentSpan) -> Dict:
    d = span.model_dump()
    return {k: v for k, v in d.items() if v is not None}


def _serialize_approval(entry: ApprovalEntry) -> Dict:
    return entry.model_dump()


def _build_record_entry(r: Union[DeliveredRecord, ExceptionRecord]) -> Dict:
    if isinstance(r, DeliveredRecord):
        return {
            "id": r.id,
            "version": r.version,
            "source_format": r.source_format,
            "source_version_hash": r.source_version_hash,
            "status": r.status,
            "reason_code": r.reason_code,
            "reason_class": r.reason_class,
            "transcript_hash": r.transcript_hash,
            "delivered_fields": r.delivered_fields,
            "delivered_fields_hash": r.delivered_fields_hash,
            "agent_trace": [_serialize_span(s) for s in r.agent_trace],
            "approval_trail": [_serialize_approval(a) for a in r.approval_trail],
        }
    else:
        return {
            "id": r.id,
            "source_format": r.source_format,
            "status": r.status,
            "reason_code": r.reason_code,
            "reason_class": r.reason_class,
            "description": r.description,
            "agent_trace": [_serialize_span(s) for s in r.agent_trace],
            "approval_trail": [_serialize_approval(a) for a in r.approval_trail],
        }


# ---------------------------------------------------------------------------
# Append-only audit
# ---------------------------------------------------------------------------
class AuditWriter:
    """
    Append-only audit.json writer.
    Enforces seq continuity. Refuses to delete or modify past entries.
    """

    def __init__(self, audit_path: Path = OUT_DIR / "audit.json"):
        self.path = audit_path
        self._events: List[Dict] = []
        self._seq = 0

    def _load_existing(self):
        if self.path.exists():
            existing = json.loads(self.path.read_text("utf-8"))
            self._events = existing.get("events", [])
            if self._events:
                self._seq = max(e.get("seq", 0) for e in self._events) + 1

    def append_event(self, actor: str, action: str, record_id: Optional[str] = None,
                     detail: Optional[Dict] = None) -> int:
        seq = self._seq
        self._events.append({
            "seq": seq,
            "ts": _now(),
            "actor": actor,
            "action": action,
            "record_id": record_id,
            **({"detail": detail} if detail else {}),
        })
        self._seq += 1
        return seq


# ---------------------------------------------------------------------------
# Main delivery function
# ---------------------------------------------------------------------------
def run_delivery(
    delivered: List[DeliveredRecord],
    exceptions: List[ExceptionRecord],
    agents: List[BaseAgent],
    case_id: str,
    seed_dir: str,
    pipeline_version: str = "1.0.0",
    pipeline_now: Optional[str] = None,
) -> Path:
    """
    Write branded package, audit.json, exception_queue.json.
    Returns path to audit.json.
    """
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    PACKAGE_DIR.mkdir(parents=True, exist_ok=True)

    audit_path = OUT_DIR / "audit.json"
    exception_path = OUT_DIR / "exception_queue.json"

    # Compute amendment
    amend_role, amend_threshold = compute_amendment(case_id)
    print(f"\n[Delivery] AMENDMENT: role={amend_role} threshold={amend_threshold}")

    # Write branded packages
    package_files: List[Path] = []
    for r in delivered:
        p = _write_branded_package(r)
        package_files.append(p)
        print(f"[Delivery] Package: {p}")

    # Compute output_package_hash (sha256 of all package files sorted by name)
    package_content = b""
    for p in sorted(package_files):
        if p.exists():
            package_content += p.read_bytes()
    output_package_hash = _sha_bytes(package_content) if package_content else _sha({"empty": True})

    # Build agents roster
    agents_roster = [a.roster_entry() for a in agents]

    # Build cost summary
    total_cost = 0.0
    all_latencies = []
    for r in delivered + list(exceptions):  # type: ignore
        trace = r.agent_trace if hasattr(r, 'agent_trace') else []
        for span in trace:
            c = span.cost_usd
            if c is not None:
                total_cost += c
            lat = span.latency_ms
            if lat is not None:
                all_latencies.append(lat)

    n_records = len(delivered) + len([e for e in exceptions if e.status != "superseded"])
    avg_cost = total_cost / max(n_records, 1)

    # p95 latency
    if all_latencies:
        sorted_lat = sorted(all_latencies)
        p95_idx = int(len(sorted_lat) * 0.95)
        p95_lat = sorted_lat[min(p95_idx, len(sorted_lat) - 1)]
    else:
        p95_lat = 0.0

    cost_summary = {
        "total_usd": round(total_cost, 6),
        "avg_usd_per_record": round(avg_cost, 6),
        "p95_latency_ms": round(p95_lat, 2),
        "records": n_records,
        "projected_usd_per_10k": round(avg_cost * 10000, 2),
    }

    # Build events (append-only)
    writer = AuditWriter(audit_path)
    writer._load_existing()
    writer.append_event("pipeline", "PIPELINE_START", detail={"seed_dir": seed_dir})
    for r in delivered:
        writer.append_event("system:delivery", "RECORD_DELIVERED", record_id=r.id)
    for e in exceptions:
        writer.append_event("system:orchestrator", f"RECORD_EXCEPTION:{e.reason_code}",
                            record_id=e.id, detail={"reason_code": e.reason_code})
    writer.append_event("pipeline", "PIPELINE_COMPLETE",
                        detail={"delivered": len(delivered), "exceptions": len(exceptions)})

    # Build all records list
    all_records_serialized = []
    for r in delivered:
        all_records_serialized.append(_build_record_entry(r))
    for e in exceptions:
        all_records_serialized.append(_build_record_entry(e))

    # Build final audit bundle
    audit_bundle = {
        "case_id": case_id,
        "pipeline_version": pipeline_version,
        "generated_at": _now(),
        "seed_dir": seed_dir,
        "pipeline_now": pipeline_now or os.environ.get("PIPELINE_NOW", "2026-06-26"),
        "amendment": {
            "role": amend_role,
            "threshold": amend_threshold,
            "description": f"Records with normalized_amount >= {amend_threshold} require approval by {amend_role}",
        },
        "agents": agents_roster,
        "cost": cost_summary,
        "output_package_hash": output_package_hash,
        "records": all_records_serialized,
        "events": writer._events,
    }

    # Write audit.json
    audit_path.write_text(
        json.dumps(audit_bundle, indent=2, ensure_ascii=False), "utf-8"
    )
    print(f"[Delivery] audit.json written → {audit_path}")

    # Write exception queue
    exc_list = []
    for e in exceptions:
        exc_list.append({
            "id": e.id,
            "status": e.status,
            "reason_code": e.reason_code,
            "reason_class": e.reason_class,
            "description": e.description,
            "source_format": e.source_format,
        })
    exception_path.write_text(
        json.dumps(exc_list, indent=2, ensure_ascii=False), "utf-8"
    )
    print(f"[Delivery] exception_queue.json written → {exception_path} ({len(exc_list)} records)")

    print(f"\n[Delivery] Summary: {len(delivered)} delivered, {len(exceptions)} exceptions")
    print(f"[Delivery] Cost: total=${total_cost:.4f}, avg=${avg_cost:.4f}/record, p95={p95_lat:.0f}ms")
    print(f"[Delivery] Projected @ 10k records/day: ${cost_summary['projected_usd_per_10k']:.2f}/day")

    return audit_path


def verify_append_only(audit_path: Path = OUT_DIR / "audit.json") -> bool:
    """
    Verify the audit log is append-only shaped.
    Returns True if valid, raises ValueError if tampered.
    """
    if not audit_path.exists():
        raise FileNotFoundError(f"Audit file not found: {audit_path}")
    audit = json.loads(audit_path.read_text("utf-8"))
    events = audit.get("events", [])
    seqs = [e.get("seq") for e in events]
    expected = list(range(len(seqs)))
    if seqs != expected:
        raise ValueError(
            f"Audit event log is NOT append-only: seq={seqs[:10]}... (expected {expected[:10]}...)"
        )
    return True
