"""
Pure RAG Vector-Mapping Custom Test Runner (Zero LLM Generation Calls).

Tests ONLY the retrieval / vector-mapping stage:
  Document -> Chunks -> Embeddings -> Cosine Similarity Top-k Mapping

For any custom file(s) or pasted notes + custom query (or interactive loop),
displays:
  - Total chunks indexed
  - Top-k mapped chunks with cosine similarity score, PDF page, filename, and chunk text
  - Score margin / threshold diagnostics (top-1 score, top-1 vs top-k spread)
  - Optional Recall@k, Precision@k, MRR if --expected-page or --expected-text is given

Examples:
  py -3.14 backend/evals/custom_test_run.py --files docs/Ncert_Light.pdf --query "why does a pencil look bent in water?"
  py -3.14 backend/evals/custom_test_run.py --files docs/Ncert_Light.pdf --interactive
  py -3.14 backend/evals/custom_test_run.py --files docs/Ncert_Light.pdf --query "focal length of convex mirror" --expected-page 11
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import List, Optional

from common import REPO_ROOT, ensure_paths_and_dotenv

ensure_paths_and_dotenv()

from backend.material_agent.parser import DocumentParser  # noqa: E402
from backend.material_agent.vector_store import InMemoryVectorIndex  # noqa: E402


def _run_rag_lookup(
    vector_index: InMemoryVectorIndex,
    material_ids: List[str],
    query: str,
    top_k: int,
    min_score: float,
    expected_pages: List[int],
    expected_text: str,
    full_text: bool,
) -> dict:
    t0 = time.perf_counter()
    results = vector_index.search(query=query, material_ids=material_ids, top_k=top_k)
    latency_ms = round((time.perf_counter() - t0) * 1000, 1)

    backend = results[0].backend if results else "none"
    top1_score = results[0].score if results else 0.0
    above_threshold = [r for r in results if r.score >= min_score]

    print(f"\n=== Query: {query} ===")
    print(
        f"Backend: {backend} | Top-1 Score: {top1_score:.4f} | "
        f"Chunks >= {min_score:.2f}: {len(above_threshold)}/{len(results)} | "
        f"Search Latency: {latency_ms} ms"
    )

    mapped_rows = []
    for item in results:
        ch = item.chunk
        page_hit = bool(expected_pages and ch.page_number in expected_pages)
        text_hit = bool(expected_text and expected_text.lower() in ch.text.lower())
        flags = []
        if page_hit:
            flags.append("PAGE_HIT")
        if text_hit:
            flags.append("TEXT_HIT")
        flag_str = f" [{' | '.join(flags)}]" if flags else ""

        print(
            f"  #{item.rank} | score={item.score:.4f} | "
            f"{ch.filename} | PDF Page {ch.page_number} | {ch.chunk_id}{flag_str}"
        )
        preview = ch.text.strip() if full_text else " ".join(ch.text.split())[:220]
        print(f"      {preview}{'...' if not full_text and len(ch.text) > 220 else ''}")

        mapped_rows.append(
            {
                "rank": item.rank,
                "score": item.score,
                "chunk_id": ch.chunk_id,
                "filename": ch.filename,
                "page_number": ch.page_number,
                "page_hit": page_hit if expected_pages else None,
                "text_hit": text_hit if expected_text else None,
                "text_preview": " ".join(ch.text.split())[:300],
            }
        )

    metrics = {}
    if expected_pages:
        hits = [r for r in mapped_rows if r["page_hit"]]
        metrics["page_recall_at_k"] = 1.0 if hits else 0.0
        metrics["page_precision_at_k"] = round(len(hits) / max(1, len(mapped_rows)), 3)
        metrics["page_mrr"] = round(1.0 / hits[0]["rank"], 3) if hits else 0.0
        print(
            f"\nPage Mapping Metrics -> Recall@{top_k}: {metrics['page_recall_at_k']:.0%} | "
            f"Precision@{top_k}: {metrics['page_precision_at_k']:.1%} | MRR: {metrics['page_mrr']:.3f}"
        )

    if expected_text:
        t_hits = [r for r in mapped_rows if r["text_hit"]]
        metrics["text_recall_at_k"] = 1.0 if t_hits else 0.0
        metrics["text_mrr"] = round(1.0 / t_hits[0]["rank"], 3) if t_hits else 0.0
        print(
            f"Text Mapping Metrics -> Recall@{top_k}: {metrics['text_recall_at_k']:.0%} | "
            f"MRR: {metrics['text_mrr']:.3f}"
        )

    return {
        "query": query,
        "backend": backend,
        "latency_ms": latency_ms,
        "top1_score": top1_score,
        "chunks_above_threshold": len(above_threshold),
        "metrics": metrics,
        "mapped_chunks": mapped_rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Test pure RAG vector mapping on custom inputs (no LLM calls).")
    parser.add_argument("--files", nargs="*", default=[], help="Paths to study materials (.pdf, .txt, .md, .docx).")
    parser.add_argument("--text", default="", help="Optional inline text notes to index as custom_notes.txt.")
    parser.add_argument("--query", action="append", default=[], help="Custom search query (repeatable).")
    parser.add_argument("--interactive", action="store_true", help="Enter interactive query loop after indexing.")
    parser.add_argument("--top-k", type=int, default=6, help="Number of top vector chunks to return.")
    parser.add_argument("--min-score", type=float, default=0.55, help="Similarity threshold indicator.")
    parser.add_argument("--expected-page", type=int, action="append", default=[], help="Optional ground-truth PDF page.")
    parser.add_argument("--expected-text", default="", help="Optional substring expected inside retrieved chunks.")
    parser.add_argument("--full-text", action="store_true", help="Print full chunk text instead of 220-char preview.")
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / "backend" / "evals" / "reports" / "custom_rag_report.json"),
    )
    args = parser.parse_args()

    if not args.files and not args.text:
        print("Error: provide at least one --files path or --text inline study note.", file=sys.stderr)
        return 2

    if not args.query and not args.interactive:
        print("Error: provide at least one --query or pass --interactive.", file=sys.stderr)
        return 2

    vector_index = InMemoryVectorIndex(cache_dir=REPO_ROOT / "backend" / "cache" / "vectors")
    material_ids: List[str] = []

    for idx, raw_path in enumerate(args.files, start=1):
        p = Path(raw_path)
        if not p.is_absolute():
            p = REPO_ROOT / raw_path
        if not p.exists():
            print(f"Error: file not found: {p}", file=sys.stderr)
            return 2

        text, page_count = DocumentParser.parse(p.name, p.read_bytes())
        mid = f"custom_mat_{idx}"
        chunks = vector_index.index_material(mid, p.name, text)
        material_ids.append(mid)
        embedded = sum(1 for c in chunks if c.embedding is not None)
        print(
            f"Indexed {p.name} -> id={mid} | pages={page_count} | "
            f"chars={len(text):,} | chunks={len(chunks)} (embedded={embedded})"
        )

    if args.text.strip():
        mid = f"custom_mat_{len(material_ids) + 1}"
        chunks = vector_index.index_material(mid, "custom_notes.txt", args.text)
        material_ids.append(mid)
        embedded = sum(1 for c in chunks if c.embedding is not None)
        print(f"Indexed custom_notes.txt -> id={mid} | chars={len(args.text):,} | chunks={len(chunks)} (embedded={embedded})")

    results = [
        _run_rag_lookup(
            vector_index,
            material_ids,
            q,
            top_k=args.top_k,
            min_score=args.min_score,
            expected_pages=args.expected_page,
            expected_text=args.expected_text,
            full_text=args.full_text,
        )
        for q in args.query
    ]

    if args.interactive:
        print("\nInteractive RAG Vector-Mapping Mode. Type a query and press Enter (or 'exit' to quit).")
        while True:
            try:
                q = input("\nQuery> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not q or q.lower() in {"exit", "quit", "q"}:
                break
            results.append(
                _run_rag_lookup(
                    vector_index,
                    material_ids,
                    q,
                    top_k=args.top_k,
                    min_score=args.min_score,
                    expected_pages=args.expected_page,
                    expected_text=args.expected_text,
                    full_text=args.full_text,
                )
            )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"materials": material_ids, "results": results}, indent=2), encoding="utf-8")
    print(f"\nSaved custom RAG report to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
