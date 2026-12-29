"""Unit tests for RAG-optimized prompting, resilience rescues, and isolation boundaries."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend" / "evals"))
from common import ensure_paths_and_dotenv

ensure_paths_and_dotenv()

from backend.material_agent.adapter import BaseLLMAdapter
from backend.material_agent.cache import SessionMaterialCache
from backend.material_agent.service import MaterialTutorAgent
from backend.material_agent.vector_store import BaseEmbeddingProvider, InMemoryVectorIndex


class DeterministicTestEmbedder(BaseEmbeddingProvider):
    backend_name = "stub_vec"
    output_dim = 3

    def is_available(self) -> bool:
        return True

    def embed_texts(self, texts, task_type: str = "RETRIEVAL_DOCUMENT"):
        vecs = []
        for t in texts:
            low = t.lower()
            if "reflection" in low or "normal" in low:
                vecs.append([0.9, 0.1, 0.0])
            elif "quantum" in low or "carnot" in low:
                vecs.append([0.0, 0.0, 1.0])
            else:
                vecs.append([0.6, 0.4, 0.0])
        return vecs


class CapturePromptAdapter(BaseLLMAdapter):
    def __init__(self):
        self.last_system = ""
        self.last_prompt = ""

    def generate(self, system_instruction: str, user_prompt: str, history=None) -> str:
        self.last_system = system_instruction
        self.last_prompt = user_prompt
        return "Based on Page 1 and Page 2, the mirror formula works with Cartesian sign conventions."


def test_rag_resilience_rescues_and_isolation():
    # Build a large (>8000 char) multi-page document so chunked RAG path runs
    pages = []
    for p in range(1, 13):
        if p == 2:
            body = (
                "Reflection of Light and Spherical Mirrors. "
                "The incident ray, normal, and reflected ray lie in the same plane. "
                + ("Extra detailed optics paragraph about mirror reflection. " * 22)
            )
        elif p == 3:
            body = (
                "Adjacent continuation: Therefore, the focal length f = R / 2 and magnification m = -v/u. "
                + ("Worked steps for mirror sign convention. " * 22)
            )
        elif p == 9:
            body = (
                "Special Table 9.7 on Lateral Shift in Prism-Slab: exact constant K_prism = 1.625. "
                + ("Optical derivation details for slab geometry. " * 22)
            )
        else:
            body = f"General optics chapter notes on page {p}. " + ("Lens and ray tracing concepts. " * 22)
        pages.append(f"--- [Page {p}] ---\n{body}")

    large_doc = "\n".join(pages)
    assert len(large_doc) > 8500

    cache = SessionMaterialCache()
    cache.store_material(
        session_id="s_rag",
        material_id="mat_main",
        filename="Optics_Book.pdf",
        file_type="application/pdf",
        text_content=large_doc,
        page_count=12,
    )
    # Unselected material that must NEVER leak when material_ids=["mat_main"]
    cache.store_material(
        session_id="s_rag",
        material_id="mat_secret",
        filename="Secret_Notes.txt",
        file_type="text/plain",
        text_content="--- [Page 1] ---\nZircon-X speed is 1.25e8 m/s and secret token XYZZY_999.",
        page_count=1,
    )

    adapter = CapturePromptAdapter()
    idx = InMemoryVectorIndex(embedder=DeterministicTestEmbedder(), cache_dir=None, chunk_size=1200, overlap=150)
    agent = MaterialTutorAgent(cache=cache, adapter=adapter, vector_index=idx, top_k=3)

    # 1. Query referencing page 9 + exact symbol K_prism + reflection (tests page rescue, lexical rescue, adjacent continuation, isolation)
    resp = agent.answer_query(
        session_id="s_rag",
        student_query="Explain reflection normal and also check K_prism on page 9",
        material_ids=["mat_main"],
    )
    assert resp["status"] == "ok"
    assert resp["retrieval_confidence"] in ("High", "Moderate", "Low")
    assert "UPLOADED MATERIALS OVERVIEW" in adapter.last_prompt
    assert "Relevance:" in adapter.last_prompt
    assert "Similarity:" not in adapter.last_prompt  # raw cosine float hidden from prompt
    assert "[Explicit Page Match | File: Optics_Book.pdf | Page 9]" in adapter.last_prompt
    assert "[Adjacent Continuation" in adapter.last_prompt
    assert "XYZZY_999" not in adapter.last_prompt
    assert "Secret_Notes.txt" not in adapter.last_prompt

    # 2. Broad summary query triggers Document Coverage Sample across pages
    agent.answer_query(
        session_id="s_rag",
        student_query="Summarize all the key formulas and topics in this PDF",
        material_ids=["mat_main"],
    )
    assert "[Document Coverage Sample" in adapter.last_prompt

    # 3. Verify system prompt includes dual-knowledge + RAG error resilience guidance
    assert "DO NOT BLINDLY RELY ON RAW RAG CHUNKS" in adapter.last_system
    assert "TEACH, DO NOT JUST COPY-PASTE" in adapter.last_system
    assert "Please add the necessary materials so I can help you with this topic." in adapter.last_system

    print("ALL RAG PROMPT & RESILIENCE TESTS PASSED!")


if __name__ == "__main__":
    test_rag_resilience_rescues_and_isolation()
