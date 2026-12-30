"""Clean, load, then delete the raw files that are safely stored elsewhere.

Usage: python backend/processing/pipeline.py

A month's raw price file is deleted only if its cleaned file was written (and uploaded), the
database load finished, and the database holds exactly as many rows for that month.
If anything fails, nothing is deleted. The lookup files and _manifest.json are always kept.
Set DELETE_RAW_AFTER_PROCESSING=false to keep every raw file.
"""
import os
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import load
import process
import storage

MALAYSIA = timezone(timedelta(hours=8))


def cleanup(cleaned, loaded, manifest_before, delete):
    """Returns (deleted file names, {kept file name: reason})."""
    deleted, kept = [], {}
    for month, rows in cleaned.items():
        name = f"pricecatcher_{month}.parquet"
        manifest = storage.read_manifest(process.RAW)  # fresh, in case the collector just ran
        months = manifest.setdefault("months", {})
        before = manifest_before.get("months", {}).get(month, {})
        if not delete:
            kept[name] = "DELETE_RAW_AFTER_PROCESSING is false"
        elif rows == 0:
            kept[name] = "the cleaned file is empty"
        elif loaded.get(month) != rows:
            kept[name] = f"the database has {loaded.get(month)} rows, the cleaned file {rows}"
        elif months.get(month, {}).get("downloaded_at") != before.get("downloaded_at"):
            kept[name] = "the collector downloaded it again during this run"
        else:
            storage.delete_raw(process.RAW, name)
            months.setdefault(month, {}).update(
                raw_deleted=True, processed_at=datetime.now(MALAYSIA).isoformat(timespec="seconds"))
            storage.write_manifest(process.RAW, manifest)
            deleted.append(name)
    return deleted, kept


def refuse_to_lose_months(manifest, folder):
    """Stop if a month's raw file is gone and its cleaned file is missing too."""
    lost = [month for month, entry in manifest.get("months", {}).items()
            if entry.get("raw_deleted") and not (folder / f"prices_{month}.parquet").exists()]
    if lost:
        raise SystemExit(
            f"Cleaned files are missing for {', '.join(sorted(lost))}; loading now would remove them from "
            "the website. Nothing was changed. To download them again, delete their entries under "
            '"months" in _manifest.json and run the collector.')


def record_run(cleaned, loaded, outliers, deleted, kept):
    """Note this run in the manifest, for the admin status page."""
    manifest = storage.read_manifest(process.RAW)  # fresh, in case the collector just ran
    manifest["last_pipeline_run"] = {
        "at": datetime.now(MALAYSIA).isoformat(timespec="seconds"),
        "months_cleaned": list(cleaned),
        "rows_loaded": sum(loaded.values()),
        "outliers_dropped": sum(outliers.values()),
        "raw_deleted": deleted,
        "kept": kept,
    }
    storage.write_manifest(process.RAW, manifest)


@contextmanager
def only_one_run():
    """Stops the timed run and one asked for on the admin page from loading at the same time.

    The operating system releases the lock when the program ends, even if it crashes.
    """
    with open(os.path.join(tempfile.gettempdir(), "pricetracker-pipeline.lock"), "a") as file:
        try:
            if sys.platform == "win32":
                import msvcrt
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("Another pipeline run is in progress.") from None
        yield


def main():
    with only_one_run():
        run_pipeline()


def run_pipeline():
    delete = os.environ.get("DELETE_RAW_AFTER_PROCESSING", "true").strip().lower() != "false"
    manifest_before = storage.read_manifest(process.RAW)

    with storage.raw_folder(process.RAW) as raw, storage.work_folder(process.OUT) as out:
        outliers = {}
        cleaned = process.process(raw, out, outliers)

    with storage.processed_folder(process.OUT) as folder:
        refuse_to_lose_months(manifest_before, folder)
        loaded = load.load(folder)

    deleted, kept = cleanup(cleaned, loaded, manifest_before, delete)
    record_run(cleaned, loaded, outliers, deleted, kept)

    print("\nSummary")
    print(f"  months cleaned: {', '.join(cleaned) or 'none (no new raw files)'}")
    print(f"  outliers:       {sum(outliers.values()):,} rows dropped")
    print(f"  rows loaded:    {sum(loaded.values()):,} ({len(loaded)} months)")
    print(f"  raw deleted:    {', '.join(deleted) or 'none'}")
    for name, reason in kept.items():
        print(f"  kept {name}: {reason}")
    print("  always kept:    lookup_item.parquet, lookup_premise.parquet, _manifest.json")


if __name__ == "__main__":
    main()
