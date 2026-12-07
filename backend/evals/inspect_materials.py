"""
Phase 1: Material Ingestion & Context Budget Diagnostics.

Runs DocumentParser.parse on study documents (e.g., docs/Ncert_Light.pdf and
docs/Lakhmir_Singh_Light.pdf) and outputs per-page extraction statistics,
approximate token budgets, and potential parser/formula loss indicators.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from common import REPO_ROOT, ensure_paths_and_dotenv, split_parsed_pages

ensure_paths_and_dotenv()

from backend.material_agent.parser import DocumentParser  # noqa: E402

_GARBLED_CHAR_RE = re.compile(r"[\ufffd\x00-\x08\x0b\x0c\x0e-\x1f]")
_PDF_STUB_MARKER = "[PDF contains images or scanned pages with no extractable text."


def inspect_file(file_path: Path, sample_chars: int = 240) -> dict:
    """Parses one file via DocumentParser and returns structured diagnostics."""
    content_bytes = file_path.read_bytes()
    extracted_text, reported_pages = DocumentParser.parse(file_path.name, content_bytes)

    is_stub = _PDF_STUB_MARKER in extracted_text or extracted_text.startswith("[Error parsing PDF:")
    pages_map = {} if is_stub else split_parsed_pages(extracted_text)

    non_empty_pages = [p for p, body in pages_map.items() if len(body.strip()) > 0]
    missing_pages = [p for p in range(1, reported_pages + 1) if p not in pages_map]

    garbled_count = len(_GARBLED_CHAR_RE.findall(extracted_text))
    total_chars = len(extracted_text)
    approx_tokens = max(1, total_chars // 4) if total_chars else 0

    page_summaries = []
    for p in range(1, reported_pages + 1):
        body = pages_map.get(p, "")
        snippet = re.sub(r"\s+", " ", body)[:sample_chars]
        page_summaries.append(
            {
                "page": p,
                "chars": len(body),
                "approx_tokens": len(body) // 4,
                "empty": len(body.strip()) == 0,
                "snippet": snippet,
            }
        )

    return {
        "filename": file_path.name,
        "path": str(file_path),
        "file_size_bytes": len(content_bytes),
        "reported_pages": reported_pages,
        "extracted_non_empty_pages": len(non_empty_pages),
        "missing_or_empty_pages": missing_pages,
        "page_coverage_ratio": round(len(non_empty_pages) / max(1, reported_pages), 4),
        "total_chars": total_chars,
        "approx_tokens": approx_tokens,
        "garbled_char_count": garbled_count,
        "is_stub_or_error": is_stub,
        "pages": page_summaries,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect Material AI document parsing quality.")
    parser.add_argument(
        "paths",
        nargs="*",
        default=[
            str(REPO_ROOT / "docs" / "Ncert_Light.pdf"),
            str(REPO_ROOT / "docs" / "Lakhmir_Singh_Light.pdf"),
        ],
        help="Document paths to inspect.",
    )
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / "backend" / "evals" / "reports" / "parser_diagnostics.json"),
        help="Optional JSON report output path.",
    )
    args = parser.parse_args()

    results = []
    combined_tokens = 0
    for raw_path in args.paths:
        p = Path(raw_path)
        if not p.exists():
            print(f"[WARN] File not found: {p}", file=sys.stderr)
            continue
        diag = inspect_file(p)
        results.append(diag)
        combined_tokens += diag["approx_tokens"]

        print(f"=== {diag['filename']} ===")
        print(
            f"  Pages: {diag['extracted_non_empty_pages']}/{diag['reported_pages']} "
            f"(coverage={diag['page_coverage_ratio']:.1%}, missing={diag['missing_or_empty_pages']})"
        )
        print(
            f"  Size: {diag['total_chars']:,} chars (~{diag['approx_tokens']:,} tokens) | "
            f"Garbled chars: {diag['garbled_char_count']} | Stub/Error: {diag['is_stub_or_error']}"
        )
        for ps in diag["pages"][:3]:
            print(f"    [Page {ps['page']}] ({ps['chars']} chars) {ps['snippet'][:120]}...")

    print(f"\nCombined context if all documents loaded together: ~{combined_tokens:,} tokens")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"documents": results, "combined_approx_tokens": combined_tokens}, indent=2), encoding="utf-8")
    print(f"Saved diagnostics to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
