from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config
from app.infrastructure.clock import clock
from app.infrastructure.persistence.importer import import_dataset
from app.infrastructure.persistence.listing_repo import ListingRepository
from app.infrastructure.persistence.db import Database


@pytest.fixture
def temp_db(tmp_path: Path):
    db_file = tmp_path / "test_gofind.db"
    database = Database(db_file)
    database.init_schema()
    clock.set_override("2026-12-16T14:00:00+07:00")
    yield database
    clock.set_override(None)


@pytest.fixture
def seeded_db(temp_db: Database):
    sample = json.loads(config.SAMPLE_DATA_PATH.read_text(encoding="utf-8"))
    import_dataset(sample, mode="replace", database=temp_db)
    return temp_db


@pytest.fixture
def seeded_repo(seeded_db: Database):
    return ListingRepository(seeded_db)
