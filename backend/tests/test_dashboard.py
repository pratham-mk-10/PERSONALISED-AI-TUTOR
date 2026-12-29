"""Tests for the student dashboard queries. Uses the project database with a
throwaway student id; all rows written are deleted by the fixture."""
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from database.connection import get_connection  # noqa: E402
from database import progress_queries as pq  # noqa: E402
from database.models import log_student_behavior  # noqa: E402


@pytest.fixture
def student():
    sid = f"test_dash_{uuid.uuid4().hex[:8]}"
    yield sid
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM student_behavior_events WHERE student_id = %s;", (sid,))
        cur.execute("DELETE FROM descriptive_attempts WHERE student_id = %s;", (sid,))
        cur.execute("DELETE FROM student_topics WHERE student_id = %s;", (sid,))
        conn.commit()
    finally:
        conn.close()


def test_empty_student_gets_empty_dashboard(student):
    data = pq.get_student_dashboard(student)
    assert data["summary"]["answers"] == 0
    assert data["summary"]["accuracy"] is None
    assert data["topics"] == []
    assert data["daily"] == []


def test_mcq_and_descriptive_are_summarised(student):
    topic = "test_topic_dash"
    log_student_behavior(student_id=student, topic=topic, selected_option="A", correct_option="B",
                         is_correct=False, misconception_tag="real_virtual_confusion")
    log_student_behavior(student_id=student, topic=topic, selected_option="B", correct_option="B",
                         is_correct=True, misconception_tag=None)
    log_student_behavior(student_id=student, topic=topic, selected_option="A", correct_option="B",
                         is_correct=False, misconception_tag="real_virtual_confusion")
    pq.log_descriptive_attempt(student_id=student, topic=topic, question_id=None,
                               scores={"understanding": 6, "completeness": 5, "keywords": 4},
                               weighted_score=5.7, misconception_tag="real_virtual_confusion")

    data = pq.get_student_dashboard(student)
    s = data["summary"]
    assert s["answers"] == 3
    assert s["accuracy"] == pytest.approx(33.3, abs=0.1)
    assert s["descriptive_attempts"] == 1
    assert s["avg_descriptive_score"] == pytest.approx(5.7)

    row = next(t for t in data["topics"] if t["topic"] == topic)
    assert row["answers"] == 3 and row["correct"] == 1

    top = data["top_misconceptions"]
    assert top[0]["tag"] == "real_virtual_confusion"
    assert top[0]["count"] == 2
    assert top[0]["title"]  # resolved from the catalogue

    assert data["daily"] and data["daily"][-1]["answers"] == 3
    assert data["recent_descriptive"][0]["weighted_score"] == pytest.approx(5.7)
