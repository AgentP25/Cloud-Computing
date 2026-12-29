import json

import pytest

import pipeline
import process

NAME = "pricecatcher_2026-09.parquet"
BEFORE = {"months": {"2026-09": {"downloaded_at": "2026-10-01T12:30:00", "status": "final"}}}


@pytest.fixture
def raw(tmp_path, monkeypatch):
    """A raw folder with one month's file and its manifest."""
    monkeypatch.setattr(process, "RAW", tmp_path)
    (tmp_path / NAME).write_bytes(b"raw data")
    (tmp_path / "_manifest.json").write_text(json.dumps(BEFORE))
    return tmp_path


def manifest(folder):
    return json.loads((folder / "_manifest.json").read_text())


@pytest.mark.parametrize("cleaned, loaded, delete, reason", [
    (100, 99, True, "the database has 99 rows, the cleaned file 100"),
    (0, 0, True, "the cleaned file is empty"),
    (100, 100, False, "DELETE_RAW_AFTER_PROCESSING is false"),
])
def test_raw_file_is_kept(raw, cleaned, loaded, delete, reason):
    result = pipeline.cleanup({"2026-09": cleaned}, {"2026-09": loaded}, BEFORE, delete)
    assert result == ([], {NAME: reason})
    assert (raw / NAME).exists() and manifest(raw) == BEFORE


def test_kept_when_downloaded_again_during_the_run(raw):
    (raw / "_manifest.json").write_text(json.dumps({"months": {"2026-09": {"downloaded_at": "later"}}}))
    deleted, kept = pipeline.cleanup({"2026-09": 100}, {"2026-09": 100}, BEFORE, True)
    assert not deleted and "downloaded it again" in kept[NAME]
    assert (raw / NAME).exists()


def test_deleted_and_marked_when_everything_matches(raw):
    assert pipeline.cleanup({"2026-09": 100}, {"2026-09": 100}, BEFORE, True) == ([NAME], {})
    assert not (raw / NAME).exists()
    entry = manifest(raw)["months"]["2026-09"]
    assert entry["raw_deleted"] is True and entry["processed_at"] and entry["status"] == "final"


def test_refuses_to_lose_a_month(tmp_path):
    # Neither the raw file (marked deleted) nor the cleaned file is there.
    gone = {"months": {"2026-09": {"raw_deleted": True}}}
    with pytest.raises(SystemExit, match="2026-09"):
        pipeline.refuse_to_lose_months(gone, tmp_path)
    (tmp_path / "prices_2026-09.parquet").write_bytes(b"cleaned")
    pipeline.refuse_to_lose_months(gone, tmp_path)  # the cleaned file is enough


def test_run_is_recorded(raw):
    pipeline.record_run({"2026-09": 100}, {"2026-09": 100}, {"2026-09": 3}, [NAME], {})
    found = manifest(raw)
    assert found["months"] == BEFORE["months"]  # nothing else is lost
    run = found["last_pipeline_run"]
    assert (run["months_cleaned"], run["rows_loaded"], run["outliers_dropped"], run["raw_deleted"]) == (
        ["2026-09"], 100, 3, [NAME])
