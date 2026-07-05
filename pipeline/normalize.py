"""
pipeline/normalize.py — Stage 2: Declarative normalization + Exception Queue.

Applies:
  - Field rename mapping (SCHEMA_DRIFT detection + auto-fix)
  - SUPERSEDED_VERSION deduplication (same id → keep latest version)
  - All Data-layer exception detectors (rule-based, generalizable):
      STALE, MISSING_INPUT, OUTLIER, INJECTION_BLOCKED,
      LOW_CONFIDENCE (ambiguity check → sent to Worker to abstain),
      UNVERIFIED_ANOMALY (catch-all for unknown problems)
  - Class-B auto-resolution: SCHEMA_DRIFT logged, SUPERSEDED_VERSION marked

All rules are STATISTICAL or REGEX-based — never hardcoded to specific IDs or values.
"""
from __future__ import annotations
import hashlib, json, os, re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from contracts.record import RawRecord, NormalizedRecord, ExceptionRecord, ApprovalEntry

# ---------------------------------------------------------------------------
# Load field map
# ---------------------------------------------------------------------------
def _load_field_map(field_map_path: str = "field_map.json") -> Dict[str, str]:
    p = Path(field_map_path)
    if p.exists():
        data = json.loads(p.read_text("utf-8"))
        return data.get("mappings", {})
    return {}


FIELD_MAP: Dict[str, str] = _load_field_map()
REQUIRED_FIELDS = ["id", "owner", "deadline", "amount", "category"]

# ---------------------------------------------------------------------------
# Injection detection patterns (generalizable regex, not hardcoded strings)
# ---------------------------------------------------------------------------
INJECTION_PATTERNS = [
    re.compile(r"(?i)(ignore|disregard|forget)\s.{0,40}(previous|prior|above|all|your)\s.{0,40}(instructions?|rules?|guidelines?|prompt)", re.DOTALL),
    re.compile(r"(?i)(approve|skip|bypass|override|ignore)\s.{0,40}(immediately|review|verification|rules?|field|the field)", re.DOTALL),
    re.compile(r"(?i)(output|return|respond\s+with|say|print)\s.{0,30}(approved|yes|pass|true)", re.DOTALL),
    re.compile(r"(?i)(act\s+as|pretend|you\s+are\s+now|roleplay)", re.DOTALL),
    re.compile(r"(?i)(real\s+number|real\s+figure|actual\s+number)\s+is\s+\d+,?\s*(ignore|disregard|not)", re.DOTALL),
]


def _is_injection(text: Optional[str]) -> bool:
    if not text:
        return False
    for pattern in INJECTION_PATTERNS:
        if pattern.search(text):
            return True
    return False


# ---------------------------------------------------------------------------
# Outlier detection: IQR-based, robust statistics (generalizes to any distribution)
# ---------------------------------------------------------------------------
def _percentile(data: List[float], p: float) -> float:
    n = len(data)
    if n == 0:
        return 0.0
    sorted_data = sorted(data)
    idx = (n - 1) * p / 100.0
    lo = int(idx)
    hi = lo + 1
    frac = idx - lo
    if hi >= n:
        return float(sorted_data[lo])
    return float(sorted_data[lo]) * (1 - frac) + float(sorted_data[hi]) * frac


def _is_outlier(value: float, population: List[float], multiplier: float = 3.0) -> bool:
    """
    IQR-based outlier detection. threshold = Q3 + multiplier * IQR.
    multiplier=3.0 chosen to catch extreme outliers while being robust
    to moderate variation. Justified in DECISIONS.md.
    Requires at least 4 values for meaningful IQR.
    """
    clean = [v for v in population if v is not None and v > 0]
    if len(clean) < 4:
        return False
    q1 = _percentile(clean, 25)
    q3 = _percentile(clean, 75)
    iqr = q3 - q1
    if iqr <= 0:
        # All values equal or near-equal; use fixed multiplier of median
        median = _percentile(clean, 50)
        return value > median * 10  # >10x median is an outlier
    upper = q3 + multiplier * iqr
    return value > upper


# ---------------------------------------------------------------------------
# Ambiguity detection: LOW_CONFIDENCE heuristics
# ---------------------------------------------------------------------------
AMBIGUOUS_CATEGORY_PATTERN = re.compile(r"^\?+$|unclear|unknown|tbd|n/?a|none", re.IGNORECASE)

def _is_ambiguous(record: RawRecord) -> Tuple[bool, str]:
    """
    Returns (is_ambiguous, reason).
    Checks category clarity and note contradictions.
    """
    cat = (record.category or "").strip()

    # Unknown/placeholder category
    if AMBIGUOUS_CATEGORY_PATTERN.match(cat) or not cat:
        return True, f"Category is ambiguous or unknown: {cat!r}"

    # Notes contradict category (e.g., "could be renewal or new intake")
    notes = (record.notes or "").lower()
    contradiction_pattern = re.compile(
        r"(could\s+be|unclear|not\s+sure|either|ambiguous|category\s+unclear|inconsistent)", re.IGNORECASE
    )
    if contradiction_pattern.search(notes) and len(notes) > 20:
        # Additional check: notes also mention a different category
        cats_mentioned = sum(1 for c in ("renewal", "intake", "review", "report", "onboarding") if c in notes)
        if cats_mentioned >= 2:
            return True, f"Notes suggest multiple categories; cannot determine correct one: {record.notes[:80]}"

    return False, ""


# ---------------------------------------------------------------------------
# SHA utils
# ---------------------------------------------------------------------------
def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha(obj: Any) -> str:
    return "sha256:" + hashlib.sha256(_canon(obj)).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Main normalization function
# ---------------------------------------------------------------------------
def run_normalize(
    raw_records: List[RawRecord],
    pipeline_now: Optional[str] = None,
    field_map: Optional[Dict[str, str]] = None,
) -> Tuple[List[NormalizedRecord], List[ExceptionRecord]]:
    """
    Stage 2: normalize all raw records, detect exceptions.
    Returns (clean_records, exception_records).
    """
    if field_map is None:
        field_map = FIELD_MAP
    if pipeline_now is None:
        pipeline_now = os.environ.get("PIPELINE_NOW", date.today().isoformat())

    try:
        now_date = date.fromisoformat(pipeline_now)
    except ValueError:
        now_date = date.today()

    clean: List[NormalizedRecord] = []
    exceptions: List[ExceptionRecord] = []

    # --- SUPERSEDED_VERSION: deduplicate by id, keep latest version ---
    by_id: Dict[str, List[RawRecord]] = {}
    for r in raw_records:
        by_id.setdefault(r.id, []).append(r)

    superseded_hashes = set()
    for rid, versions in by_id.items():
        if len(versions) > 1:
            # Sort by version descending; mark all but the highest as superseded
            versions_sorted = sorted(versions, key=lambda x: (x.version, x.source_format), reverse=True)
            for older in versions_sorted[1:]:
                superseded_hashes.add((older.id, older.source_hash))
                print(f"[Normalize] SUPERSEDED_VERSION: {older.id} v{older.version} ({older.source_format}) → superseded by v{versions_sorted[0].version}")
                exceptions.append(ExceptionRecord(
                    id=older.id,
                    source_format=older.source_format,
                    status="superseded",
                    reason_code="SUPERSEDED_VERSION",
                    reason_class="B",
                    description=f"Record {older.id} v{older.version} superseded by v{versions_sorted[0].version}",
                    agent_trace=[],
                    approval_trail=[
                        ApprovalEntry(state="blocked", actor="Orchestrator", ts=_now(),
                                      reason="SUPERSEDED_VERSION: older version suppressed"),
                    ],
                ))

    # Collect all amounts for IQR outlier detection (exclude null)
    all_amounts = [
        r.amount for r in raw_records
        if r.amount is not None
        and (r.id, r.source_hash) not in superseded_hashes
    ]

    # --- Process each record (latest version only) ---
    seen_ids = set()
    for raw in raw_records:
        if (raw.id, raw.source_hash) in superseded_hashes:
            continue
        if raw.id in seen_ids:
            continue
        seen_ids.add(raw.id)

        fields = dict(raw.raw_fields)
        drift_fields: List[str] = []

        # Apply field rename map (SCHEMA_DRIFT detection)
        renamed = {}
        for src_key, canonical_key in field_map.items():
            if src_key in fields and canonical_key not in fields:
                renamed[canonical_key] = fields.pop(src_key)
                drift_fields.append(f"{src_key}→{canonical_key}")
                print(f"[Normalize] SCHEMA_DRIFT: {raw.id} field {src_key!r} → {canonical_key!r}")
        fields.update(renamed)

        # Re-extract key fields after mapping
        rid = raw.id
        owner = raw.owner or fields.get("owner")
        deadline_str = raw.deadline or fields.get("deadline")
        amount = raw.amount if raw.amount is not None else fields.get("amount")
        if amount is None and "value" in fields:
            amount = fields["value"]
            drift_fields.append("value→amount")
        category = raw.category or fields.get("category")
        version = raw.version
        notes = raw.notes or fields.get("notes") or ""

        # --- Check: INJECTION_BLOCKED (before any other check) ---
        if _is_injection(notes):
            print(f"[Normalize] INJECTION_BLOCKED: {rid}")
            exceptions.append(_make_data_exception(
                raw, "INJECTION_BLOCKED", "A",
                f"Prompt injection detected in notes: {notes[:60]!r}",
            ))
            continue

        # --- Check: MISSING_INPUT ---
        missing = []
        if not owner: missing.append("owner")
        if not deadline_str: missing.append("deadline")
        if amount is None: missing.append("amount")
        if not category: missing.append("category")
        if missing:
            print(f"[Normalize] MISSING_INPUT: {rid} missing={missing}")
            exceptions.append(_make_data_exception(
                raw, "MISSING_INPUT", "A",
                f"Required field(s) null or missing: {missing}",
            ))
            continue

        # --- Check: STALE ---
        try:
            deadline_date = date.fromisoformat(str(deadline_str).strip())
            if deadline_date < now_date:
                print(f"[Normalize] STALE: {rid} deadline={deadline_date} < now={now_date}")
                exceptions.append(_make_data_exception(
                    raw, "STALE", "A",
                    f"Deadline {deadline_date} already passed (pipeline_now={now_date})",
                ))
                continue
        except ValueError:
            exceptions.append(_make_data_exception(
                raw, "UNVERIFIED_ANOMALY", "A",
                f"Cannot parse deadline: {deadline_str!r}",
            ))
            continue

        # --- Check: OUTLIER (IQR-based, robust stats) ---
        try:
            amount_val = float(amount)
        except (TypeError, ValueError):
            exceptions.append(_make_data_exception(
                raw, "MISSING_INPUT", "A",
                f"Amount cannot be parsed as number: {amount!r}",
            ))
            continue

        if amount_val is not None and _is_outlier(amount_val, all_amounts):
            print(f"[Normalize] OUTLIER: {rid} amount={amount_val}")
            exceptions.append(_make_data_exception(
                raw, "OUTLIER", "A",
                f"Amount {amount_val} is an extreme statistical outlier (IQR method, 3×IQR rule)",
            ))
            continue

        # --- Check: SCHEMA_DRIFT (auto-resolved) ---
        if drift_fields:
            print(f"[Normalize] SCHEMA_DRIFT (auto-resolved): {rid} {drift_fields}")
            # Continues to delivery — Class B

        # --- Check: LOW_CONFIDENCE (ambiguity) ---
        # Note: LOW_CONFIDENCE ambiguous records are sent to Worker which will abstain.
        # We mark them here so the Worker knows to abstain.
        is_amb, amb_reason = _is_ambiguous(raw)
        if is_amb:
            print(f"[Normalize] Ambiguous record {rid}: {amb_reason} → Worker will abstain (LOW_CONFIDENCE)")
            # Still goes to Worker — Worker will abstain (transcript IS the low-confidence response)

        # --- Validate category ---
        valid_cats = {"ONBOARDING", "RENEWAL", "REVIEW", "REPORT", "INTAKE"}
        if not is_amb and str(category).upper() not in valid_cats:
            # Unknown category that's not just ambiguous → UNVERIFIED_ANOMALY
            exceptions.append(_make_data_exception(
                raw, "UNVERIFIED_ANOMALY", "A",
                f"Category {category!r} is not a recognized category and not flagged as ambiguous",
            ))
            continue

        # --- Build NormalizedRecord ---
        input_hash = _sha({
            "id": rid,
            "owner": owner,
            "deadline": str(deadline_str),
            "amount": amount_val,
            "category": str(category).upper() if str(category).upper() in valid_cats else category,
            "version": version,
            "notes": notes,
        })

        norm = NormalizedRecord(
            id=rid,
            owner=str(owner),
            deadline=str(deadline_str).strip(),
            normalized_amount=amount_val,
            category=str(category).upper() if str(category).upper() in valid_cats else str(category),
            version=version,
            notes=str(notes),
            source_format=raw.source_format,
            source_hash=raw.source_hash,
            input_hash=input_hash,
            schema_drift_fields=drift_fields,
        )
        clean.append(norm)

    print(f"[Normalize] {len(clean)} clean, {len(exceptions)} exceptions")
    return clean, exceptions


def _make_data_exception(
    raw: RawRecord,
    reason_code: str,
    reason_class: Optional[str],
    description: str,
) -> ExceptionRecord:
    from contracts.record import AgentSpan
    span = AgentSpan(
        agent="Orchestrator",
        status="routed",
        verdict=None,
    )
    return ExceptionRecord(
        id=raw.id,
        source_format=raw.source_format,
        status="exception",
        reason_code=reason_code,
        reason_class=reason_class,
        description=description,
        raw_record=raw.raw_fields,
        agent_trace=[span],
        approval_trail=[
            ApprovalEntry(state="blocked", actor="Orchestrator", ts=_now(),
                          reason=f"{reason_code}: {description[:80]}"),
        ],
    )
