from datetime import date, datetime

import pytest

import pricecatcher_collector as collector


class FakeStore:
    def __init__(self, *files):
        self.files = set(files)

    def exists(self, name):
        return name in self.files

    def read_json(self, name):
        return {}


def make(*files):
    return collector.Collector(collector.Config(), store=FakeStore(*files), session=object())


def test_target_months_before_the_24th():
    cfg = collector.Config(check_start_day=24)
    months = collector.target_months(date(2026, 1, 23), cfg)
    assert months == [("2025-10", False), ("2025-11", False), ("2025-12", False)]


def test_target_months_from_the_24th():
    months = collector.target_months(date(2026, 1, 24), collector.Config(check_start_day=24))
    assert months[-1] == ("2026-01", True) and len(months) == 4


def test_current_month_from_the_1st_by_default(monkeypatch):
    monkeypatch.delenv("PC_CHECK_START_DAY", raising=False)
    assert collector.target_months(date(2026, 1, 1), collector.Config())[-1] == ("2026-01", True)


def test_current_month_is_fetched_again_when_it_changes(monkeypatch):
    fetched = []
    monkeypatch.setattr(collector, "remote_info", lambda *args: {"etag": "new", "last_modified": ""})
    monkeypatch.setattr(collector, "download", lambda session, url, dest, timeout: fetched.append(url) or 1)
    monkeypatch.setattr(collector, "validate_month_file",
                        lambda path, key: {"rows": 1, "min_date": "2026-09-01", "max_date": "2026-09-09"})
    job = make(NAME)
    job.store.upload = lambda local, name: None
    job.store.describe = lambda name: name
    job.manifest["months"]["2026-09"] = {"etag": "old", "status": "partial"}
    job.collect_month("2026-09", True, datetime.fromisoformat("2026-09-10T13:00:00"))
    assert len(fetched) == 1


NAME = "pricecatcher_2026-09.parquet"


def have(entry, today, *files):
    return make(*files)._have("2026-09", NAME, entry, datetime.fromisoformat(today))


def deleted(status, downloaded_at):
    return {"raw_deleted": True, "status": status, "downloaded_at": downloaded_at}


def test_a_stored_file_is_there():
    assert have(None, "2026-10-05", NAME)


def test_a_missing_file_is_not_there():
    assert not have(None, "2026-10-05")
    assert not have({"status": "final"}, "2026-10-05")


def test_a_cleaned_and_deleted_file_counts_as_there():
    assert have(deleted("final", "2026-10-01T12:30:00"), "2026-10-05")
    assert have(deleted("partial", "2026-09-25T12:30:00"), "2026-09-28")  # month not over yet


@pytest.mark.parametrize("downloaded_at, there", [
    ("2026-09-25T12:30:00", False),  # downloaded before the month ended: fetch the complete month
    ("2026-10-02T12:30:00", True),   # already fetched again after it ended
])
def test_partial_month_that_has_ended(downloaded_at, there):
    assert have(deleted("partial", downloaded_at), "2026-10-05") is there
