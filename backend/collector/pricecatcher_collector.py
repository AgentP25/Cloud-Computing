"""
PriceCatcher data collector (CSC3074 Cloud Computing project).

Downloads OpenDOSM PriceCatcher files and stores the raw copies in S3
(or a local folder when testing). It does not clean or analyse the data.

What one run does:
  1. Backfill: makes sure the last MONTHS_BACK *completed* months are stored.
  2. Current month: from CHECK_START_DAY (default the 24th) onwards, checks
     whether this month's file is available. If not, the next run tries again,
     and so on until it gets it. Once stored, it stops checking.
  3. A month stored before it ended is marked "partial". After the month ends,
     step 1 re-downloads it once to get the final, complete version.
  4. Refreshes the item and premise lookup tables when they change.

State is kept in a small manifest JSON next to the data, so the job can run
daily (cron / systemd timer) and only downloads what is new or changed.

Source files (https://open.dosm.gov.my/data-catalogue/pricecatcher):
  {BASE_URL}/pricecatcher_YYYY-MM.parquet
  {BASE_URL}/lookup_item.parquet
  {BASE_URL}/lookup_premise.parquet
"""

from __future__ import annotations

import argparse
import calendar
import json
import logging
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger("pricecatcher")

MYT = ZoneInfo("Asia/Kuala_Lumpur")

PRICE_COLUMNS = {"date", "premise_code", "item_code", "price"}
LOOKUPS = {
    "lookup_item": {"item_code", "item", "unit", "item_group", "item_category"},
    "lookup_premise": {"premise_code", "premise", "address", "premise_type", "state", "district"},
}


# --------------------------------------------------------------------------
# Configuration (all from environment variables, so nothing is hard-coded)
# --------------------------------------------------------------------------
def _env(name: str, default: str):
    return field(default_factory=lambda: os.environ.get(name, default))


def _env_int(name: str, default: int):
    return field(default_factory=lambda: int(os.environ.get(name, default)))


@dataclass
class Config:
    base_url: str = _env("PC_BASE_URL", "https://storage.data.gov.my/pricecatcher")
    storage: str = _env("PC_STORAGE", "s3")               # "s3" or "local"
    s3_bucket: str = _env("S3_BUCKET", "")
    prefix: str = _env("PC_PREFIX", "raw/pricecatcher")
    local_dir: str = _env("PC_LOCAL_DIR", "./data")
    months_back: int = _env_int("PC_MONTHS_BACK", 3)
    check_start_day: int = _env_int("PC_CHECK_START_DAY", 24)
    final_grace_days: int = _env_int("PC_FINAL_GRACE_DAYS", 7)
    cw_namespace: str = _env("PC_CW_NAMESPACE", "")        # e.g. "PriceTracker"; empty = off
    aws_region: str = _env("AWS_REGION", "ap-south-1")
    timeout: int = _env_int("PC_HTTP_TIMEOUT", 60)


# --------------------------------------------------------------------------
# Month helpers
# --------------------------------------------------------------------------
def month_key(y: int, m: int) -> str:
    return f"{y:04d}-{m:02d}"


def add_months(y: int, m: int, delta: int) -> tuple[int, int]:
    idx = y * 12 + (m - 1) + delta
    return idx // 12, idx % 12 + 1


def month_end(key: str) -> date:
    y, m = map(int, key.split("-"))
    return date(y, m, calendar.monthrange(y, m)[1])


def target_months(today: date, cfg: Config) -> list[tuple[str, bool]]:
    """Return [(month_key, is_current_month)] that this run should handle."""
    targets = []
    for back in range(cfg.months_back, 0, -1):              # oldest first
        y, m = add_months(today.year, today.month, -back)
        targets.append((month_key(y, m), False))
    if today.day >= cfg.check_start_day:
        targets.append((month_key(today.year, today.month), True))
    return targets


# --------------------------------------------------------------------------
# Storage: S3 in the cloud, a local folder for development
# --------------------------------------------------------------------------
class LocalStore:
    def __init__(self, root: str, prefix: str):
        self.root = Path(root) / prefix
        self.root.mkdir(parents=True, exist_ok=True)

    def exists(self, name: str) -> bool:
        return (self.root / name).exists()

    def upload(self, local_path: str, name: str) -> None:
        dest = self.root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local_path, dest)

    def read_json(self, name: str) -> dict:
        p = self.root / name
        return json.loads(p.read_text()) if p.exists() else {}

    def write_json(self, name: str, data: dict) -> None:
        (self.root / name).write_text(json.dumps(data, indent=2, sort_keys=True))

    def describe(self, name: str) -> str:
        return str(self.root / name)


class S3Store:
    def __init__(self, bucket: str, prefix: str, region: str):
        import boto3                     # imported here so local mode needs no AWS setup
        from botocore.exceptions import ClientError
        if not bucket:
            raise SystemExit("S3_BUCKET is not set")
        # Credentials come from the EC2 instance role; no access keys in code.
        self.s3 = boto3.client("s3", region_name=region)
        self.ClientError = ClientError
        self.bucket, self.prefix = bucket, prefix.strip("/")

    def _key(self, name: str) -> str:
        return f"{self.prefix}/{name}"

    def exists(self, name: str) -> bool:
        try:
            self.s3.head_object(Bucket=self.bucket, Key=self._key(name))
            return True
        except self.ClientError as e:
            if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    def upload(self, local_path: str, name: str) -> None:
        self.s3.upload_file(local_path, self.bucket, self._key(name),
                            ExtraArgs={"ServerSideEncryption": "AES256"})

    def read_json(self, name: str) -> dict:
        try:
            obj = self.s3.get_object(Bucket=self.bucket, Key=self._key(name))
            return json.loads(obj["Body"].read())
        except self.ClientError as e:
            if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
                return {}
            raise

    def write_json(self, name: str, data: dict) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=self._key(name),
                           Body=json.dumps(data, indent=2, sort_keys=True).encode(),
                           ContentType="application/json", ServerSideEncryption="AES256")

    def describe(self, name: str) -> str:
        return f"s3://{self.bucket}/{self._key(name)}"


def make_store(cfg: Config):
    if cfg.storage == "local":
        return LocalStore(cfg.local_dir, cfg.prefix)
    return S3Store(cfg.s3_bucket, cfg.prefix, cfg.aws_region)


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def make_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=4, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=("HEAD", "GET"))
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://", HTTPAdapter(max_retries=retry))
    s.headers["User-Agent"] = "csc3074-pricecatcher-collector/1.0"
    return s


def remote_info(session: requests.Session, url: str, timeout: int) -> dict | None:
    """HEAD the file. Returns None if it is not published yet (404/403)."""
    r = session.head(url, timeout=timeout, allow_redirects=True)
    if r.status_code in (403, 404):
        return None
    r.raise_for_status()
    return {"etag": r.headers.get("ETag", ""), "last_modified": r.headers.get("Last-Modified", "")}


def download(session: requests.Session, url: str, dest: str, timeout: int) -> int:
    with session.get(url, stream=True, timeout=timeout) as r:
        r.raise_for_status()
        size = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)
                size += len(chunk)
    return size


# --------------------------------------------------------------------------
# Validation (basic checks only; cleaning comes later)
# --------------------------------------------------------------------------
def _date_column(table: pa.Table) -> pa.ChunkedArray:
    col = table.column("date")
    if pa.types.is_string(col.type) or pa.types.is_large_string(col.type):
        col = pc.strptime(col, format="%Y-%m-%d", unit="s")
    return pc.cast(col, pa.date32())


def validate_month_file(path: str, key: str) -> dict:
    schema_cols = set(pq.read_schema(path).names)
    missing = PRICE_COLUMNS - schema_cols
    if missing:
        raise ValueError(f"{key}: missing columns {sorted(missing)}")
    rows = pq.read_metadata(path).num_rows
    if rows == 0:
        raise ValueError(f"{key}: file has no rows")
    dates = _date_column(pq.read_table(path, columns=["date"]))
    mm = pc.min_max(dates).as_py()
    dmin, dmax = mm["min"], mm["max"]
    first = date(*map(int, key.split("-")), 1)
    if dmin < first or dmax > month_end(key):
        raise ValueError(f"{key}: dates {dmin}..{dmax} fall outside the month")
    return {"rows": rows, "min_date": dmin.isoformat(), "max_date": dmax.isoformat()}


def validate_lookup_file(path: str, name: str) -> dict:
    missing = LOOKUPS[name] - set(pq.read_schema(path).names)
    if missing:
        raise ValueError(f"{name}: missing columns {sorted(missing)}")
    return {"rows": pq.read_metadata(path).num_rows}


# --------------------------------------------------------------------------
# Main collection logic
# --------------------------------------------------------------------------
class Collector:
    MANIFEST = "_manifest.json"

    def __init__(self, cfg: Config, store=None, session=None):
        self.cfg = cfg
        self.store = store or make_store(cfg)
        self.session = session or make_session()
        self.manifest = self.store.read_json(self.MANIFEST)
        self.manifest.setdefault("months", {})
        self.manifest.setdefault("lookups", {})
        self.stats = {"downloaded": 0, "not_available": 0, "failed": 0, "skipped": 0}

    # ---- months ----------------------------------------------------------
    def _is_final(self, key: str, info: dict, now: datetime) -> bool:
        end = month_end(key)
        today = now.date()
        if today <= end:
            return False                            # month not over yet
        if info["max_date"] == end.isoformat():
            return True                             # has data up to the last day
        return today >= end + timedelta(days=self.cfg.final_grace_days)

    def _have(self, key: str, name: str, entry: dict | None, now: datetime) -> bool:
        """True if the file is stored, or the pipeline has cleaned it and deleted the raw copy."""
        if self.store.exists(name):
            return True
        if not (entry and entry.get("raw_deleted")):
            return False
        # A partial month that has now ended is downloaded once more, to get the complete month.
        end = month_end(key).isoformat()
        fetched_before_end = entry.get("downloaded_at", "")[:10] <= end
        return not (entry.get("status") == "partial" and now.date().isoformat() > end and fetched_before_end)

    def collect_month(self, key: str, is_current: bool, now: datetime) -> None:
        name = f"pricecatcher_{key}.parquet"
        entry = self.manifest["months"].get(key)

        if entry and entry.get("status") == "final" and self._have(key, name, entry, now):
            log.info("%s: already final, skipping", key)
            self.stats["skipped"] += 1
            return
        if is_current and entry and self._have(key, name, entry, now):
            log.info("%s: current month already collected, stop checking until month ends", key)
            self.stats["skipped"] += 1
            return

        url = f"{self.cfg.base_url}/{name}"
        remote = remote_info(self.session, url, self.cfg.timeout)
        if remote is None:
            if is_current:
                log.info("%s: not published yet, will check again next run", key)
            else:
                log.warning("%s: past month not available at %s", key, url)
            self.stats["not_available"] += 1
            self.manifest["months"].setdefault(key, {"status": "waiting"})["last_checked"] = now.isoformat()
            return

        # Same file as last time? Then only re-evaluate whether it is final.
        if entry and entry.get("etag") and entry["etag"] == remote["etag"] and self._have(key, name, entry, now):
            if entry.get("max_date") and self._is_final(key, entry, now):
                entry["status"] = "final"
                log.info("%s: unchanged, now marked final", key)
            else:
                log.info("%s: unchanged since last download", key)
            entry["last_checked"] = now.isoformat()
            self.stats["skipped"] += 1
            return

        with tempfile.TemporaryDirectory() as tmp:
            local = os.path.join(tmp, name)
            size = download(self.session, url, local, self.cfg.timeout)
            info = validate_month_file(local, key)
            self.store.upload(local, name)

        status = "final" if self._is_final(key, info, now) else "partial"
        self.manifest["months"][key] = {
            **info, **remote, "status": status, "bytes": size,
            "downloaded_at": now.isoformat(), "last_checked": now.isoformat(),
            "location": self.store.describe(name),
        }
        self.stats["downloaded"] += 1
        log.info("%s: stored %s rows (%s..%s) as %s -> %s", key, f"{info['rows']:,}",
                 info["min_date"], info["max_date"], status, self.store.describe(name))

    # ---- lookups ---------------------------------------------------------
    def collect_lookup(self, lookup: str, now: datetime) -> None:
        name = f"{lookup}.parquet"
        url = f"{self.cfg.base_url}/{name}"
        remote = remote_info(self.session, url, self.cfg.timeout)
        if remote is None:
            raise RuntimeError(f"{lookup} not available at {url}")
        entry = self.manifest["lookups"].get(lookup)
        if entry and entry.get("etag") == remote["etag"] and self.store.exists(name):
            log.info("%s: unchanged", lookup)
            self.stats["skipped"] += 1
            return
        with tempfile.TemporaryDirectory() as tmp:
            local = os.path.join(tmp, name)
            download(self.session, url, local, self.cfg.timeout)
            info = validate_lookup_file(local, lookup)
            self.store.upload(local, name)
        self.manifest["lookups"][lookup] = {**info, **remote, "downloaded_at": now.isoformat(),
                                            "location": self.store.describe(name)}
        self.stats["downloaded"] += 1
        log.info("%s: stored %s rows", lookup, f"{info['rows']:,}")

    # ---- run -------------------------------------------------------------
    def run(self, now: datetime | None = None) -> int:
        now = now or datetime.now(MYT)
        today = now.date()
        targets = target_months(today, self.cfg)
        log.info("Run at %s. Months to handle: %s", now.isoformat(timespec="seconds"),
                 ", ".join(f"{k}{' (current)' if c else ''}" for k, c in targets))
        if today.day < self.cfg.check_start_day:
            log.info("Before day %d: not checking the current month yet", self.cfg.check_start_day)

        for lookup in LOOKUPS:
            self._safely(self.collect_lookup, lookup, now)
        for key, is_current in targets:
            self._safely(self.collect_month, key, is_current, now)

        self.manifest["last_run"] = {"at": now.isoformat(), **self.stats}
        self.store.write_json(self.MANIFEST, self.manifest)
        self._publish_metrics()
        log.info("Done: %s", self.stats)
        return 1 if self.stats["failed"] else 0

    def _safely(self, fn, *args) -> None:
        # One bad file must not stop the rest of the run.
        try:
            fn(*args)
        except Exception:
            log.exception("Failed: %s%s", fn.__name__, args[:-1])
            self.stats["failed"] += 1

    def _publish_metrics(self) -> None:
        if not self.cfg.cw_namespace:
            return
        try:
            import boto3
            cw = boto3.client("cloudwatch", region_name=self.cfg.aws_region)
            cw.put_metric_data(Namespace=self.cfg.cw_namespace, MetricData=[
                {"MetricName": "CollectorFilesDownloaded", "Value": self.stats["downloaded"], "Unit": "Count"},
                {"MetricName": "CollectorFailures", "Value": self.stats["failed"], "Unit": "Count"},
                {"MetricName": "CollectorNotAvailable", "Value": self.stats["not_available"], "Unit": "Count"},
            ])
        except Exception:
            log.exception("Could not publish CloudWatch metrics")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Collect OpenDOSM PriceCatcher raw files.")
    p.add_argument("--today", help="pretend today is YYYY-MM-DD (for testing)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv()   # reads .env; variables already set in the environment win
    now = None
    if args.today:
        now = datetime.combine(date.fromisoformat(args.today), datetime.min.time(), MYT).replace(hour=13)
    return Collector(Config()).run(now)


if __name__ == "__main__":
    sys.exit(main())
