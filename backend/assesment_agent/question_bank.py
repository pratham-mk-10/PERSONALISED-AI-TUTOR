"""Question bank with server-side tracking of what each student has already seen.

Every MCQ the student is shown is stored in the `questions` table (with its
options) and recorded in `served_questions`. A request for new questions first
returns questions this student has not seen yet; only when the bank runs out
does it call the LLM, and the generated questions are stored so they can be
served later. This replaces the old client-side `sessionStorage` history,
which the backend never read.

Each request uses one database connection and a few batched statements, because
every round trip to the database is slow when it is remote.
"""

import json
import logging
import random
from typing import Any, Callable

from psycopg2.extras import execute_values

try:
    from database.connection import get_connection
    from database.misconception_catalog import topic_key_for
except ImportError:  # pragma: no cover - when imported as backend.<pkg>
    from backend.database.connection import get_connection
    from backend.database.misconception_catalog import topic_key_for

log = logging.getLogger(__name__)

_SCHEMA_READY = False
MAX_GENERATION_ATTEMPTS = 2

# Keys stored in their own columns; everything else goes into `extra`.
_CORE_KEYS = {"id", "question_text", "options", "correct", "topic", "difficulty", "type"}


def ensure_schema() -> None:
    """Create the tracking table and the JSON column used for extra fields.

    The `questions` table itself is created by database/seed_db.py. This only
    adds what the bank needs on top of it, so it is safe to run repeatedly.
    """
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS served_questions (
                student_id TEXT NOT NULL,
                question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                topic TEXT,
                served_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (student_id, question_id)
            );
            """
        )
        cur.execute("ALTER TABLE questions ADD COLUMN IF NOT EXISTS extra JSONB NOT NULL DEFAULT '{}'::jsonb;")
        conn.commit()
    finally:
        conn.close()
    _SCHEMA_READY = True


def _row_to_question(row) -> dict[str, Any]:
    qid, text, correct, options, topic, difficulty, extra = row
    question = {
        "id": qid,
        "question_text": text,
        "options": list(options or []),
        "correct": correct,
        "topic": topic,
        "difficulty": difficulty,
        "type": "mcq",
    }
    if isinstance(extra, dict):
        for key, value in extra.items():
            question.setdefault(key, value)
    return question


def _fetch_unseen(cur, student_id: str, topic_key: str, limit: int, exclude: set[int]) -> list[dict[str, Any]]:
    cur.execute(
        """
        SELECT q.id, q.question_text, q.correct_index,
               ARRAY_AGG(o.option_text ORDER BY o.option_index),
               q.topic, q.difficulty, q.extra
        FROM questions q
        JOIN options o ON o.question_id = q.id
        WHERE q.topic = %s
          AND NOT EXISTS (
              SELECT 1 FROM served_questions s
              WHERE s.student_id = %s AND s.question_id = q.id
          )
          AND NOT (q.id = ANY(%s))
        GROUP BY q.id
        ORDER BY RANDOM()
        LIMIT %s;
        """,
        (topic_key, student_id, list(exclude) or [-1], limit),
    )
    return [_row_to_question(r) for r in cur.fetchall()]


def _seen_ids(cur, student_id: str, topic_key: str) -> set[int]:
    cur.execute(
        "SELECT question_id FROM served_questions WHERE student_id = %s AND topic = %s;",
        (student_id, topic_key),
    )
    return {r[0] for r in cur.fetchall()}


def _store_questions(cur, questions: list[dict[str, Any]], topic_key: str, difficulty: str | None) -> list[dict[str, Any]]:
    """Insert generated questions and return them with their database ids.

    Question text is unique, so a question already in the bank keeps its id.
    Uses three statements in total, regardless of how many questions there are.
    """
    valid = []
    for q in questions:
        text = str(q.get("question_text") or "").strip()
        options = q.get("options") or []
        correct = q.get("correct")
        if text and isinstance(correct, int) and 0 <= correct < len(options):
            valid.append((text, q, options, correct))
    if not valid:
        return []

    execute_values(
        cur,
        """
        INSERT INTO questions (question_text, correct_index, topic, difficulty, extra)
        VALUES %s
        ON CONFLICT (question_text) DO NOTHING;
        """,
        [
            (text, correct, topic_key, difficulty, json.dumps({k: v for k, v in q.items() if k not in _CORE_KEYS}))
            for text, q, _options, correct in valid
        ],
        template="(%s, %s, %s, %s, %s::jsonb)",
    )
    texts = [text for text, *_ in valid]
    cur.execute("SELECT id, question_text FROM questions WHERE question_text = ANY(%s);", (texts,))
    ids = {text: qid for qid, text in cur.fetchall()}

    option_rows = []
    for text, _q, options, _correct in valid:
        qid = ids.get(text)
        if qid is None:
            continue
        option_rows.extend((qid, idx, str(opt)) for idx, opt in enumerate(options))
    if option_rows:
        execute_values(
            cur,
            """
            INSERT INTO options (question_id, option_index, option_text)
            VALUES %s
            ON CONFLICT (question_id, option_index) DO NOTHING;
            """,
            option_rows,
        )

    stored = []
    for text, q, _options, _correct in valid:
        qid = ids.get(text)
        if qid is not None:
            stored.append({**q, "id": qid, "topic": topic_key, "difficulty": difficulty or q.get("difficulty")})
    return stored


def _mark_served(cur, student_id: str, topic_key: str, question_ids: list[int]) -> None:
    if question_ids:
        execute_values(
            cur,
            """
            INSERT INTO served_questions (student_id, question_id, topic)
            VALUES %s
            ON CONFLICT (student_id, question_id) DO NOTHING;
            """,
            [(student_id, qid, topic_key) for qid in question_ids],
        )


def _as_mcq(q: dict[str, Any]) -> dict[str, Any]:
    question = {k: v for k, v in q.items() if k != "type"}
    question["type"] = "mcq"
    return question


def next_questions(
    *,
    student_id: str,
    topic: str | None,
    difficulty: str | None,
    count: int,
    generate: Callable[[int], list[dict[str, Any]]],
    extra_exclude: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Return `count` questions this student has not seen before.

    Unseen questions from the bank are used first. If there are not enough,
    `generate(n)` is called for the shortfall, the results are stored, and the
    ones this student has not seen are added. If the database is unreachable,
    the generated questions are returned without tracking, so the quiz still
    works.
    """
    topic_key = topic_key_for(topic or "")
    count = max(1, int(count))
    exclude = set(extra_exclude or set())

    try:
        ensure_schema()
        conn = get_connection()
        try:
            cur = conn.cursor()
            bank = _fetch_unseen(cur, student_id, topic_key, count, exclude)
            seen = _seen_ids(cur, student_id, topic_key)
            # The model sometimes returns only questions already in the bank,
            # so try a second generation before giving up on the shortfall.
            for _attempt in range(MAX_GENERATION_ATTEMPTS):
                shortfall = count - len(bank)
                if shortfall <= 0:
                    break
                generated = generate(min(max(shortfall, 2), 8)) or []
                stored = _store_questions(cur, generated, topic_key, difficulty)
                taken = {q["id"] for q in bank} | exclude | seen
                for q in stored:
                    if len(bank) >= count:
                        break
                    if q["id"] in taken:
                        continue
                    bank.append(_as_mcq(q))
                    taken.add(q["id"])
            chosen = bank[:count]
            _mark_served(cur, student_id, topic_key, [q["id"] for q in chosen])
            conn.commit()
            return chosen
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    except Exception as exc:  # database unavailable: serve generated questions untracked
        log.warning("question bank unavailable (%s); serving generated questions without tracking", exc)
        generated = generate(count) or []
        random.shuffle(generated)
        return generated[:count]
