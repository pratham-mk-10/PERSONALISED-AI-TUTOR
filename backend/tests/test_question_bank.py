"""Tests for server-side question tracking (assesment_agent/question_bank.py).

These use the project database. Every row they create is marked with
extra._test = true and removed again by the fixture, so real questions are
not touched. Run from the repo root:  python -m pytest backend/tests -q
"""
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from assesment_agent import question_bank as qb  # noqa: E402
from database.connection import get_connection  # noqa: E402

TOPIC = "Laws of Reflection"


def _make_questions(tag: str, n: int) -> list[dict]:
    return [
        {
            "type": "mcq",
            "question_text": f"[{tag}] test question {i} {uuid.uuid4().hex}",
            "options": [f"opt {i}a", f"opt {i}b", f"opt {i}c", f"opt {i}d"],
            "correct": i % 4,
            "misconception_map": {"0": "reflection_not_equal"},
            "explanation": "test",
            "_test": True,
        }
        for i in range(n)
    ]


@pytest.fixture
def student():
    sid = f"test_student_{uuid.uuid4().hex[:8]}"
    yield sid
    _cleanup(sid)


def _cleanup(student_id: str) -> None:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM served_questions WHERE student_id = %s;", (student_id,))
        cur.execute("DELETE FROM questions WHERE extra->>'_test' = 'true';")
        conn.commit()
    finally:
        conn.close()


def test_first_request_returns_generated_questions(student, monkeypatch):
    calls = []

    def generate(n):
        calls.append(n)
        return _make_questions("first", 5)

    # Give this test a topic key with no stored questions. The real bank already
    # holds questions for "Laws of Reflection" and "general" (unknown topics map to
    # "general"), so either would be served from the bank and never generate.
    empty_key = f"qa_empty_topic_{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(qb, "topic_key_for", lambda _topic: empty_key)
    qs = qb.next_questions(student_id=student, topic=TOPIC, difficulty="easy", count=3, generate=generate)
    assert len(qs) == 3
    assert all(isinstance(q["id"], int) for q in qs)
    assert all(len(q["options"]) == 4 for q in qs)
    assert calls, "first request should generate because the bank is empty"


def test_repeated_requests_never_repeat_a_question(student):
    seen = set()
    for _ in range(3):
        qs = qb.next_questions(
            student_id=student, topic=TOPIC, difficulty="easy", count=2,
            generate=lambda n: _make_questions("rep", 5),
        )
        ids = [q["id"] for q in qs]
        assert len(ids) == 2
        assert not (set(ids) & seen), "a question was shown twice to the same student"
        seen |= set(ids)


def test_bank_is_served_before_generating(student):
    _ = qb.next_questions(student_id=student, topic=TOPIC, difficulty="easy", count=2,
                          generate=lambda n: _make_questions("bank", 5))
    calls = []

    def generate(n):
        calls.append(n)
        return []

    qs = qb.next_questions(student_id=student, topic=TOPIC, difficulty="easy", count=2, generate=generate)
    assert len(qs) == 2
    assert calls == [], "stored unseen questions should be used without calling the LLM"


def test_asked_ids_are_excluded(student):
    first = qb.next_questions(student_id=student, topic=TOPIC, difficulty="easy", count=3,
                              generate=lambda n: _make_questions("ask", 6))
    other = qb.next_questions(student_id=f"{student}_other", topic=TOPIC, difficulty="easy", count=3,
                              generate=lambda n: [])
    asked = {q["id"] for q in first}
    fresh = qb.next_questions(student_id=student, topic=TOPIC, difficulty="easy", count=3,
                              generate=lambda n: [], extra_exclude=asked)
    assert not (asked & {q["id"] for q in fresh})
    assert other is not None
    _cleanup(f"{student}_other")


def test_database_failure_still_returns_questions(monkeypatch, student):
    def broken(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(qb, "ensure_schema", broken)
    qs = qb.next_questions(student_id=student, topic=TOPIC, difficulty="easy", count=2,
                           generate=lambda n: _make_questions("fallback", 3))
    assert len(qs) == 2
