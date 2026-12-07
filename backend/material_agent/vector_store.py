"""
material_agent/vector_store.py — Page-aware chunking, local BAAI ONNX embeddings, and cosine vector index.

Provides:
- Page-preserving recursive text chunking (`chunk_document_text`)
- `OnnxEmbeddingProvider` using local CPU `BAAI/bge-base-en-v1.5` (zero API calls, zero rate limits)
- Lightweight lexical overlap fallback if ONNX runtime dependencies are unavailable
- `InMemoryVectorIndex` supporting strict `material_ids` filtering and cosine top-k retrieval
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_VECTOR_CACHE_DIR = _BACKEND_ROOT / "cache" / "vectors"
_PAGE_HEADER_RE = re.compile(r"---\s*\[Page\s+(\d+)\]\s*---")


@dataclass
class ChunkRecord:
    chunk_id: str
    material_id: str
    filename: str
    page_number: int
    chunk_index: int
    text: str
    embedding: Optional[List[float]] = None


@dataclass
class RetrievedChunk:
    chunk: ChunkRecord
    score: float
    rank: int
    backend: str


def _split_pages(text_content: str) -> List[tuple[int, str]]:
    """Splits DocumentParser text into (page_number, body) tuples."""
    matches = list(_PAGE_HEADER_RE.finditer(text_content))
    if not matches:
        cleaned = text_content.strip()
        return [(1, cleaned)] if cleaned else []

    pages: List[tuple[int, str]] = []
    for idx, m in enumerate(matches):
        page_num = int(m.group(1))
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text_content)
        body = text_content[start:end].strip()
        if body:
            pages.append((page_num, body))
    return pages


def chunk_document_text(
    material_id: str,
    filename: str,
    text_content: str,
    chunk_size: int = 1200,
    overlap: int = 200,
) -> List[ChunkRecord]:
    """Chunks extracted document text while preserving PDF page boundaries."""
    chunks: List[ChunkRecord] = []
    global_idx = 0
    step = max(1, chunk_size - overlap)

    for page_num, body in _split_pages(text_content):
        if len(body) <= chunk_size:
            chunks.append(
                ChunkRecord(
                    chunk_id=f"{material_id}_c{global_idx}",
                    material_id=material_id,
                    filename=filename,
                    page_number=page_num,
                    chunk_index=global_idx,
                    text=body,
                )
            )
            global_idx += 1
            continue

        start = 0
        while start < len(body):
            end = min(len(body), start + chunk_size)
            if end < len(body):
                # Snap to nearest whitespace/newline near the end to avoid mid-word cuts
                snap = max(body.rfind("\n", start + chunk_size // 2, end), body.rfind(" ", start + chunk_size // 2, end))
                if snap > start:
                    end = snap

            piece = body[start:end].strip()
            if piece:
                chunks.append(
                    ChunkRecord(
                        chunk_id=f"{material_id}_c{global_idx}",
                        material_id=material_id,
                        filename=filename,
                        page_number=page_num,
                        chunk_index=global_idx,
                        text=piece,
                    )
                )
                global_idx += 1

            if end >= len(body):
                break
            next_start = max(start + 1, end - overlap)
            if next_start <= start:
                next_start = start + step
            start = next_start

    return chunks


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class BaseEmbeddingProvider:
    """Common interface for vector embedding providers."""

    backend_name: str = "base"
    output_dim: int = 0

    def is_available(self) -> bool:
        raise NotImplementedError

    def embed_texts(self, texts: List[str], task_type: str = "RETRIEVAL_DOCUMENT") -> List[List[float]]:
        raise NotImplementedError


class OnnxEmbeddingProvider(BaseEmbeddingProvider):
    """Local CPU ONNX embedding provider using `BAAI/bge-base-en-v1.5` (zero API calls)."""

    def __init__(
        self,
        repo_id: str = "BAAI/bge-base-en-v1.5",
        batch_size: int = 32,
        max_length: int = 512,
        output_dim: Optional[int] = None,
    ):
        self.repo_id = repo_id
        self.batch_size = batch_size
        self.max_length = max_length
        if output_dim is not None:
            self.output_dim = output_dim
        elif "small" in repo_id.lower():
            self.output_dim = 384
        elif "large" in repo_id.lower() or "bge-m3" in repo_id.lower():
            self.output_dim = 1024
        else:
            self.output_dim = 768
        self.backend_name = f"onnx_{repo_id.split('/')[-1].replace('-', '_').replace('.', '_').lower()}"
        self._load_lock = threading.Lock()
        self._session = None
        self._tokenizer = None
        self._available: Optional[bool] = None

    def is_available(self) -> bool:
        if self._available is not None:
            return self._available
        try:
            import numpy  # noqa: F401
            import onnxruntime  # noqa: F401
            from huggingface_hub import hf_hub_download  # noqa: F401
            from tokenizers import Tokenizer  # noqa: F401
            self._available = True
        except Exception:
            self._available = False
        return self._available

    def _ensure_loaded(self) -> None:
        if self._session is not None and self._tokenizer is not None:
            return
        with self._load_lock:
            if self._session is not None and self._tokenizer is not None:
                return
            import onnxruntime as ort
            from huggingface_hub import hf_hub_download
            from tokenizers import Tokenizer

            model_path = hf_hub_download(self.repo_id, "onnx/model.onnx")
            tok_path = hf_hub_download(self.repo_id, "tokenizer.json")
            tok = Tokenizer.from_file(tok_path)
            tok.enable_truncation(max_length=self.max_length)
            tok.enable_padding(length=None)
            sess = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
            self._input_names = {i.name for i in sess.get_inputs()}
            self._tokenizer = tok
            self._session = sess

    def embed_texts(self, texts: List[str], task_type: str = "RETRIEVAL_DOCUMENT") -> List[List[float]]:
        import numpy as np

        self._ensure_loaded()
        assert self._session is not None and self._tokenizer is not None

        # BGE models use a query instruction prefix for asymmetric passage retrieval
        if task_type == "RETRIEVAL_QUERY" and "bge" in self.repo_id.lower():
            prepared = [f"Represent this sentence for searching relevant passages: {t}" for t in texts]
        else:
            prepared = texts

        all_vecs: List[List[float]] = []
        for i in range(0, len(prepared), self.batch_size):
            batch = prepared[i : i + self.batch_size]
            encodings = self._tokenizer.encode_batch(batch)
            input_ids = np.array([e.ids for e in encodings], dtype=np.int64)
            attention_mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
            feeds = {}
            if "input_ids" in self._input_names:
                feeds["input_ids"] = input_ids
            if "attention_mask" in self._input_names:
                feeds["attention_mask"] = attention_mask
            if "token_type_ids" in self._input_names:
                feeds["token_type_ids"] = np.array([e.type_ids for e in encodings], dtype=np.int64)

            outputs = self._session.run(None, feeds)
            # CLS token pooling + L2 normalization
            cls_vecs = outputs[0][:, 0, :]
            norms = np.linalg.norm(cls_vecs, axis=1, keepdims=True)
            norms = np.maximum(norms, 1e-12)
            normed = (cls_vecs / norms).tolist()
            all_vecs.extend(normed)
        return all_vecs


_LEXICAL_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "does", "for",
    "from", "how", "i", "in", "is", "it", "me", "my", "of", "on", "or",
    "please", "tell", "that", "the", "this", "to", "what", "when", "where",
    "which", "who", "why", "with", "you", "your",
})


def _tokenize_lexical(text: str) -> set[str]:
    normalized = re.sub(r"['\u2019]s?\b", "", text.lower())
    raw = re.findall(r"[a-z0-9]+", normalized)
    filtered = [tok for tok in raw if tok not in _LEXICAL_STOPWORDS]
    tokens = filtered or raw
    # Include stripped trailing 's' variants so "snells" matches "snell's" -> "snell"
    out = set(tokens)
    for tok in tokens:
        if len(tok) > 3 and tok.endswith("s"):
            out.add(tok[:-1])
    return out


def _lexical_score(query: str, text: str) -> float:
    """Deterministic token-overlap fallback when no embedding API key is available."""
    q_tokens = _tokenize_lexical(query)
    if not q_tokens:
        return 0.0
    t_tokens = _tokenize_lexical(text)
    if not t_tokens:
        return 0.0
    overlap = len(q_tokens & t_tokens)
    return overlap / math.sqrt(len(q_tokens) * len(t_tokens))


def _write_cache_atomic(target: Path, vecs: List[List[float]]) -> None:
    """Atomically writes embedding vectors JSON to disk."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(target.parent),
            prefix=f".{target.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            json.dump(vecs, tmp)
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


class InMemoryVectorIndex:
    """Thread-safe in-memory vector index keyed by material_id with disk embedding cache."""

    def __init__(
        self,
        embedder: Optional[BaseEmbeddingProvider] = None,
        chunk_size: int = 1200,
        overlap: int = 200,
        cache_dir: Optional[Path | str] = DEFAULT_VECTOR_CACHE_DIR,
    ):
        self.embedder = embedder or OnnxEmbeddingProvider()
        self.chunk_size = chunk_size
        self.overlap = overlap
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._lock = threading.RLock()
        # material_id -> list of ChunkRecord
        self._by_material: Dict[str, List[ChunkRecord]] = {}
        # content_sha256 -> cached chunk embeddings (saves re-embedding identical PDFs)
        self._hash_cache: Dict[str, List[List[float]]] = {}
        # Per-material indexing lifecycle state ("indexing" | "ready" | "failed")
        self._indexing_status: Dict[str, str] = {}
        self._indexing_errors: Dict[str, str] = {}
        self._inflight: Dict[str, threading.Event] = {}
        # Incremented on delete_material so stale background jobs never resurrect deleted items
        self._delete_epoch: Dict[str, int] = {}

    def has_material(self, material_id: str) -> bool:
        with self._lock:
            return material_id in self._by_material

    def get_indexing_status(self, material_id: str) -> str:
        with self._lock:
            if material_id in self._indexing_status:
                return self._indexing_status[material_id]
            if material_id in self._by_material:
                return "ready"
            return "unknown"

    def get_indexing_error(self, material_id: str) -> Optional[str]:
        with self._lock:
            return self._indexing_errors.get(material_id)

    def get_chunk_count(self, material_id: str) -> Optional[int]:
        with self._lock:
            chunks = self._by_material.get(material_id)
            return len(chunks) if chunks is not None else None

    def mark_indexing(self, material_id: str) -> threading.Event:
        """Synchronously registers an in-flight indexing slot before background execution."""
        with self._lock:
            self._indexing_status[material_id] = "indexing"
            self._indexing_errors.pop(material_id, None)
            ev = self._inflight.get(material_id)
            if ev is None or ev.is_set():
                ev = threading.Event()
                self._inflight[material_id] = ev
            return ev

    def wait_for_material(self, material_id: str, timeout: Optional[float] = None) -> bool:
        """Waits for an in-flight indexing job on material_id to finish, if any."""
        with self._lock:
            ev = self._inflight.get(material_id)
        if ev is not None:
            ev.wait(timeout=timeout)
        return self.has_material(material_id)

    def delete_material(self, material_id: str) -> None:
        with self._lock:
            self._delete_epoch[material_id] = self._delete_epoch.get(material_id, 0) + 1
            self._by_material.pop(material_id, None)
            self._indexing_status.pop(material_id, None)
            self._indexing_errors.pop(material_id, None)
            ev = self._inflight.pop(material_id, None)
            if ev is not None:
                ev.set()

    def get_chunks(self, material_ids: Optional[List[str]] = None) -> List[ChunkRecord]:
        with self._lock:
            if material_ids is None:
                out: List[ChunkRecord] = []
                for chunks in self._by_material.values():
                    out.extend(chunks)
                return out
            out = []
            for mid in material_ids:
                out.extend(self._by_material.get(mid, []))
            return out

    def _compute_content_hash(self, text_content: str) -> str:
        key_prefix = f"{self.embedder.backend_name}:{self.chunk_size}:{self.overlap}:{self.embedder.output_dim}"
        return hashlib.sha256(
            f"{key_prefix}:{text_content}".encode("utf-8", errors="replace")
        ).hexdigest()

    def has_cached_embeddings(self, text_content: str, chunk_count: int) -> bool:
        """Checks whether embeddings for text_content are already in memory or disk cache."""
        if chunk_count <= 0:
            return True
        content_hash = self._compute_content_hash(text_content)
        with self._lock:
            cached = self._hash_cache.get(content_hash)
            if cached and len(cached) == chunk_count:
                return True
        if self.cache_dir:
            disk_file = self.cache_dir / f"{content_hash}.json"
            if disk_file.exists():
                return True
        return False

    def index_material(
        self,
        material_id: str,
        filename: str,
        text_content: str,
        precomputed_chunks: Optional[List[ChunkRecord]] = None,
        _owner_event: Optional[threading.Event] = None,
    ) -> List[ChunkRecord]:
        """Chunks and embeds a material into the vector index."""
        wait_event: Optional[threading.Event] = None
        with self._lock:
            if _owner_event is not None and _owner_event.is_set():
                # Cancelled by delete_material before background worker started
                return []

            if material_id in self._by_material:
                # If a pre-registered background slot existed, clear it cleanly
                if _owner_event is not None and self._inflight.get(material_id) is _owner_event:
                    self._inflight.pop(material_id, None)
                    _owner_event.set()
                return list(self._by_material[material_id])

            existing_ev = self._inflight.get(material_id)
            if existing_ev is not None and existing_ev is not _owner_event:
                wait_event = existing_ev
            else:
                if existing_ev is None:
                    existing_ev = threading.Event()
                    self._inflight[material_id] = existing_ev
                _owner_event = existing_ev
                self._indexing_status[material_id] = "indexing"
                self._indexing_errors.pop(material_id, None)
                start_epoch = self._delete_epoch.get(material_id, 0)

        if wait_event is not None:
            wait_event.wait()
            with self._lock:
                return list(self._by_material.get(material_id, []))

        try:
            chunks = (
                list(precomputed_chunks)
                if precomputed_chunks is not None
                else chunk_document_text(
                    material_id=material_id,
                    filename=filename,
                    text_content=text_content,
                    chunk_size=self.chunk_size,
                    overlap=self.overlap,
                )
            )
            if not chunks:
                with self._lock:
                    if self._delete_epoch.get(material_id, 0) != start_epoch:
                        return []
                    self._by_material[material_id] = []
                    self._indexing_status[material_id] = "ready"
                return []

            content_hash = self._compute_content_hash(text_content)

            with self._lock:
                cached_vecs = self._hash_cache.get(content_hash)

            if not cached_vecs and self.cache_dir:
                disk_file = self.cache_dir / f"{content_hash}.json"
                if disk_file.exists():
                    try:
                        loaded = json.loads(disk_file.read_text(encoding="utf-8"))
                        if isinstance(loaded, list) and len(loaded) == len(chunks):
                            cached_vecs = loaded
                            with self._lock:
                                self._hash_cache[content_hash] = loaded
                    except Exception:
                        cached_vecs = None

            error_msg: Optional[str] = None
            if cached_vecs and len(cached_vecs) == len(chunks):
                for ch, vec in zip(chunks, cached_vecs):
                    ch.embedding = vec
            elif self.embedder.is_available():
                try:
                    vecs = self.embedder.embed_texts(
                        [c.text for c in chunks],
                        task_type="RETRIEVAL_DOCUMENT",
                    )
                    for ch, vec in zip(chunks, vecs):
                        ch.embedding = vec
                    with self._lock:
                        self._hash_cache[content_hash] = vecs
                    if self.cache_dir:
                        _write_cache_atomic(self.cache_dir / f"{content_hash}.json", vecs)
                except Exception as exc:
                    error_msg = str(exc)
                    import sys
                    print(
                        f"[VectorIndex] Embedding failed for {filename}, falling back to lexical scoring: {exc}",
                        file=sys.stderr,
                        flush=True,
                    )

            with self._lock:
                if self._delete_epoch.get(material_id, 0) != start_epoch:
                    return []
                self._by_material[material_id] = chunks
                if error_msg:
                    self._indexing_status[material_id] = "failed"
                    self._indexing_errors[material_id] = error_msg
                else:
                    self._indexing_status[material_id] = "ready"
                return chunks
        except Exception as exc:
            with self._lock:
                if self._delete_epoch.get(material_id, 0) == start_epoch:
                    self._indexing_status[material_id] = "failed"
                    self._indexing_errors[material_id] = str(exc)
            raise
        finally:
            with self._lock:
                if self._inflight.get(material_id) is _owner_event:
                    self._inflight.pop(material_id, None)
            if _owner_event is not None:
                _owner_event.set()

    def search(
        self,
        query: str,
        material_ids: List[str],
        top_k: int = 6,
    ) -> List[RetrievedChunk]:
        """Maps query to top-k most similar chunks across the selected material_ids."""
        candidates = self.get_chunks(material_ids)
        if not candidates:
            return []

        all_have_embeddings = all(c.embedding is not None for c in candidates)
        query_vec: Optional[List[float]] = None
        backend = "lexical_fallback"

        if all_have_embeddings and self.embedder.is_available():
            try:
                query_vec = self.embedder.embed_texts([query], task_type="RETRIEVAL_QUERY")[0]
                backend = self.embedder.backend_name
            except Exception as exc:
                import sys
                print(
                    f"[VectorIndex] Query embedding failed, falling back to lexical scoring: {exc}",
                    file=sys.stderr,
                    flush=True,
                )

        scored: List[tuple[float, ChunkRecord]] = []
        for ch in candidates:
            if query_vec is not None and ch.embedding is not None:
                score = _dot(query_vec, ch.embedding)
            else:
                score = _lexical_score(query, ch.text)
            scored.append((score, ch))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            RetrievedChunk(chunk=ch, score=round(float(score), 6), rank=idx + 1, backend=backend)
            for idx, (score, ch) in enumerate(scored[:top_k])
        ]

    def lexical_search(
        self,
        query: str,
        material_ids: List[str],
        top_k: int = 3,
        min_score: float = 0.12,
    ) -> List[RetrievedChunk]:
        """Exact keyword/symbol overlap search to rescue terms missed by dense embeddings."""
        candidates = self.get_chunks(material_ids)
        if not candidates:
            return []
        scored = [(_lexical_score(query, ch.text), ch) for ch in candidates]
        scored = [(s, ch) for s, ch in scored if s >= min_score]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            RetrievedChunk(chunk=ch, score=round(float(s), 6), rank=idx + 1, backend="lexical_rescue")
            for idx, (s, ch) in enumerate(scored[:top_k])
        ]

    def get_adjacent_chunks(
        self,
        material_id: str,
        chunk_index: int,
        offsets: tuple[int, ...] = (1,),
    ) -> List[ChunkRecord]:
        """Returns immediate neighboring chunks (e.g., continuation across a chunk or page split)."""
        with self._lock:
            chunks = self._by_material.get(material_id, [])
            by_idx = {ch.chunk_index: ch for ch in chunks}
        return [by_idx[chunk_index + off] for off in offsets if (chunk_index + off) in by_idx]

    def get_chunks_for_pages(
        self,
        material_ids: List[str],
        page_numbers: Sequence[int],
        limit: int = 4,
    ) -> List[ChunkRecord]:
        """Returns chunks belonging to explicitly referenced PDF page numbers."""
        target = set(page_numbers)
        if not target:
            return []
        candidates = [ch for ch in self.get_chunks(material_ids) if ch.page_number in target]
        return candidates[:limit]
