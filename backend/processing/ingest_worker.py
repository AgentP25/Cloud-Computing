"""Runs the collector and the pipeline when an admin has asked for it on the status page.

Usage: python backend/processing/ingest_worker.py           check once (the worker's timer)
       python backend/processing/ingest_worker.py --watch   keep checking (for testing on a PC)

The website only leaves a note, _ingest_request.json, next to the raw files (on disk or in S3).
This program answers in _ingest_status.json, so the two never overwrite each other's file.
"""
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import process  # reads .env
import storage

MALAYSIA = timezone(timedelta(hours=8))
STEPS = ("collector/pricecatcher_collector.py", "processing/pipeline.py")


def now():
    return datetime.now(MALAYSIA).isoformat(timespec="seconds")


def run_steps():
    """Run the collector, then the pipeline. True if both succeeded."""
    for step in STEPS:
        if subprocess.run([sys.executable, str(process.ROOT / "backend" / step)], cwd=process.ROOT).returncode:
            return False
    return True


def check(run=run_steps):
    """Handle a waiting request. Returns True if there was one."""
    requested = storage.read_json(process.RAW, storage.INGEST_REQUEST).get("requested_at")
    status = storage.read_json(process.RAW, storage.INGEST_STATUS)
    if not requested or status.get("requested_at") == requested:
        return False
    status = {"requested_at": requested, "started_at": now()}
    storage.write_json(process.RAW, storage.INGEST_STATUS, status)
    ok = run()
    storage.write_json(process.RAW, storage.INGEST_STATUS, {**status, "finished_at": now(), "ok": ok})
    return True


def main():
    if "--watch" not in sys.argv:
        check()
        return
    print("Waiting for ingest requests from the admin page (press Ctrl+C to stop) ...")
    while True:
        check()
        time.sleep(5)


if __name__ == "__main__":
    main()
