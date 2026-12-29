import sys
import tempfile
import threading
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend" / "evals"))
from common import ensure_paths_and_dotenv

ensure_paths_and_dotenv()

from backend.material_agent.adapter import BaseLLMAdapter
from backend.material_agent.cache import SessionMaterialCache
from backend.material_agent.service import MaterialTutorAgent
from backend.material_agent.vector_store import (
    DEFAULT_VECTOR_CACHE_DIR,
    BaseEmbeddingProvider,
    InMemoryVectorIndex,
    OnnxEmbeddingProvider,
)


class StubDelayedEmbedder(BaseEmbeddingProvider):
    """Stub embedding provider with configurable delay and call tracking."""

    backend_name = "stub_embedder"
    output_dim = 4

    def __init__(self, delay_s: float = 0.0):
        self.delay_s = delay_s
        self.doc_calls = 0
        self.query_calls = 0
        self.lock = threading.Lock()
        self.started_event = threading.Event()
        self.release_event: threading.Event | None = None

    def is_available(self) -> bool:
        return True

    def embed_texts(self, texts, task_type: str = "RETRIEVAL_DOCUMENT"):
        if task_type == "RETRIEVAL_DOCUMENT":
            with self.lock:
                self.doc_calls += 1
            self.started_event.set()
            if self.release_event is not None:
                self.release_event.wait(timeout=5.0)
            elif self.delay_s > 0:
                time.sleep(self.delay_s)
            return [[1.0, 0.0, 0.0, 0.0] for _ in texts]
        with self.lock:
            self.query_calls += 1
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


class StubLLMAdapter(BaseLLMAdapter):
    def generate(self, system_instruction: str, user_prompt: str, history=None) -> str:
        return "Based on Page 1 of your notes: concave mirrors converge parallel light rays."


def test_defaults():
    provider = OnnxEmbeddingProvider()
    assert provider.repo_id == "BAAI/bge-base-en-v1.5", f"Expected BAAI/bge-base-en-v1.5, got {provider.repo_id}"
    assert provider.output_dim == 768, f"Expected output_dim=768, got {provider.output_dim}"

    idx = InMemoryVectorIndex()
    assert isinstance(idx.embedder, OnnxEmbeddingProvider), f"Expected OnnxEmbeddingProvider, got {type(idx.embedder)}"
    assert idx.cache_dir == DEFAULT_VECTOR_CACHE_DIR, f"Expected {DEFAULT_VECTOR_CACHE_DIR}, got {idx.cache_dir}"
    assert idx.cache_dir.name == "vectors"
    print("✓ Defaults verified: OnnxEmbeddingProvider(BAAI/bge-base-en-v1.5, 768d) and default disk cache_dir.")


def test_disk_cache_hit():
    with tempfile.TemporaryDirectory() as tmpdir:
        cache_path = Path(tmpdir) / "vectors"
        e1 = StubDelayedEmbedder()
        idx1 = InMemoryVectorIndex(embedder=e1, cache_dir=cache_path)
        idx1.index_material("m1", "notes.txt", "Concave mirror focus f = R/2.")
        assert e1.doc_calls == 1
        assert len(list(cache_path.glob("*.json"))) == 1

        # Second index instance reading from disk cache must make zero embed_texts calls
        e2 = StubDelayedEmbedder()
        idx2 = InMemoryVectorIndex(embedder=e2, cache_dir=cache_path)
        idx2.index_material("m2", "notes.txt", "Concave mirror focus f = R/2.")
        assert e2.doc_calls == 0, f"Expected disk cache hit (0 calls), got {e2.doc_calls}"
        assert idx2.get_indexing_status("m2") == "ready"
    print("✓ Disk vector cache hit skips re-embedding.")


def test_background_upload_and_concurrent_chat_dedup():
    with tempfile.TemporaryDirectory() as tmpdir:
        embedder = StubDelayedEmbedder(delay_s=0.25)
        idx = InMemoryVectorIndex(embedder=embedder, cache_dir=Path(tmpdir))
        agent = MaterialTutorAgent(
            cache=SessionMaterialCache(),
            adapter=StubLLMAdapter(),
            vector_index=idx,
            background_indexing=True,
        )

        t0 = time.perf_counter()
        res = agent.process_upload(
            session_id="s_bg",
            filename="light.txt",
            content_bytes=b"--- [Page 1] ---\nA concave mirror converges parallel rays to focus F.",
            mime_type="text/plain",
        )
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.15, f"Upload blocked instead of returning immediately ({elapsed:.3f}s)"
        assert res["status"] == "ready"
        assert res["indexing_status"] == "indexing"
        assert res["chunk_count"] == 1

        # Fire concurrent chat queries while background indexing is still running
        results = []
        def run_chat():
            results.append(agent.answer_query("s_bg", "What does a concave mirror do?"))

        t1 = threading.Thread(target=run_chat)
        t2 = threading.Thread(target=run_chat)
        t1.start()
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)

        assert len(results) == 2
        assert all(r["retrieval_backend"] == "stub_embedder" for r in results)
        assert embedder.doc_calls == 1, f"Expected exactly 1 doc embedding call, got {embedder.doc_calls}"
        assert idx.get_indexing_status(res["material_id"]) == "ready"
    print("✓ Background upload returns immediately and concurrent chat waits without duplicate embedding.")


def test_delete_mid_flight_does_not_resurrect():
    with tempfile.TemporaryDirectory() as tmpdir:
        embedder = StubDelayedEmbedder()
        embedder.release_event = threading.Event()
        idx = InMemoryVectorIndex(embedder=embedder, cache_dir=Path(tmpdir))
        agent = MaterialTutorAgent(
            cache=SessionMaterialCache(),
            adapter=StubLLMAdapter(),
            vector_index=idx,
            background_indexing=True,
        )

        res = agent.process_upload(
            session_id="s_del",
            filename="temp.txt",
            content_bytes=b"Temporary study material that gets deleted mid-flight.",
            mime_type="text/plain",
        )
        mid = res["material_id"]

        # Wait until background worker enters embed_texts, then delete mid-flight
        assert embedder.started_event.wait(timeout=3.0)
        deleted = agent.delete_material("s_del", mid)
        assert deleted is True

        # Unblock embedder and let background worker finish
        embedder.release_event.set()
        agent._index_executor.shutdown(wait=True)

        assert not idx.has_material(mid), "Deleted material was resurrected in vector_index!"
        assert idx.get_indexing_status(mid) == "unknown"
    print("✓ Mid-flight deletion prevents resurrection in vector_index.")


if __name__ == "__main__":
    test_defaults()
    test_disk_cache_hit()
    test_background_upload_and_concurrent_chat_dedup()
    test_delete_mid_flight_does_not_resurrect()
    print("\nALL BACKGROUND INDEXING & CACHE TESTS PASSED!")
