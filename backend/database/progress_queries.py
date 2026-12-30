"""Read-side queries for the student dashboard, and storage of descriptive scores.

MCQ answers already live in `student_behavior_events` (one row per answer, with
topic, correctness and misconception tag). Descriptive scores were not stored
before, so `descriptive_attempts` records them each time an answer is graded.
"""

from datetime import date
from typing import Any

try:
    from database.connection import get_connection
    from database.models import ensure_behavior_table, ensure_student_topics_table
    from database.misconception_catalog import get_misconception_metadata
except ImportError:  # pragma: no cover - when imported as backend.<pkg>
    from backend.database.connection import get_connection
    from backend.database.models import ensure_behavior_table, ensure_student_topics_table
    from backend.database.misconception_catalog import get_misconception_metadata

_READY = False
DAILY_WINDOW_DAYS = 60
TOP_MISCONCEPTIONS = 8
RECENT_DESCRIPTIVE = 10


def ensure_tables() -> None:
    global _READY
    if _READY:
        return
    # A new student can open progress before starting their first lesson.
    ensure_behavior_table()
    ensure_student_topics_table()
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS descriptive_attempts (
                id BIGSERIAL PRIMARY KEY,
                student_id TEXT NOT NULL,
                topic TEXT,
                question_id INTEGER,
                understanding INTEGER,
                completeness INTEGER,
                keywords INTEGER,
                weighted_score DOUBLE PRECISION,
                misconception_tag TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        conn.commit()
    finally:
        conn.close()
    _READY = True


def log_descriptive_attempt(
    *,
    student_id: str,
    topic: str | None,
    question_id: int | None,
    scores: dict[str, Any],
    weighted_score: float,
    misconception_tag: str | None,
) -> None:
    ensure_tables()
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO descriptive_attempts
                (student_id, topic, question_id, understanding, completeness, keywords,
                 weighted_score, misconception_tag)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
            """,
            (
                student_id,
                topic,
                question_id,
                scores.get("understanding"),
                scores.get("completeness"),
                scores.get("keywords"),
                float(weighted_score),
                misconception_tag,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _pct(correct: int, total: int) -> float | None:
    return round(100.0 * correct / total, 1) if total else None


def get_student_dashboard(student_id: str) -> dict[str, Any]:
    ensure_tables()
    conn = get_connection()
    try:
        cur = conn.cursor()

        # MCQ answers per topic
        cur.execute(
            """
            SELECT topic, COUNT(*), SUM(CASE WHEN is_correct THEN 1 ELSE 0 END)
            FROM student_behavior_events
            WHERE student_id = %s AND selected_option <> 'descriptive_response'
            GROUP BY topic;
            """,
            (student_id,),
        )
        mcq_by_topic = {row[0]: (int(row[1]), int(row[2] or 0)) for row in cur.fetchall()}

        # Daily MCQ accuracy for the trend chart
        cur.execute(
            """
            SELECT DATE(created_at), COUNT(*), SUM(CASE WHEN is_correct THEN 1 ELSE 0 END)
            FROM student_behavior_events
            WHERE student_id = %s AND selected_option <> 'descriptive_response'
              AND created_at >= NOW() - (%s || ' days')::interval
            GROUP BY DATE(created_at)
            ORDER BY DATE(created_at);
            """,
            (student_id, str(DAILY_WINDOW_DAYS)),
        )
        daily = [
            {"date": d.isoformat() if isinstance(d, date) else str(d),
             "answers": int(n), "correct": int(c or 0), "accuracy": _pct(int(c or 0), int(n))}
            for d, n, c in cur.fetchall()
        ]

        # Most frequent misconceptions across all wrong answers
        cur.execute(
            """
            SELECT misconception_tag, COUNT(*)
            FROM student_behavior_events
            WHERE student_id = %s AND is_correct = FALSE
              AND misconception_tag IS NOT NULL
              AND misconception_tag NOT IN ('UNKNOWN_MISCONCEPTION', 'UNSCORED')
            GROUP BY misconception_tag
            ORDER BY COUNT(*) DESC
            LIMIT %s;
            """,
            (student_id, TOP_MISCONCEPTIONS),
        )
        top_misconceptions = []
        for tag, count in cur.fetchall():
            meta = get_misconception_metadata(tag) or {}
            top_misconceptions.append({"tag": tag, "title": meta.get("title") or tag, "count": int(count)})

        # Descriptive scores per topic
        cur.execute(
            """
            SELECT topic, COUNT(*), AVG(weighted_score)
            FROM descriptive_attempts
            WHERE student_id = %s
            GROUP BY topic;
            """,
            (student_id,),
        )
        descriptive_by_topic = {row[0]: (int(row[1]), float(row[2]) if row[2] is not None else None)
                                for row in cur.fetchall()}

        cur.execute(
            """
            SELECT topic, weighted_score, misconception_tag, created_at
            FROM descriptive_attempts
            WHERE student_id = %s
            ORDER BY created_at DESC
            LIMIT %s;
            """,
            (student_id, RECENT_DESCRIPTIVE),
        )
        recent_descriptive = [
            {"topic": t, "weighted_score": round(float(s), 2) if s is not None else None,
             "tag": tag, "created_at": ts.isoformat() if ts else None}
            for t, s, tag, ts in cur.fetchall()
        ]

        # Topic status (in progress / completed) from the existing progress table
        cur.execute("SELECT topic_id, status FROM student_topics WHERE student_id = %s;", (student_id,))
        status = {row[0]: row[1] for row in cur.fetchall()}
    finally:
        conn.close()

    topic_names = set(mcq_by_topic) | set(descriptive_by_topic) | set(status)
    topics = []
    for name in sorted(topic_names, key=lambda x: str(x or "")):
        answers, correct = mcq_by_topic.get(name, (0, 0))
        d_count, d_avg = descriptive_by_topic.get(name, (0, None))
        topics.append({
            "topic": name,
            "answers": answers,
            "correct": correct,
            "accuracy": _pct(correct, answers),
            "descriptive_attempts": d_count,
            "avg_descriptive_score": round(d_avg, 2) if d_avg is not None else None,
            "status": status.get(name),
        })

    total_answers = sum(v[0] for v in mcq_by_topic.values())
    total_correct = sum(v[1] for v in mcq_by_topic.values())
    all_scores = [s for _, s in descriptive_by_topic.values() if s is not None]
    total_descriptive = sum(c for c, _ in descriptive_by_topic.values())

    return {
        "student_id": student_id,
        "summary": {
            "answers": total_answers,
            "accuracy": _pct(total_correct, total_answers),
            "topics_started": len(topic_names),
            "topics_completed": sum(1 for s in status.values() if s == "completed"),
            "descriptive_attempts": total_descriptive,
            "avg_descriptive_score": round(sum(all_scores) / len(all_scores), 2) if all_scores else None,
        },
        "topics": topics,
        "daily": daily,
        "top_misconceptions": top_misconceptions,
        "recent_descriptive": recent_descriptive,
    }
