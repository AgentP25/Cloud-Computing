import pytest
from sqlalchemy import inspect

import database as db
import load
from samples import OCTOBER, SEPTEMBER, write_cleaned


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")


def tables():
    engine = db.make_engine()
    try:
        return sorted(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_load_counts_rows_and_swaps_tables(tmp_path, database):
    write_cleaned(tmp_path, {"2026-09": SEPTEMBER, "2026-10": OCTOBER})
    assert load.load(tmp_path) == {"2026-09": len(SEPTEMBER), "2026-10": len(OCTOBER)}
    assert tables() == ["items", "monthly_stats", "prices", "shops"]  # no "_new" tables left behind


def test_second_load_replaces_the_data(tmp_path, database):
    write_cleaned(tmp_path, {"2026-09": SEPTEMBER, "2026-10": OCTOBER})
    load.load(tmp_path)
    assert load.load(tmp_path) == {"2026-09": len(SEPTEMBER), "2026-10": len(OCTOBER)}
    assert tables() == ["items", "monthly_stats", "prices", "shops"]
