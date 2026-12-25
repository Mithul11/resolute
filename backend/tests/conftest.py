from __future__ import annotations

import json
from pathlib import Path

import pytest

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


@pytest.fixture
def sample_bytes() -> bytes:
    return (SAMPLES / "statement.csv").read_bytes()


@pytest.fixture
def expected() -> dict:
    return json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def no_real_database(monkeypatch):
    """Tests never touch the database in .env. Postgres tests use TEST_DATABASE_URL only."""
    monkeypatch.setenv("DATABASE_URL", "")


@pytest.fixture
def store(tmp_path):
    """A SQLite file store: a fresh engine on the same file acts like a restarted program."""
    from resolute.db import Store
    return Store.connect(f"sqlite:///{tmp_path / 'resolute.db'}")
