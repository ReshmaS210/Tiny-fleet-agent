"""
pipeline/db.py — SQLite persistence layer.
Stores raw records and pipeline state. No in-memory arrays.
"""
from __future__ import annotations
import hashlib, json, sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional


DB_PATH = Path("db/pipeline.db")


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def init_db(db_path: Path = DB_PATH):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS raw_records (
            id TEXT NOT NULL,
            source_format TEXT NOT NULL,
            source_hash TEXT NOT NULL,
            version INTEGER DEFAULT 1,
            data_json TEXT NOT NULL,
            ingested_at TEXT NOT NULL,
            PRIMARY KEY (id, source_format, source_hash)
        );
        CREATE TABLE IF NOT EXISTS pipeline_state (
            id TEXT NOT NULL,
            source_hash TEXT NOT NULL,
            stage TEXT NOT NULL,
            status TEXT NOT NULL,
            reason_code TEXT,
            result_json TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (id, source_hash)
        );
    """)
    conn.commit()
    conn.close()


def upsert_raw_record(
    id: str,
    source_format: str,
    source_hash: str,
    version: int,
    data: Dict[str, Any],
    ingested_at: str,
    db_path: Path = DB_PATH,
):
    conn = sqlite3.connect(str(db_path))
    c = conn.cursor()
    c.execute(
        """INSERT OR REPLACE INTO raw_records
           (id, source_format, source_hash, version, data_json, ingested_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (id, source_format, source_hash, version, json.dumps(data, ensure_ascii=False), ingested_at),
    )
    conn.commit()
    conn.close()


def get_all_raw_records(db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM raw_records ORDER BY id, version").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_pipeline_state(id: str, source_hash: str, db_path: Path = DB_PATH) -> Optional[Dict]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT * FROM pipeline_state WHERE id=? AND source_hash=?", (id, source_hash)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def set_pipeline_state(
    id: str,
    source_hash: str,
    stage: str,
    status: str,
    reason_code: Optional[str],
    result: Optional[Dict],
    updated_at: str,
    db_path: Path = DB_PATH,
):
    conn = sqlite3.connect(str(db_path))
    c = conn.cursor()
    c.execute(
        """INSERT OR REPLACE INTO pipeline_state
           (id, source_hash, stage, status, reason_code, result_json, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (id, source_hash, stage, status, reason_code,
         json.dumps(result, ensure_ascii=False) if result else None, updated_at),
    )
    conn.commit()
    conn.close()
