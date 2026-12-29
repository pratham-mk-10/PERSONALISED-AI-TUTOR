"""Shared setup and helper utilities for Material AI RAG evaluations."""

from __future__ import annotations

import logging
import os
import re
import sys
import types
from pathlib import Path

logging.getLogger("pypdf").setLevel(logging.ERROR)

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"


def ensure_paths_and_dotenv() -> None:
    """Adds repo/backend paths to sys.path and provides a minimal dotenv fallback if missing."""
    for p in (str(BACKEND_ROOT), str(REPO_ROOT)):
        if p not in sys.path:
            sys.path.insert(0, p)

    try:
        import dotenv  # noqa: F401
    except ModuleNotFoundError:
        stub = types.ModuleType("dotenv")

        def _load_dotenv(dotenv_path=None, override: bool = False, **_kwargs) -> bool:
            if not dotenv_path:
                return False
            path = Path(dotenv_path)
            if not path.exists():
                return False
            for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if override or key not in os.environ:
                    os.environ[key] = val
            return True

        stub.load_dotenv = _load_dotenv
        sys.modules["dotenv"] = stub


PAGE_HEADER_RE = re.compile(r"---\s*\[Page\s+(\d+)\]\s*---")


def split_parsed_pages(extracted_text: str) -> dict[int, str]:
    """Splits DocumentParser PDF output into {page_number: page_body}."""
    matches = list(PAGE_HEADER_RE.finditer(extracted_text))
    if not matches:
        return {1: extracted_text}

    pages: dict[int, str] = {}
    for idx, m in enumerate(matches):
        page_num = int(m.group(1))
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(extracted_text)
        pages[page_num] = extracted_text[start:end].strip()
    return pages
