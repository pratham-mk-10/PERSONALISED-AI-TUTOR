"""
Blind Paraphrased & Combined-Corpus Stress Test for Pure Vector RAG (Zero LLM Calls).

Evaluates generalization on noisy, paraphrased student queries (minimal keyword overlap)
across both:
  1) Single-book pool: Ncert_Light.pdf (65 chunks)
  2) Combined-book pool: Ncert_Light.pdf + Lakhmir_Singh_Light.pdf (422 chunks)
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Set, Tuple

from common import REPO_ROOT, ensure_paths_and_dotenv

ensure_paths_and_dotenv()

from backend.material_agent.parser import DocumentParser  # noqa: E402
from backend.material_agent.vector_store import InMemoryVectorIndex  # noqa: E402


def _eval_pool(
    vector_index: InMemoryVectorIndex,
    pool_name: str,
    material_ids: List[str],
    in_scope: List[dict],
    out_of_scope: List[dict],
    target_fn,
    top_k: int = 6,
) -> dict:
    rows = []
    for case in in_scope:
        targets: Set[Tuple[str, int]] = target_fn(case)
        t0 = time.perf_counter()
        results = vector_index.search(case["query"], material_ids=material_ids, top_k=top_k)
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)

        hits = [r for r in results if (r.chunk.filename, r.chunk.page_number) in targets]
        r1 = 1.0 if any((r.chunk.filename, r.chunk.page_number) in targets for r in results[:1]) else 0.0
        r3 = 1.0 if any((r.chunk.filename, r.chunk.page_number) in targets for r in results[:3]) else 0.0
        rk = 1.0 if hits else 0.0
        mrr = round(1.0 / hits[0].rank, 3) if hits else 0.0
        prec = round(len(hits) / max(1, len(results)), 3)
        top1_score = results[0].score if results else 0.0

        rows.append(
            {
                "id": case["id"],
                "recall_at_1": r1,
                "recall_at_3": r3,
                "recall_at_k": rk,
                "precision_at_k": prec,
                "mrr": mrr,
                "top1_score": top1_score,
                "latency_ms": latency_ms,
                "top_hits": [
                    f"{r.chunk.filename.replace('_Light.pdf', '')}:p{r.chunk.page_number}({r.score:.3f})"
                    for r in results[:3]
                ],
            }
        )

    oos_rows = []
    for case in out_of_scope:
        results = vector_index.search(case["query"], material_ids=material_ids, top_k=top_k)
        oos_rows.append(
            {
                "id": case["id"],
                "top1_score": results[0].score if results else 0.0,
                "top1_hit": (
                    f"{results[0].chunk.filename.replace('_Light.pdf', '')}:p{results[0].chunk.page_number}"
                    if results
                    else "none"
                ),
            }
        )

    n = len(rows)
    return {
        "pool": pool_name,
        "chunk_count": len(vector_index.get_chunks(material_ids)),
        "recall_at_1": round(sum(r["recall_at_1"] for r in rows) / n, 3),
        "recall_at_3": round(sum(r["recall_at_3"] for r in rows) / n, 3),
        "recall_at_k": round(sum(r["recall_at_k"] for r in rows) / n, 3),
        "precision_at_k": round(sum(r["precision_at_k"] for r in rows) / n, 3),
        "mrr": round(sum(r["mrr"] for r in rows) / n, 3),
        "in_scope_mean_top1": round(sum(r["top1_score"] for r in rows) / n, 3),
        "in_scope_min_top1": min(r["top1_score"] for r in rows),
        "oos_mean_top1": round(sum(r["top1_score"] for r in oos_rows) / len(oos_rows), 3),
        "oos_max_top1": max(r["top1_score"] for r in oos_rows),
        "in_scope_rows": rows,
        "oos_rows": oos_rows,
    }


def main() -> int:
    dataset = json.loads((REPO_ROOT / "backend" / "evals" / "stress_rag_dataset.json").read_text(encoding="utf-8"))
    vector_index = InMemoryVectorIndex(cache_dir=REPO_ROOT / "backend" / "cache" / "vectors")

    for fn in ("Ncert_Light.pdf", "Lakhmir_Singh_Light.pdf"):
        txt, _ = DocumentParser.parse(fn, (REPO_ROOT / "docs" / fn).read_bytes())
        vector_index.index_material(fn, fn, txt)

    single_res = _eval_pool(
        vector_index,
        "Single Book (Ncert_Light.pdf)",
        ["Ncert_Light.pdf"],
        dataset["in_scope_queries"],
        dataset["out_of_scope_queries"],
        lambda c: {("Ncert_Light.pdf", p) for p in c["ncert_pages"]},
        top_k=6,
    )
    combined_res = _eval_pool(
        vector_index,
        "Combined Pool (NCERT + Lakhmir Singh)",
        ["Ncert_Light.pdf", "Lakhmir_Singh_Light.pdf"],
        dataset["in_scope_queries"],
        dataset["out_of_scope_queries"],
        lambda c: {(fn, p) for fn, p in c["combined_targets"]},
        top_k=6,
    )

    lines = ["# Blind Paraphrased & Combined-Corpus Pure RAG Stress Test (Zero LLM Calls)", ""]
    for res in (single_res, combined_res):
        lines.extend([
            f"## {res['pool']} ({res['chunk_count']} chunks)",
            f"- **Recall@1**: {res['recall_at_1']:.1%}",
            f"- **Recall@3**: {res['recall_at_3']:.1%}",
            f"- **Recall@6**: {res['recall_at_k']:.1%}",
            f"- **Precision@6**: {res['precision_at_k']:.1%}",
            f"- **MRR**: {res['mrr']:.3f}",
            f"- **Top-1 Similarity (In-Scope vs. OOS)**: In-Scope mean={res['in_scope_mean_top1']:.3f} (min={res['in_scope_min_top1']:.3f}) | OOS mean={res['oos_mean_top1']:.3f} (max={res['oos_max_top1']:.3f})",
            "",
            "| ID | R@1 | R@3 | R@6 | MRR | Top-1 Score | Top-3 Vector Matches |",
            "|---|---:|---:|---:|---:|---:|---|",
        ])
        for r in res["in_scope_rows"]:
            lines.append(
                f"| {r['id']} | {r['recall_at_1']:.0%} | {r['recall_at_3']:.0%} | {r['recall_at_k']:.0%} | "
                f"{r['mrr']:.2f} | {r['top1_score']:.3f} | {', '.join(r['top_hits'])} |"
            )
        lines.extend(["", "**Out-of-Scope / Related-Domain Traps**", "| ID | Top-1 Score | Top-1 Match |", "|---|---:|---|"])
        for o in res["oos_rows"]:
            lines.append(f"| {o['id']} | {o['top1_score']:.3f} | {o['top1_hit']} |")
        lines.append("")

    md = "\n".join(lines)
    out_dir = REPO_ROOT / "backend" / "evals" / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "stress_rag_report.md").write_text(md, encoding="utf-8")
    (out_dir / "stress_rag_report.json").write_text(
        json.dumps({"single": single_res, "combined": combined_res}, indent=2), encoding="utf-8"
    )
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
