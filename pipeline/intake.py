"""
pipeline/intake.py — Stage 1: Parse seed records from all source formats.

Parses:
  - feed.json (JSON array)
  - inbox/*.eml (plain-text email, key: value format)
  - inbox/*.pdf (PDF, text extracted with pypdf)

Persists each record to SQLite. Does NOT filter or validate — that is Stage 2.
Detects SUPERSEDED_VERSION here: same id appearing twice → mark older as superseded.
"""
from __future__ import annotations
import email, email.policy, hashlib, json, re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pypdf

from contracts.record import RawRecord
from pipeline.db import init_db, upsert_raw_record, get_all_raw_records, DB_PATH


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _sha_str(s: str) -> str:
    return _sha_bytes(s.encode("utf-8"))


# ---------------------------------------------------------------------------
# Feed.json parser
# ---------------------------------------------------------------------------
def _parse_feed(feed_path: Path) -> List[Tuple[Dict[str, Any], str]]:
    """Returns list of (raw_dict, source_hash)."""
    raw_bytes = feed_path.read_bytes()
    source_hash = _sha_bytes(raw_bytes)
    records = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(records, list):
        raise ValueError(f"feed.json must be a JSON array, got {type(records)}")
    return [(rec, source_hash) for rec in records]


# ---------------------------------------------------------------------------
# .eml parser
# ---------------------------------------------------------------------------
def _parse_eml(eml_path: Path) -> Tuple[Dict[str, Any], str]:
    raw_bytes = eml_path.read_bytes()
    source_hash = _sha_bytes(raw_bytes)
    msg = email.message_from_bytes(raw_bytes, policy=email.policy.default)

    # Try to get body
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                body = part.get_content()
                break
    else:
        body = msg.get_content() if hasattr(msg, "get_content") else msg.get_payload(decode=True).decode("utf-8", errors="replace")

    return _parse_key_value(body), source_hash


def _parse_key_value(text: str) -> Dict[str, Any]:
    """Parse 'Key: Value' pairs from plain-text body."""
    record: Dict[str, Any] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if key and value:
            # Normalize key to lowercase
            record[key.lower()] = value
    return record


# ---------------------------------------------------------------------------
# PDF parser
# ---------------------------------------------------------------------------
def _parse_pdf(pdf_path: Path) -> Tuple[Dict[str, Any], str]:
    raw_bytes = pdf_path.read_bytes()
    source_hash = _sha_bytes(raw_bytes)
    reader = pypdf.PdfReader(str(pdf_path))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    return _parse_key_value(text), source_hash


# ---------------------------------------------------------------------------
# Field normalization: handle both Title Case and lowercase keys
# ---------------------------------------------------------------------------
def _normalize_keys(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Lowercase all keys."""
    return {k.lower(): v for k, v in raw.items()}


def _coerce_record(raw: Dict[str, Any], source_format: str) -> Dict[str, Any]:
    """Best-effort coercion of raw dict to expected types."""
    result = {}
    for k, v in raw.items():
        result[k] = v

    # Try to coerce amount/value to float
    for amt_key in ("amount", "value", "fee"):
        if amt_key in result:
            try:
                result[amt_key] = float(result[amt_key]) if result[amt_key] not in (None, "", "null") else None
            except (TypeError, ValueError):
                result[amt_key] = None

    # Try to coerce version to int
    if "version" in result:
        try:
            result["version"] = int(result["version"])
        except (TypeError, ValueError):
            result["version"] = 1

    return result


# ---------------------------------------------------------------------------
# Main intake function
# ---------------------------------------------------------------------------
def run_intake(seed_dir: str = "seed", db_path=DB_PATH) -> List[RawRecord]:
    """
    Parse all records from seed_dir, persist to SQLite, return RawRecord list.
    Handles SUPERSEDED_VERSION detection.
    """
    init_db(db_path)
    seed = Path(seed_dir)
    ingested_at = _now()

    raw_records: List[RawRecord] = []

    # 1. Feed JSON
    feed_path = seed / "feed.json"
    if feed_path.exists():
        for raw_dict, feed_hash in _parse_feed(feed_path):
            raw_dict = _normalize_keys(raw_dict)
            raw_dict = _coerce_record(raw_dict, "feed")
            rid = str(raw_dict.get("id", "")).strip()
            if not rid:
                continue
            ver = int(raw_dict.get("version", 1))
            upsert_raw_record(rid, "feed", feed_hash, ver, raw_dict, ingested_at, db_path)
            raw_records.append(RawRecord(
                id=rid,
                owner=raw_dict.get("owner"),
                deadline=raw_dict.get("deadline"),
                amount=raw_dict.get("amount"),
                category=raw_dict.get("category"),
                version=ver,
                notes=raw_dict.get("notes"),
                source_format="feed",
                source_hash=feed_hash,
                ingested_at=ingested_at,
                raw_fields=raw_dict,
            ))

    # 2. Inbox files (eml + pdf)
    inbox = seed / "inbox"
    if inbox.exists():
        for f in sorted(inbox.iterdir()):
            if f.suffix == ".eml":
                raw_dict, source_hash = _parse_eml(f)
                source_format = "eml"
            elif f.suffix == ".pdf":
                raw_dict, source_hash = _parse_pdf(f)
                source_format = "pdf"
            else:
                continue

            raw_dict = _normalize_keys(raw_dict)
            raw_dict = _coerce_record(raw_dict, source_format)
            rid = str(raw_dict.get("id", "")).strip()
            if not rid:
                continue
            ver = int(raw_dict.get("version", 1))
            upsert_raw_record(rid, source_format, source_hash, ver, raw_dict, ingested_at, db_path)
            raw_records.append(RawRecord(
                id=rid,
                owner=raw_dict.get("owner"),
                deadline=raw_dict.get("deadline"),
                amount=raw_dict.get("amount"),
                category=raw_dict.get("category"),
                version=ver,
                notes=raw_dict.get("notes"),
                source_format=source_format,
                source_hash=source_hash,
                ingested_at=ingested_at,
                raw_fields=raw_dict,
            ))

    print(f"[Intake] Loaded {len(raw_records)} raw records from {seed_dir}")
    return raw_records
