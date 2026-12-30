"""Importing an AI helper must never redirect an existing database connection."""

import os
import runpy
from pathlib import Path

import pytest


@pytest.mark.parametrize("source", [
    "llm_gateway.py",
    "assesment_agent/question_gen_llm_service.py",
])
def test_ai_import_preserves_database_url(source, tmp_path, monkeypatch):
    root = tmp_path / "backend"
    module = root / source
    module.parent.mkdir(parents=True)
    module.write_bytes((Path(__file__).parents[1] / source).read_bytes())
    (tmp_path / ".env").write_text("DATABASE_URL=other-db\nGEMINI_API_KEY=example\n")
    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.setenv("DATABASE_URL", "isolated-db")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    namespace = runpy.run_path(str(module))
    read_keys = namespace.get("_load_keys") or namespace["_get_api_key"]
    read_keys()
    assert os.environ["DATABASE_URL"] == "isolated-db"
    assert os.environ["GEMINI_API_KEY"] == "example"
