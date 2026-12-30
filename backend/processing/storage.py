"""Where files live: local folders, or S3 when PC_STORAGE=s3.

In S3 mode:  raw files and the collector's manifest   s3://<bucket>/raw/pricecatcher/
             cleaned files                            s3://<bucket>/processed/
The settings have the same names as the collector's. Each function takes an optional
S3 client, so it can be tried without AWS.
"""
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

MANIFEST = "_manifest.json"
INGEST_REQUEST = "_ingest_request.json"  # written by the admin page
INGEST_STATUS = "_ingest_status.json"    # written by ingest_worker.py
PROCESSED_PREFIX = "processed"


def uses_s3():
    return os.environ.get("PC_STORAGE", "local") == "s3"


def raw_prefix():
    return os.environ.get("PC_PREFIX", "raw/pricecatcher").strip("/")


def bucket_name():
    # TODO(AWS): set S3_BUCKET in .env to the bucket name.
    bucket = os.environ.get("S3_BUCKET")
    if not bucket:
        raise SystemExit("S3_BUCKET is not set")
    return bucket


def s3_client(client=None):
    if client is not None:
        return client
    import boto3  # imported here so local mode needs no AWS setup

    # TODO(AWS): give the EC2 instance role the permissions in backend/deploy/iam-policy.json.
    # No access keys in code: boto3 uses the instance role.
    return boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-east-1"))


def download_from_s3(folder, client, bucket, prefix):
    """Copy every Parquet file under the prefix into the folder."""
    pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"{prefix}/")
    for page in pages:
        for found in page.get("Contents", []):
            name = found["Key"].rsplit("/", 1)[-1]
            if name.endswith(".parquet"):
                print(f"Downloading {prefix}/{name} from S3 ...")
                client.download_file(bucket, found["Key"], str(Path(folder) / name))


@contextmanager
def _folder(local_folder, prefix, client):
    if not uses_s3():
        yield Path(local_folder)
        return
    bucket = bucket_name()
    with tempfile.TemporaryDirectory() as folder:  # removed afterwards
        download_from_s3(folder, s3_client(client), bucket, prefix)
        yield Path(folder)


def raw_folder(local_folder, client=None):
    """A folder holding the raw files."""
    return _folder(local_folder, raw_prefix(), client)


def processed_folder(local_folder, client=None):
    """A folder holding every cleaned file."""
    return _folder(local_folder, PROCESSED_PREFIX, client)


@contextmanager
def work_folder(local_folder):
    """Where to write cleaned files: the local folder, or a temporary one that is then uploaded."""
    if not uses_s3():
        Path(local_folder).mkdir(parents=True, exist_ok=True)
        yield Path(local_folder)
        return
    with tempfile.TemporaryDirectory() as folder:
        yield Path(folder)


def upload_processed(path, client=None):
    """Keep a cleaned file in S3; the worker's disk is not permanent. Nothing to do locally."""
    if uses_s3():
        s3_client(client).upload_file(str(path), bucket_name(), f"{PROCESSED_PREFIX}/{Path(path).name}",
                                      ExtraArgs={"ServerSideEncryption": "AES256"})


def read_json(local_folder, name, client=None):
    """A small JSON file kept with the raw files, or {} if it is not there."""
    if not uses_s3():
        path = Path(local_folder) / name
        return json.loads(path.read_text()) if path.exists() else {}
    client = s3_client(client)
    try:
        found = client.get_object(Bucket=bucket_name(), Key=f"{raw_prefix()}/{name}")
    except client.exceptions.NoSuchKey:
        return {}
    return json.loads(found["Body"].read())


def write_json(local_folder, name, data, client=None):
    body = json.dumps(data, indent=2, sort_keys=True)
    if not uses_s3():
        Path(local_folder).mkdir(parents=True, exist_ok=True)
        (Path(local_folder) / name).write_text(body)
        return
    s3_client(client).put_object(Bucket=bucket_name(), Key=f"{raw_prefix()}/{name}",
                                 Body=body.encode(), ContentType="application/json",
                                 ServerSideEncryption="AES256")


def read_manifest(local_folder, client=None):
    """The collector's _manifest.json, or {} if there is none yet."""
    return read_json(local_folder, MANIFEST, client)


def write_manifest(local_folder, manifest, client=None):
    write_json(local_folder, MANIFEST, manifest, client)


def delete_raw(local_folder, name, client=None):
    if not uses_s3():
        (Path(local_folder) / name).unlink()
        return
    s3_client(client).delete_object(Bucket=bucket_name(), Key=f"{raw_prefix()}/{name}")
