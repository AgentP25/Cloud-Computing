import io
from pathlib import Path

import pytest

import storage


class NoSuchKey(Exception):
    pass


class FakeS3:
    """The few S3 calls that storage.py makes, kept in a dictionary."""

    class exceptions:
        NoSuchKey = NoSuchKey

    def __init__(self, **objects):
        self.objects = dict(objects)

    def get_paginator(self, name):
        return self

    def paginate(self, Bucket, Prefix):
        found = [{"Key": key} for key in self.objects if key.startswith(Prefix)]
        return [{"Contents": found}] if found else [{}]

    def download_file(self, bucket, key, path):
        Path(path).write_bytes(self.objects[key])

    def upload_file(self, path, bucket, key, ExtraArgs=None):
        self.objects[key] = Path(path).read_bytes()

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise NoSuchKey
        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, Bucket, Key, Body, **kwargs):
        self.objects[Key] = Body

    def delete_object(self, Bucket, Key):
        del self.objects[Key]


@pytest.fixture(autouse=True)
def s3_mode(monkeypatch):
    monkeypatch.setenv("PC_STORAGE", "s3")
    monkeypatch.setenv("S3_BUCKET", "test-bucket")


def test_raw_folder_downloads_only_parquet_files():
    client = FakeS3(**{"raw/pricecatcher/a.parquet": b"a", "raw/pricecatcher/_manifest.json": b"{}",
                       "processed/b.parquet": b"b"})
    with storage.raw_folder("unused", client) as folder:
        assert [file.name for file in folder.iterdir()] == ["a.parquet"]
    assert not folder.exists()  # the temporary copy is removed


def test_processed_folder():
    with storage.processed_folder("unused", FakeS3(**{"processed/b.parquet": b"b"})) as folder:
        assert (folder / "b.parquet").read_bytes() == b"b"


def test_upload_processed(tmp_path):
    client = FakeS3()
    (tmp_path / "c.parquet").write_bytes(b"c")
    storage.upload_processed(tmp_path / "c.parquet", client)
    assert client.objects == {"processed/c.parquet": b"c"}


def test_manifest_round_trip():
    client = FakeS3()
    assert storage.read_manifest("unused", client) == {}
    storage.write_manifest("unused", {"months": {}}, client)
    assert storage.read_manifest("unused", client) == {"months": {}}
    assert "raw/pricecatcher/_manifest.json" in client.objects


def test_delete_raw():
    client = FakeS3(**{"raw/pricecatcher/a.parquet": b"a"})
    storage.delete_raw("unused", "a.parquet", client)
    assert client.objects == {}


def test_missing_bucket_name(monkeypatch):
    monkeypatch.setenv("S3_BUCKET", "")
    with pytest.raises(SystemExit, match="S3_BUCKET"):
        storage.bucket_name()
