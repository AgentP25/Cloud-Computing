"""Checks that this computer can reach everything the project needs.

Usage: python backend/check_connectivity.py
Prints PASS, FAIL or SKIP for each check. Exits with code 1 if anything failed.
No database address, password or key is ever printed.
"""
import os
import sys
import time

import requests
from sqlalchemy import func, select, text

import cloud
import database as db  # also reads .env

sys.path.append(str(db.ROOT / "backend" / "processing"))

import storage  # noqa: E402

TIMEOUT = 10  # seconds


class Skip(Exception):
    """This check does not apply here."""


def describe(error):
    """Only the kind of error: its message can hold addresses and user names."""
    name = type(getattr(error, "orig", None) or error).__name__
    code = getattr(error, "response", None)
    if isinstance(code, dict):  # an AWS error, such as AccessDenied
        name += f" {code.get('Error', {}).get('Code', '')}"
    return name


def check_database():
    engine = db.make_engine(read_only=True)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            counts = [f"{connection.scalar(select(func.count()).select_from(table)):,} {table.name}"
                      for table in (db.items, db.shops, db.prices)]
            latest = connection.scalar(select(func.max(db.prices.c.date)))
    finally:
        engine.dispose()
    return f"{engine.dialect.name}: {', '.join(counts)}; latest price {latest or 'none yet'}"


def s3():
    """(client, bucket) when the files live in S3."""
    if not storage.uses_s3():
        raise Skip("PC_STORAGE is not s3")
    bucket = storage.bucket_name()
    return storage.s3_client(), bucket


def count_objects(client, bucket, prefix):
    pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"{prefix}/")
    return sum(len(page.get("Contents", [])) for page in pages)


def check_s3_raw():
    client, bucket = s3()
    prefix = storage.raw_prefix()
    found = count_objects(client, bucket, prefix)
    manifest = storage.read_manifest("", client)
    months = f"{len(manifest.get('months', {}))} months" if manifest else "not there yet (run the collector)"
    return f"{found} objects under {prefix}/; {storage.MANIFEST}: {months}"


def check_s3_processed():
    client, bucket = s3()
    return f"{count_objects(client, bucket, storage.PROCESSED_PREFIX)} objects under {storage.PROCESSED_PREFIX}/"


def check_s3_write():
    client, bucket = s3()
    key = f"{storage.PROCESSED_PREFIX}/_connectivity_check.txt"
    body = f"connectivity check {time.time()}".encode()
    # Overwritten each time and never deleted: the role may not delete under processed/.
    client.put_object(Bucket=bucket, Key=key, Body=body, ServerSideEncryption="AES256")
    if client.get_object(Bucket=bucket, Key=key)["Body"].read() != body:
        raise RuntimeError("read back something different")
    return f"wrote and read back {key}"


def check_opendosm():
    base = os.environ.get("PC_BASE_URL", "https://storage.data.gov.my/pricecatcher")
    response = requests.head(f"{base}/lookup_item.parquet", timeout=TIMEOUT, allow_redirects=True)
    response.raise_for_status()
    return f"lookup_item.parquet answered {response.status_code}"


def check_server():
    return f"instance ID: {cloud.get_instance_id()}"


CHECKS = [("Database", check_database), ("S3 raw files", check_s3_raw),
          ("S3 processed files", check_s3_processed), ("S3 write and read", check_s3_write),
          ("OpenDOSM", check_opendosm), ("This server", check_server)]


def main(checks=CHECKS):
    failed = False
    for name, check in checks:
        started = time.perf_counter()
        try:
            result, detail = "PASS", check()
        except Skip as reason:
            result, detail = "SKIP", str(reason)
        except SystemExit as error:  # a setting is missing; these messages hold no secrets
            result, detail, failed = "FAIL", str(error), True
        except Exception as error:
            result, detail, failed = "FAIL", describe(error), True
        print(f"{result}  {name:<20} {(time.perf_counter() - started) * 1000:6.0f} ms  {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
