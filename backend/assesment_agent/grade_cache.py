"""Cache of LLM grading results.

The same answer to the same question always gets the same grade. The key
covers everything that can change a grade (question, rubric, normalised
answer, allowed tags with their descriptions, severity table and prompt
version), so editing any of them produces a new key rather than a stale
result. Cache errors never block grading: a failed read or write just means
the LLM is called.
"""

import hashlib
import json
import logging
from typing import Any

try:
    from database.connection import get_connection
except ImportError:  # pragma: no cover - when imported as backend.<pkg>
    from backend.database.connection import get_connection

log = logging.getLogger(__name__)

_READY = False


def ensure_table() -> None:
    global _READY
    if _READY:
        return
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS grade_cache (
                cache_key TEXT PRIMARY KEY,
                result JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        conn.commit()
    finally:
        conn.close()
    _READY = True


def make_key(
    *,
    version: str,
    question_text: str,
    rubric_items: list[str],
    allowed_tags: list[str],
    severity_map: dict[str, str],
    answer: str,
) -> str:
    normalised_answer = " ".join(str(answer).lower().split())
    payload = {
        "version": version,
        "question": question_text,
        "rubric": list(rubric_items or []),
        "allowed_tags": list(allowed_tags or []),
        "severity": sorted(severity_map.items()),
        "answer": normalised_answer,
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def get(key: str) -> dict[str, Any] | None:
    try:
        ensure_table()
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT result FROM grade_cache WHERE cache_key = %s;", (key,))
            row = cur.fetchone()
            return row[0] if row else None
        finally:
            conn.close()
    except Exception as exc:
        log.warning("grade cache read failed: %s", exc)
        return None


def put(key: str, result: dict[str, Any]) -> None:
    try:
        ensure_table()
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO grade_cache (cache_key, result)
                VALUES (%s, %s::jsonb)
                ON CONFLICT (cache_key) DO NOTHING;
                """,
                (key, json.dumps(result, ensure_ascii=False)),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        log.warning("grade cache write failed: %s", exc)
