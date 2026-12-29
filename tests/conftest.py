"""Every test runs offline, with temporary folders and a temporary database."""
import os
import socket
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for folder in ("backend", "backend/processing", "backend/collector"):
    sys.path.insert(0, str(ROOT / folder))

# Set before the app is imported. These win over .env, so a developer's own settings (a real
# database, S3 bucket or password) are never used by the tests.
_scratch = tempfile.mkdtemp(prefix="pricetracker-tests-")
os.environ.update({
    "DATABASE_URL": f"sqlite:///{Path(_scratch).as_posix()}/unused.db",
    "PC_STORAGE": "local",
    "PC_LOCAL_DIR": _scratch,
    "PC_PREFIX": "raw/pricecatcher",
    "S3_BUCKET": "",
    "PC_CW_NAMESPACE": "",
    "OUTLIER_FACTOR": "5",
    "DELETE_RAW_AFTER_PROCESSING": "true",
    "ADMIN_USERNAME": "admin",
    "ADMIN_PASSWORD_HASH": "",
    "SECRET_KEY": "",
    "SESSION_COOKIE_SECURE": "false",
})


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A test that tries to connect anywhere fails."""
    def refuse(*args, **kwargs):
        raise OSError("tests must not use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
