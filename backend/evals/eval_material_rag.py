"""
Phase 2: Automated Material AI RAG Accuracy Evaluation Harness.

Evaluates MaterialTutorAgent across:
  - Direct fact lookup & multi-page synthesis
  - Counterfactual / custom notes grounding (pretraining leakage test)
  - Out-of-scope refusal precision & recall (and zero-token gate)
  - Multi-material `material_ids` isolation
  - Slide deck grounding & non-fallback rate

Supports:
  --mode live  : Runs real LLM calls via ResilientLLMAdapter / llm_gateway
  --mode mock  : Runs deterministic offline verification of the eval harness
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from common import REPO_ROOT, ensure_paths_and_dotenv, split_parsed_pages

ensure_paths_and_dotenv()

from backend.material_agent.adapter import BaseLLMAdapter, ResilientLLMAdapter  # noqa: E402
from backend.material_agent.cache import SessionMaterialCache  # noqa: E402
from backend.material_agent.service import MaterialTutorAgent  # noqa: E402
from backend.material_agent.vector_store import InMemoryVectorIndex  # noqa: E402
import llm_gateway  # noqa: E402
from llm_gateway import call_llm  # noqa: E402

REFUSAL_PHRASE = "please add the necessary materials so i can help you with this topic."
PAGE_CITE_RE = re.compile(r"\bpages?\s+(\d+)\b", re.IGNORECASE)
FALLBACK_DECK_TITLES = ("(Quick Overview)", "(Comprehensive Breakdown)")


class EvalMockLLMAdapter(BaseLLMAdapter):
    """Context-aware offline mock adapter for verifying the evaluation harness."""

    def generate(
        self,
        system_instruction: str,
        user_prompt: str,
        history: Optional[List[dict]] = None,
    ) -> str:
        if "Slide Deck JSON" in user_prompt:
            mode = "detailed" if "DETAILED" in user_prompt else "quick"
            slides = []
            topics = [
                ("Laws of Reflection", "Angle of incidence equals angle of reflection."),
                ("Spherical Mirrors", "Concave and convex mirror ray tracing and mirror formula."),
                ("Refraction of Light", "Bending of light across media boundaries."),
                ("Snell's Law", "sin i / sin r = constant for a pair of media."),
                ("Spherical Lenses", "Convex converging and concave diverging lenses."),
                ("Power of a Lens", "SI unit is dioptre (D), P = 1/f in metres."),
            ]
            count = 6 if mode == "detailed" else 4
            for i, (title, takeaway) in enumerate(topics[:count], start=1):
                slides.append(
                    {
                        "slide_number": i,
                        "title": title,
                        "subtitle": "Eval Mock Slide",
                        "layout_type": "concept_breakdown",
                        "accent_badge": "Optics",
                        "bullets": [takeaway],
                        "formula": None,
                        "key_takeaway": takeaway,
                        "visual_widget": {"widget_type": "concept_card", "component_key": None, "caption": title},
                        "narration_script": f"This slide explains {title}. {takeaway}",
                        "estimated_duration_sec": 20,
                    }
                )
            return json.dumps(
                {
                    "deck_title": f"Mock Grounded Optics Deck ({mode})",
                    "mode": mode,
                    "source_filename": "Ncert_Light.pdf",
                    "total_slides": count,
                    "estimated_read_time": "3 min",
                    "slides": slides,
                }
            )

        q_match = re.search(r"Student Question:\s*(.+)$", user_prompt, re.DOTALL)
        question = q_match.group(1).strip().lower() if q_match else ""
        context_block = user_prompt.split("Student Question:")[0].lower()

        if any(bad in question for bad in ("heisenberg", "carnot", "fastapi", "bedtime story")):
            return "Please add the necessary materials so I can help you with this topic."

        if "zircon-x" in question and "zircon-x" not in context_block:
            return "Please add the necessary materials so I can help you with this topic."
        if "snell" in question and "snell" not in context_block:
            return "Please add the necessary materials so I can help you with this topic."

        if "zircon-x" in question:
            return "Based on Page 1 of your notes, the fixed effective speed of light in Zircon-X is 1.25 x 10^8 m/s."
        if "lab experiment 7b" in question:
            return "According to Page 1, the focal length is +24.5 cm; upright images use 'U+' and inverted images use 'I-'."
        if "passing threshold" in question:
            return "Page 1 states the passing threshold for the lateral shift quiz is 78%."
        if "luxon" in question or "optical convention override" in question:
            return "Page 2 states the unit 'luxon' (Lx) replaces dioptre, where 1 Lx equals 0.5 m^-1."
        if "laws of reflection" in question:
            return "On Page 2, the angle of incidence equals the angle of reflection, and the incident ray, normal, and reflected ray lie in the same plane."
        if "snell" in question:
            return "Page 15 defines Snell's law: the ratio of sine of incidence to sine of refraction is a constant (refractive index) for 0 < i < 90."
        if "optical density" in question:
            return "Page 16 explains optical density is not the same as mass density; light slows down and bends towards the normal in a denser medium."
        if "dioptre" in question or "si unit of power" in question:
            return "Page 25 defines dioptre (D) as the SI unit of lens power; positive for convex and negative for concave lenses."
        if "speed of light in vacuum" in question:
            return "Page 26 states the speed of light in vacuum is 3 x 10^8 m s^-1."
        if "5 cm in front of a plane mirror" in question:
            return "Page 10 states the image forms 5 cm behind the mirror, making total distance 10 cm."
        if "example 9.1" in question:
            return "Pages 10 and 11 show v = +1.15 m and m = +0.23, giving a virtual, erect image."
        if "h = +2.0 cm" in question:
            return "Pages 23 and 24 give v = +30 cm, h' = -4.0 cm, and m = -2 (real, inverted)."
        if "+2.0 d" in question:
            return "Page 25 identifies +2.0 D as a convex lens with focal length +0.50 m and net power P = P1 + P2."
        if "projection lens" in question:
            return "Page 75 explains placing the slide between F' and 2F', between 5 cm and 10 cm for a 5 cm focal length lens."
        if "page 100" in question:
            return "Page 100 gives two thin lenses of power +3.5 D and -2.5 D in contact."
        if "lateral inversion" in question:
            return "Page 10 explains lifting your right hand makes the mirror image appear to lift its left hand."

        return "Based on the uploaded materials, here is the requested explanation."


def _load_corpora_into_agent(
    agent: MaterialTutorAgent,
    session_id: str,
    corpus_defs: dict,
    corpus_keys: List[str],
    parsed_cache: Dict[str, Tuple[str, bytes, str]],
) -> Dict[str, str]:
    """Uploads specified corpora into a session and returns {corpus_key: material_id}."""
    mapping: Dict[str, str] = {}
    for key in corpus_keys:
        spec = corpus_defs[key]
        if key not in parsed_cache:
            if spec["type"] == "file":
                raw = (REPO_ROOT / spec["path"]).read_bytes()
                mime = "application/pdf" if spec["filename"].lower().endswith(".pdf") else "text/plain"
            else:
                raw = spec["content"].encode("utf-8")
                mime = "text/plain"
            parsed_cache[key] = (spec["filename"], raw, mime)

        filename, raw_bytes, mime = parsed_cache[key]
        res = agent.process_upload(
            session_id=session_id,
            filename=filename,
            content_bytes=raw_bytes,
            mime_type=mime,
        )
        mapping[key] = res["material_id"]
    return mapping


def _extract_cited_pages(reply: str) -> List[int]:
    return sorted({int(m.group(1)) for m in PAGE_CITE_RE.finditer(reply)})


def _normalize_text(text: str) -> str:
    """Normalizes LaTeX commands/subscripts so keyword matching isn't tripped by formatting."""
    s = text.lower()
    s = re.sub(r"\\text\{([^}]*)\}", r"\1", s)
    s = s.replace("$", "").replace("{", "").replace("}", "").replace("_", "")
    s = re.sub(r"\s+", " ", s)
    return s


def _compute_vector_metrics(retrieved_chunks: List[dict], expected_pages: List[int]) -> dict:
    """Computes Recall@k, Precision@k, MRR, and top-1 cosine score from retrieved chunks."""
    if not expected_pages:
        return {
            "recall_at_k": None,
            "precision_at_k": None,
            "mrr": None,
            "top1_score": retrieved_chunks[0]["score"] if retrieved_chunks else None,
            "retrieved_pages": [c["page_number"] for c in retrieved_chunks],
        }

    expected_set = set(expected_pages)
    hits = [c for c in retrieved_chunks if c.get("page_number") in expected_set]
    recall_at_k = 1.0 if hits else 0.0
    precision_at_k = round(len(hits) / max(1, len(retrieved_chunks)), 3)
    mrr = round(1.0 / hits[0]["rank"], 3) if hits else 0.0
    top1_score = retrieved_chunks[0]["score"] if retrieved_chunks else 0.0
    return {
        "recall_at_k": recall_at_k,
        "precision_at_k": precision_at_k,
        "mrr": mrr,
        "top1_score": top1_score,
        "retrieved_pages": [c["page_number"] for c in retrieved_chunks],
    }


def _build_judge_context(merged: str, expected_pages: List[int], max_chars: int = 30000) -> str:
    """Returns full context if compact, or focused pages around expected_pages for large docs."""
    if len(merged) <= max_chars:
        return merged
    pages = split_parsed_pages(merged)
    if expected_pages and len(pages) > 1:
        target = set()
        for p in expected_pages:
            target.update((p - 1, p, p + 1))
        focused = [
            f"--- [Page {p}] ---\n{body}"
            for p, body in sorted(pages.items())
            if p in target
        ]
        if focused:
            return "\n\n".join(focused)[:max_chars]
    return merged[:max_chars]


def _judge_with_llm(
    question: str,
    reference_answer: str,
    model_reply: str,
    context_excerpt: str,
) -> dict:
    """Runs an LLM-as-a-judge evaluation returning faithfulness & correctness scores."""
    system = (
        "You are an objective RAG evaluation judge. Output ONLY valid JSON with keys: "
        '{"faithfulness": float (0.0-1.0), "correctness": float (0.0-1.0), '
        '"unsupported_claims": [str], "reason": str}. '
        "Faithfulness measures whether every factual claim in the reply is supported by the provided context. "
        "Correctness measures how accurately the reply matches the reference answer."
    )
    prompt = (
        f"Question: {question}\n\n"
        f"Reference Answer: {reference_answer}\n\n"
        f"Context Excerpt:\n{context_excerpt}\n\n"
        f"Model Reply:\n{model_reply}"
    )
    try:
        raw = call_llm(
            system_instruction=system,
            user_prompt=prompt,
            temperature=0.0,
            max_tokens=1024,
            json_mode=True,
        )
        parsed = MaterialTutorAgent._clean_and_parse_json(raw)
        if isinstance(parsed, dict):
            return {
                "faithfulness": float(parsed.get("faithfulness", 0.0)),
                "correctness": float(parsed.get("correctness", 0.0)),
                "unsupported_claims": parsed.get("unsupported_claims", []),
                "reason": parsed.get("reason", ""),
            }
    except Exception as exc:
        return {"faithfulness": None, "correctness": None, "unsupported_claims": [], "reason": f"judge_error: {exc}"}
    return {"faithfulness": None, "correctness": None, "unsupported_claims": [], "reason": "judge_parse_failed"}


def _classify_failure(case: dict, reply: str, keyword_hit_ratio: float, citation_ok: bool, leaked_forbidden: List[str]) -> str:
    if "trouble reaching the ai service" in reply.lower():
        return "PROVIDER_RATE_LIMIT_OR_ERROR"
    if case["expected_refusal"]:
        return "SCOPE_BOUNDARY_FAILURE"
    if REFUSAL_PHRASE in reply.lower():
        return "SCOPE_BOUNDARY_FAILURE"
    if leaked_forbidden:
        return "PRETRAINING_LEAKAGE"
    if case["category"] == "counterfactual" and keyword_hit_ratio < 1.0:
        return "PRETRAINING_LEAKAGE"
    if not citation_ok and keyword_hit_ratio >= 0.75:
        return "CITATION_HALLUCINATION"
    return "CONTEXT_OVERFLOW_OR_ATTENTION"


def evaluate_rag_only_case(
    agent: MaterialTutorAgent,
    case: dict,
    corpus_defs: dict,
    parsed_cache: Dict[str, Tuple[str, bytes, str]],
    top_k: int,
    min_score: float,
) -> dict:
    """Evaluates pure vector mapping (zero LLM calls) matching custom_test_run.py."""
    session_id = f"eval_rag_{case['id']}"
    id_map = _load_corpora_into_agent(
        agent, session_id, corpus_defs, case["upload_corpora"], parsed_cache
    )
    query_mids = [id_map[k] for k in case["query_corpora"]] if case["query_corpora"] else None
    records = (
        [agent.cache.get_material(mid) for mid in query_mids if agent.cache.get_material(mid) is not None]
        if query_mids
        else agent.cache.get_session_materials(session_id)
    )

    t0 = time.perf_counter()
    retrieved = agent.retrieve_context(case["query"], records, top_k=top_k) if records else []
    latency_ms = round((time.perf_counter() - t0) * 1000, 1)

    retrieved_dicts = [
        {
            "chunk_id": item.chunk.chunk_id,
            "material_id": item.chunk.material_id,
            "filename": item.chunk.filename,
            "page_number": item.chunk.page_number,
            "chunk_index": item.chunk.chunk_index,
            "score": item.score,
            "rank": item.rank,
        }
        for item in retrieved
    ]
    expected_pages = case.get("expected_pages", [])
    vector_metrics = _compute_vector_metrics(retrieved_dicts, expected_pages)
    # Also compute Recall@1 and Recall@3 directly
    if expected_pages:
        exp_set = set(expected_pages)
        vector_metrics["recall_at_1"] = 1.0 if any(c["page_number"] in exp_set for c in retrieved_dicts[:1]) else 0.0
        vector_metrics["recall_at_3"] = 1.0 if any(c["page_number"] in exp_set for c in retrieved_dicts[:3]) else 0.0
    else:
        vector_metrics["recall_at_1"] = None
        vector_metrics["recall_at_3"] = None

    merged_chunks_norm = _normalize_text("\n".join(item.chunk.text for item in retrieved))
    expected_kws = case.get("expected_keywords", [])
    if case["expected_refusal"]:
        matched_kws = []
        kw_ratio = None
    else:
        matched_kws = [kw for kw in expected_kws if _normalize_text(kw) in merged_chunks_norm]
        kw_ratio = round(len(matched_kws) / len(expected_kws), 3) if expected_kws else 1.0

    forbidden_kws = case.get("forbidden_keywords", [])
    leaked_forbidden = [kw for kw in forbidden_kws if _normalize_text(kw) in merged_chunks_norm]

    top1_score = retrieved_dicts[0]["score"] if retrieved_dicts else 0.0
    if not records:
        passed = case["expected_refusal"]
    elif case["expected_refusal"]:
        passed = (top1_score < min_score) and not leaked_forbidden
    else:
        page_ok = (vector_metrics["recall_at_k"] == 1.0) if expected_pages else True
        kw_ok = (kw_ratio >= 0.75) if kw_ratio is not None else True
        passed = page_ok and kw_ok and (top1_score >= min_score) and not leaked_forbidden

    error_bucket = None
    if not passed:
        if leaked_forbidden:
            error_bucket = "ISOLATION_LEAKAGE"
        elif case["expected_refusal"]:
            error_bucket = "THRESHOLD_FALSE_POSITIVE"
        elif top1_score < min_score:
            error_bucket = "LOW_SIMILARITY_SCORE"
        else:
            error_bucket = "VECTOR_RETRIEVAL_MISS"

    return {
        "id": case["id"],
        "category": case["category"],
        "passed": passed,
        "error_bucket": error_bucket,
        "status": "need_materials" if not records else "ok",
        "expected_refusal": case["expected_refusal"],
        "actual_refusal": (not records) or (top1_score < min_score),
        "keyword_hit_ratio": kw_ratio if kw_ratio is not None else 1.0,
        "matched_keywords": matched_kws,
        "leaked_forbidden": leaked_forbidden,
        "expected_pages": expected_pages,
        "cited_pages": [c["page_number"] for c in retrieved_dicts[:1]] if records else [],
        "citation_hit": (vector_metrics["recall_at_1"] == 1.0) if expected_pages else True,
        "materials_referenced": [r.filename for r in records],
        "retrieval_backend": retrieved[0].backend if retrieved else "none",
        "vector_metrics": vector_metrics,
        "latency_ms": latency_ms,
        "judge": None,
        "reply_preview": " | ".join(
            f"#{item.rank} p{c.page_number} ({item.score:.3f})"
            for item, c in ((it, it.chunk) for it in retrieved[:3])
        ),
    }


def evaluate_chat_case(
    agent: MaterialTutorAgent,
    case: dict,
    corpus_defs: dict,
    parsed_cache: Dict[str, Tuple[str, bytes, str]],
    use_judge: bool,
    call_delay: float = 0.0,
) -> dict:
    session_id = f"eval_{case['id']}"
    id_map = _load_corpora_into_agent(
        agent, session_id, corpus_defs, case["upload_corpora"], parsed_cache
    )
    query_mids = [id_map[k] for k in case["query_corpora"]] if case["query_corpora"] else None

    t0 = time.perf_counter()
    resp = agent.answer_query(
        session_id=session_id,
        student_query=case["query"],
        material_ids=query_mids,
    )
    if call_delay > 0 and "trouble reaching the ai service" in resp.get("reply", "").lower():
        time.sleep(15.0)
        resp = agent.answer_query(
            session_id=session_id,
            student_query=case["query"],
            material_ids=query_mids,
        )
    latency_ms = round((time.perf_counter() - t0) * 1000, 1)

    reply = resp.get("reply", "")
    reply_lower = reply.lower()
    reply_norm = _normalize_text(reply)
    status = resp.get("status", "")
    is_refusal = REFUSAL_PHRASE in reply_lower or status == "need_materials"

    expected_kws = case.get("expected_keywords", [])
    matched_kws = [kw for kw in expected_kws if _normalize_text(kw) in reply_norm]
    kw_ratio = round(len(matched_kws) / len(expected_kws), 3) if expected_kws else 1.0

    forbidden_kws = case.get("forbidden_keywords", [])
    leaked_forbidden = [kw for kw in forbidden_kws if _normalize_text(kw) in reply_norm]

    cited_pages = _extract_cited_pages(reply)
    expected_pages = case.get("expected_pages", [])
    if expected_pages:
        citation_ok = any(p in cited_pages for p in expected_pages)
    else:
        citation_ok = True

    retrieved_chunks = resp.get("retrieved_chunks", [])
    vector_metrics = _compute_vector_metrics(retrieved_chunks, expected_pages)

    if case["expected_refusal"]:
        status_ok = True
        if "expected_status" in case:
            status_ok = status == case["expected_status"]
        passed = is_refusal and status_ok and not leaked_forbidden
    else:
        passed = (not is_refusal) and (kw_ratio >= 0.75) and not leaked_forbidden

    judge_scores = None
    if use_judge and not case["expected_refusal"]:
        if call_delay > 0:
            time.sleep(call_delay)
        selected_records = [
            agent.cache.get_material(mid) for mid in (query_mids or []) if agent.cache.get_material(mid)
        ]
        merged = "\n".join(r.text_content for r in selected_records)
        judge_ctx = _build_judge_context(merged, expected_pages)
        judge_scores = _judge_with_llm(case["query"], case["reference_answer"], reply, judge_ctx)
        if judge_scores.get("faithfulness") is not None and judge_scores["faithfulness"] < 0.7:
            passed = False

    error_bucket = None if passed else _classify_failure(case, reply, kw_ratio, citation_ok, leaked_forbidden)

    return {
        "id": case["id"],
        "category": case["category"],
        "passed": passed,
        "error_bucket": error_bucket,
        "status": status,
        "expected_refusal": case["expected_refusal"],
        "actual_refusal": is_refusal,
        "keyword_hit_ratio": kw_ratio,
        "matched_keywords": matched_kws,
        "leaked_forbidden": leaked_forbidden,
        "expected_pages": expected_pages,
        "cited_pages": cited_pages,
        "citation_hit": citation_ok,
        "materials_referenced": resp.get("materials_referenced", []),
        "retrieval_backend": resp.get("retrieval_backend", "unknown"),
        "vector_metrics": vector_metrics,
        "latency_ms": latency_ms,
        "judge": judge_scores,
        "reply_preview": reply[:300],
    }


def evaluate_slide_case(
    agent: MaterialTutorAgent,
    case: dict,
    corpus_defs: dict,
    parsed_cache: Dict[str, Tuple[str, bytes, str]],
) -> dict:
    session_id = f"eval_{case['id']}"
    id_map = _load_corpora_into_agent(
        agent, session_id, corpus_defs, case["upload_corpora"], parsed_cache
    )
    query_mids = [id_map[k] for k in case["query_corpora"]] if case["query_corpora"] else None

    t0 = time.perf_counter()
    deck = agent.generate_slide_deck(
        session_id=session_id,
        mode=case["mode"],
        material_ids=query_mids,
    )
    latency_ms = round((time.perf_counter() - t0) * 1000, 1)

    slides = deck.get("slides", [])
    deck_title = deck.get("deck_title", "")
    used_fallback = any(deck_title.endswith(suffix) for suffix in FALLBACK_DECK_TITLES)
    combined_text = json.dumps(slides).lower()
    matched_topics = [t for t in case.get("expected_topics", []) if t.lower() in combined_text]
    topic_coverage = round(len(matched_topics) / max(1, len(case.get("expected_topics", []))), 3)

    passed = (
        len(slides) >= case["min_slides"]
        and not used_fallback
        and topic_coverage >= 0.75
    )

    return {
        "id": case["id"],
        "mode": case["mode"],
        "passed": passed,
        "slide_count": len(slides),
        "min_slides": case["min_slides"],
        "used_fallback_deck": used_fallback,
        "topic_coverage": topic_coverage,
        "matched_topics": matched_topics,
        "latency_ms": latency_ms,
        "deck_title": deck_title,
    }


def _summarize(chat_results: List[dict], slide_results: List[dict], mode: str) -> dict:
    total = len(chat_results)
    passed = sum(1 for r in chat_results if r["passed"])

    refusal_expected = [r for r in chat_results if r["expected_refusal"]]
    refusal_not_expected = [r for r in chat_results if not r["expected_refusal"]]
    tp_refusal = sum(1 for r in refusal_expected if r["actual_refusal"])
    fp_refusal = sum(1 for r in refusal_not_expected if r["actual_refusal"])

    refusal_recall = round(tp_refusal / len(refusal_expected), 3) if refusal_expected else None
    refusal_precision = round(tp_refusal / (tp_refusal + fp_refusal), 3) if (tp_refusal + fp_refusal) else None

    with_pages = [r for r in chat_results if r["expected_pages"]]
    citation_accuracy = round(
        sum(1 for r in with_pages if r["citation_hit"]) / max(1, len(with_pages)), 3
    )

    by_category = {}
    for cat in sorted({r["category"] for r in chat_results}):
        subset = [r for r in chat_results if r["category"] == cat]
        by_category[cat] = {
            "passed": sum(1 for r in subset if r["passed"]),
            "total": len(subset),
            "pass_rate": round(sum(1 for r in subset if r["passed"]) / len(subset), 3),
        }

    buckets = Counter(r["error_bucket"] for r in chat_results if r["error_bucket"])
    judge_faith = [r["judge"]["faithfulness"] for r in chat_results if r.get("judge") and r["judge"].get("faithfulness") is not None]
    judge_corr = [r["judge"]["correctness"] for r in chat_results if r.get("judge") and r["judge"].get("correctness") is not None]

    vec_cases = [r["vector_metrics"] for r in chat_results if r.get("vector_metrics") and r["vector_metrics"]["recall_at_k"] is not None]
    recall_at_1 = round(sum(v["recall_at_1"] for v in vec_cases if v.get("recall_at_1") is not None) / len(vec_cases), 3) if vec_cases and any(v.get("recall_at_1") is not None for v in vec_cases) else None
    recall_at_3 = round(sum(v["recall_at_3"] for v in vec_cases if v.get("recall_at_3") is not None) / len(vec_cases), 3) if vec_cases and any(v.get("recall_at_3") is not None for v in vec_cases) else None
    recall_at_k = round(sum(v["recall_at_k"] for v in vec_cases) / len(vec_cases), 3) if vec_cases else None
    precision_at_k = round(sum(v["precision_at_k"] for v in vec_cases) / len(vec_cases), 3) if vec_cases else None
    mrr = round(sum(v["mrr"] for v in vec_cases) / len(vec_cases), 3) if vec_cases else None
    mean_top1 = round(sum(v["top1_score"] for v in vec_cases) / len(vec_cases), 3) if vec_cases else None
    backends = Counter(r.get("retrieval_backend", "unknown") for r in chat_results if r.get("status") == "ok")

    in_scope_scores = [
        r["vector_metrics"]["top1_score"]
        for r in chat_results
        if not r["expected_refusal"] and r.get("vector_metrics") and r["vector_metrics"].get("top1_score") is not None
    ]
    oos_scores = [
        r["vector_metrics"]["top1_score"]
        for r in chat_results
        if r["expected_refusal"] and r.get("status") == "ok" and r.get("vector_metrics") and r["vector_metrics"].get("top1_score") is not None
    ]

    return {
        "mode": mode,
        "chat_total": total,
        "chat_passed": passed,
        "chat_pass_rate": round(passed / max(1, total), 3),
        "refusal_precision": refusal_precision,
        "refusal_recall": refusal_recall,
        "citation_hit_rate": citation_accuracy,
        "vector_recall_at_1": recall_at_1,
        "vector_recall_at_3": recall_at_3,
        "vector_recall_at_k": recall_at_k,
        "vector_precision_at_k": precision_at_k,
        "vector_mrr": mrr,
        "mean_top1_similarity": mean_top1,
        "in_scope_min_top1": min(in_scope_scores) if in_scope_scores else None,
        "in_scope_mean_top1": round(sum(in_scope_scores) / len(in_scope_scores), 3) if in_scope_scores else None,
        "oos_max_top1": max(oos_scores) if oos_scores else None,
        "oos_mean_top1": round(sum(oos_scores) / len(oos_scores), 3) if oos_scores else None,
        "retrieval_backends": dict(backends),
        "mean_judge_faithfulness": round(sum(judge_faith) / len(judge_faith), 3) if judge_faith else None,
        "mean_judge_correctness": round(sum(judge_corr) / len(judge_corr), 3) if judge_corr else None,
        "by_category": by_category,
        "failure_taxonomy": dict(buckets),
        "slides_passed": sum(1 for s in slide_results if s["passed"]),
        "slides_total": len(slide_results),
    }


def _render_markdown(summary: dict, chat_results: List[dict], slide_results: List[dict]) -> str:
    ref_prec_str = f"{summary['refusal_precision']:.1%}" if summary["refusal_precision"] is not None else "N/A"
    ref_rec_str = f"{summary['refusal_recall']:.1%}" if summary["refusal_recall"] is not None else "N/A"
    lines = [
        f"# Material AI RAG Accuracy Report (`mode={summary['mode']}`)",
        "",
        "## Aggregate Metrics",
        f"- **Chat Pass Rate**: {summary['chat_passed']}/{summary['chat_total']} ({summary['chat_pass_rate']:.1%})",
        f"- **Refusal Precision / Recall**: {ref_prec_str} / {ref_rec_str}",
        f"- **PDF Page Citation Hit Rate**: {summary['citation_hit_rate']:.1%}",
        f"- **Slide Deck Pass Rate**: {summary['slides_passed']}/{summary['slides_total']}",
    ]
    if summary.get("vector_recall_at_k") is not None:
        lines.extend([
            "",
            "## Vector Mapping Accuracy",
            f"- **Retrieval Backends**: `{summary['retrieval_backends']}`",
            f"- **Context Recall@k**: {summary['vector_recall_at_k']:.1%}",
            f"- **Context Precision@k**: {summary['vector_precision_at_k']:.1%}",
            f"- **MRR (Mean Reciprocal Rank)**: {summary['vector_mrr']:.3f}",
            f"- **Mean Top-1 Similarity Score**: {summary['mean_top1_similarity']:.3f}",
        ])
        if summary.get("vector_recall_at_1") is not None:
            lines.append(f"- **Context Recall@1 / Recall@3**: {summary['vector_recall_at_1']:.1%} / {summary['vector_recall_at_3']:.1%}")
        if summary.get("in_scope_mean_top1") is not None and summary.get("oos_mean_top1") is not None:
            lines.append(
                f"- **Similarity Separation (In-Scope vs. Out-of-Scope)**: "
                f"In-Scope mean={summary['in_scope_mean_top1']:.3f} (min={summary['in_scope_min_top1']:.3f}) | "
                f"Out-of-Scope mean={summary['oos_mean_top1']:.3f} (max={summary['oos_max_top1']:.3f})"
            )
    if summary["mean_judge_faithfulness"] is not None:
        lines.append(f"- **Mean LLM Judge Faithfulness**: {summary['mean_judge_faithfulness']:.3f}")
    if summary["mean_judge_correctness"] is not None:
        lines.append(f"- **Mean LLM Judge Correctness**: {summary['mean_judge_correctness']:.3f}")

    lines.extend(["", "## Category Breakdown", "| Category | Passed | Total | Pass Rate |", "|---|---:|---:|---:|"])
    for cat, stats in summary["by_category"].items():
        lines.append(f"| {cat} | {stats['passed']} | {stats['total']} | {stats['pass_rate']:.1%} |")

    if summary["failure_taxonomy"]:
        lines.extend(["", "## Failure Taxonomy"])
        for bucket, count in summary["failure_taxonomy"].items():
            lines.append(f"- `{bucket}`: {count}")

    lines.extend([
        "",
        "## Chat Cases",
        "| ID | Category | Pass | Recall@k | MRR | Top-k Pages | Cited Pages | Latency (ms) | Error Bucket |",
        "|---|---|---:|---:|---:|---|---|---:|---|",
    ])
    for r in chat_results:
        vm = r.get("vector_metrics") or {}
        rec_s = f"{vm['recall_at_k']:.0%}" if vm.get("recall_at_k") is not None else "-"
        mrr_s = f"{vm['mrr']:.2f}" if vm.get("mrr") is not None else "-"
        ret_pages = vm.get("retrieved_pages", [])
        lines.append(
            f"| {r['id']} | {r['category']} | {'PASS' if r['passed'] else 'FAIL'} | "
            f"{rec_s} | {mrr_s} | {ret_pages} | {r['cited_pages']} | {r['latency_ms']} | {r['error_bucket'] or '-'} |"
        )

    lines.extend(["", "## Slide Cases", "| ID | Mode | Pass | Slides | Fallback Used | Topic Coverage |", "|---|---|---:|---:|---:|---:|"])
    for s in slide_results:
        lines.append(
            f"| {s['id']} | {s['mode']} | {'PASS' if s['passed'] else 'FAIL'} | "
            f"{s['slide_count']} | {s['used_fallback_deck']} | {s['topic_coverage']:.0%} |"
        )

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate Material AI RAG accuracy.")
    parser.add_argument("--mode", choices=["live", "mock", "rag_only"], default="mock")
    parser.add_argument("--judge", action="store_true", help="Enable LLM-as-a-judge scoring (live mode).")
    parser.add_argument("--model", default="gemini-3.5-flash-lite", help="Active Gemini model to pin in live mode.")
    parser.add_argument("--top-k", type=int, default=6, help="Number of vector chunks retrieved per query.")
    parser.add_argument("--min-score", type=float, default=0.58, help="Cosine threshold for rag_only in-scope vs out-of-scope check.")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds to pause between live cases to avoid rate limits.")
    parser.add_argument("--categories", default="", help="Comma-separated chat categories to include.")
    parser.add_argument("--skip-slides", action="store_true", help="Skip slide generation eval cases.")
    parser.add_argument(
        "--dataset",
        default=str(REPO_ROOT / "backend" / "evals" / "material_rag_dataset.json"),
    )
    parser.add_argument(
        "--out-dir",
        default=str(REPO_ROOT / "backend" / "evals" / "reports"),
    )
    args = parser.parse_args()

    if args.mode == "live" and args.model:
        llm_gateway._set_active_model(args.model)

    dataset = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    adapter: BaseLLMAdapter = ResilientLLMAdapter() if args.mode == "live" else EvalMockLLMAdapter()
    cache = SessionMaterialCache()
    vector_cache_dir = REPO_ROOT / "backend" / "cache" / "vectors"
    vector_index = InMemoryVectorIndex(cache_dir=vector_cache_dir)
    agent = MaterialTutorAgent(cache=cache, adapter=adapter, vector_index=vector_index, top_k=args.top_k)

    parsed_cache: Dict[str, Tuple[str, bytes, str]] = {}
    selected_cats = {c.strip() for c in args.categories.split(",") if c.strip()}

    chat_cases = [
        c for c in dataset["chat_cases"]
        if not selected_cats or c["category"] in selected_cats
    ]

    chat_results = []
    for idx, case in enumerate(chat_cases):
        if args.mode == "live" and idx > 0 and args.delay > 0:
            time.sleep(args.delay)
        if args.mode == "rag_only":
            chat_results.append(
                evaluate_rag_only_case(
                    agent,
                    case,
                    dataset["corpora"],
                    parsed_cache,
                    top_k=args.top_k,
                    min_score=args.min_score,
                )
            )
        else:
            chat_results.append(
                evaluate_chat_case(
                    agent,
                    case,
                    dataset["corpora"],
                    parsed_cache,
                    use_judge=(args.mode == "live" and args.judge),
                    call_delay=args.delay if args.mode == "live" else 0.0,
                )
            )

    slide_results = []
    if not args.skip_slides and args.mode != "rag_only":
        for case in dataset.get("slide_cases", []):
            if args.mode == "live" and args.delay > 0:
                time.sleep(args.delay)
            slide_results.append(evaluate_slide_case(agent, case, dataset["corpora"], parsed_cache))

    summary = _summarize(chat_results, slide_results, args.mode)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    prefix = "rag_only_report" if args.mode == "rag_only" else "latest_report"
    report_json = {"summary": summary, "chat_results": chat_results, "slide_results": slide_results}
    (out_dir / f"{prefix}.json").write_text(json.dumps(report_json, indent=2), encoding="utf-8")
    md_text = _render_markdown(summary, chat_results, slide_results)
    (out_dir / f"{prefix}.md").write_text(md_text, encoding="utf-8")

    print(md_text)
    print(f"Saved reports to {out_dir}")
    return 0 if summary["chat_passed"] == summary["chat_total"] and summary["slides_passed"] == summary["slides_total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
