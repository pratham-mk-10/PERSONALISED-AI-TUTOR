"""Offline tests for the descriptive grader: no API calls, no database.

The model is replaced with a stub and the grade cache with an in-memory dict.
Run from the repo root:  python -m pytest backend/tests/test_grader.py -q
"""
import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from assesment_agent import descriptive_evaluator as de  # noqa: E402
from assesment_agent import grade_cache  # noqa: E402

QUESTION = "Why does a concave mirror form a real image but a convex mirror forms a virtual one?"
RUBRIC = ["Concave mirrors converge light.", "Real images are where rays intersect."]
KEYWORDS = ["concave", "convex", "real", "virtual", "converge", "diverge", "mirror", "ray"]
ALLOWED = ["concave_convex_confusion", "real_virtual_confusion", "convex_real_image_myth", "general_concept_gap"]
ANSWER = "A concave mirror converges parallel light so the rays actually meet, which makes a real image."


class StubLLM:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []
        self.prompts = []

    def __call__(self, *, system_instruction, user_prompt, temperature, json_mode):
        self.calls.append(temperature)
        self.prompts.append(user_prompt)
        return json.dumps(self.payload)


@pytest.fixture
def memory_cache(monkeypatch):
    store = {}
    monkeypatch.setattr(grade_cache, "get", lambda key: store.get(key))
    monkeypatch.setattr(grade_cache, "put", lambda key, result: store.__setitem__(key, result))
    return store


def _payload(tag, und=9):
    return {
        "reasoning_trace": ["step"],
        "contradicted_span": None,
        "misconception_tag": tag,
        "scores": {"understanding": und, "completeness": und, "keywords": und},
        "feedback": "ok",
    }


def _grade(answer=ANSWER):
    ev = de.DescriptiveEvaluator()
    return ev.evaluate_answer("s1", 1, QUESTION, answer, RUBRIC, ALLOWED, KEYWORDS)


def test_same_answer_is_graded_once(monkeypatch, memory_cache):
    stub = StubLLM(_payload(None))
    monkeypatch.setattr(de, "call_llm", stub)
    first = _grade()
    second = _grade()
    assert first == second
    assert len(stub.calls) == 1, "the second identical answer should come from the cache"


def test_whitespace_and_case_do_not_change_the_cache_key(monkeypatch, memory_cache):
    stub = StubLLM(_payload(None))
    monkeypatch.setattr(de, "call_llm", stub)
    _grade(ANSWER)
    _grade("  " + ANSWER.upper().replace(" ", "   ") + " ")
    assert len(stub.calls) == 1


def test_invented_tag_is_mapped_to_a_valid_one(monkeypatch, memory_cache):
    stub = StubLLM(_payload("concave_always_virtual", und=3))
    monkeypatch.setattr(de, "call_llm", stub)
    out = _grade()
    assert out["misconception_tag"] in set(ALLOWED) | {"NOVEL_UNTAGGED_ERROR"}
    assert out["misconception_tag"] == "general_concept_gap"


def test_valid_tag_is_kept_and_case_normalised(monkeypatch, memory_cache):
    stub = StubLLM(_payload("CONCAVE_CONVEX_CONFUSION", und=2))
    monkeypatch.setattr(de, "call_llm", stub)
    out = _grade()
    assert out["misconception_tag"] == "concave_convex_confusion"


def test_prompt_includes_tag_descriptions(monkeypatch, memory_cache):
    stub = StubLLM(_payload(None))
    monkeypatch.setattr(de, "call_llm", stub)
    _grade()
    prompt = stub.prompts[0]
    assert "- concave_convex_confusion:" in prompt
    assert de.TAG_HINTS["concave_convex_confusion"][:20] in prompt


def test_severity_cap_applies_to_catalogue_tag(monkeypatch, memory_cache):
    stub = StubLLM(_payload("concave_convex_confusion", und=9))
    monkeypatch.setattr(de, "call_llm", stub)
    out = _grade()
    assert out["scores"]["understanding"] <= 2.5


def test_cache_key_changes_when_rubric_changes():
    base = dict(version="v", question_text=QUESTION, allowed_tags=ALLOWED,
                severity_map=de.SEVERITY_MAP, answer=ANSWER)
    k1 = grade_cache.make_key(rubric_items=RUBRIC, **base)
    k2 = grade_cache.make_key(rubric_items=RUBRIC + ["extra point"], **base)
    assert k1 != k2


def test_gate_failure_never_calls_the_model(monkeypatch, memory_cache):
    stub = StubLLM(_payload(None))
    monkeypatch.setattr(de, "call_llm", stub)
    out = _grade("No idea.")
    assert out["scores"]["understanding"] == 0
    assert stub.calls == []
