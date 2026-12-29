import json

import pytest
from werkzeug.security import generate_password_hash

import admin
import app as website
import cloud
import database as db
import load
from samples import OCTOBER, SEPTEMBER, write_cleaned


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    folder = tmp_path_factory.mktemp("api")
    write_cleaned(folder, {"2026-09": SEPTEMBER, "2026-10": OCTOBER})
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", f"sqlite:///{(folder / 'api.db').as_posix()}")
        load.load(folder)
        return db.make_engine(read_only=True)


@pytest.fixture
def client(engine, monkeypatch):
    monkeypatch.setattr(website, "engine", engine)
    monkeypatch.setattr(cloud, "get_instance_id", lambda: "local")
    monkeypatch.setattr(admin, "FAILED_LOGIN_DELAY", 0)
    return website.app.test_client()


@pytest.fixture
def login_on(monkeypatch):
    monkeypatch.setattr(website.app, "secret_key", "test-key")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", generate_password_hash("correct horse"))


def get(client, path):
    response = client.get(path)
    assert response.status_code == 200, response.json
    return response.json


def test_health(client):
    assert get(client, "/health") == {"status": "ok", "instance": "local"}


def test_info(client):
    assert get(client, "/api/info") == {"last_updated": "2026-10-23", "months": ["2026-09", "2026-10"]}


def test_states(client):
    assert get(client, "/api/states") == ["Johor", "Kedah"]


def test_items(client):
    assert [item["name"] for item in get(client, "/api/items")] == ["AYAM", "TELUR"]  # GULA has no price
    assert [item["name"] for item in get(client, "/api/items?state=Johor")] == ["AYAM"]


def test_cheapest_and_dearest(client):
    item = get(client, "/api/items/1")
    assert (item["cheapest"]["price"], item["cheapest"]["shop"], item["cheapest"]["others"]) == (7.0, "Kedai A", 1)
    # The shop's old RM 99 is not counted: only its newest price is.
    assert (item["dearest"]["price"], item["dearest"]["shop"], item["dearest"]["others"]) == (15.0, "Kedai D", 0)
    assert [area["name"] for area in item["areas"]] == ["Johor", "Kedah"]

    johor = get(client, "/api/items/1?state=Johor")
    assert [area["name"] for area in johor["areas"]] == ["Muar", "Segamat"]
    assert johor["dearest"]["price"] == 11.0


def test_unknown_item(client):
    assert client.get("/api/items/999").status_code == 404
    response = client.get("/api/items/999/trend")
    assert (response.status_code, response.json) == (404, {"error": "Item not found."})


def test_trend(client):
    september, october = get(client, "/api/items/1/trend")
    # Shop 10 averages 9 and shop 13 is 12, so each shop counts once: 10.5
    assert september == {"month": "2026-09", "average": 10.5, "lowest": 8.0, "highest": 12.0, "shops": 2}
    # Shops average 53, 7, 11 and 15
    assert october == {"month": "2026-10", "average": 21.5, "lowest": 7.0, "highest": 99.0, "shops": 4}


def test_trend_for_a_state(client):
    september, october = get(client, "/api/items/1/trend?state=Kedah")
    assert (september["average"], october["average"], october["shops"]) == (12.0, 15.0, 1)
    empty = get(client, "/api/items/2/trend?state=Kedah")[0]
    assert empty == {"month": "2026-09", "average": None, "lowest": None, "highest": None, "shops": 0}


def test_login_is_off_without_settings(client):
    response = client.post("/api/login", json={"username": "admin", "password": "x"})
    assert response.status_code == 503
    assert client.get("/api/me").json == {"logged_in": False}
    assert client.post("/api/logout").status_code == 200


def test_login_and_status(client, login_on, tmp_path, monkeypatch):
    monkeypatch.setenv("PC_LOCAL_DIR", str(tmp_path))
    raw = tmp_path / "raw" / "pricecatcher"
    raw.mkdir(parents=True)
    (raw / "_manifest.json").write_text(json.dumps(
        {"months": {"2026-09": {"status": "final", "rows": 4, "raw_deleted": True}},
         "last_run": {"failed": 0}}))

    assert client.get("/api/admin/status").status_code == 401
    wrong = client.post("/api/login", json={"username": "admin", "password": "wrong"})
    assert wrong.status_code == 401

    right = client.post("/api/login", json={"username": "admin", "password": "correct horse"})
    assert right.status_code == 200
    cookie = right.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Expires=" in cookie
    assert client.get("/api/me").json == {"logged_in": True}

    status = get(client, "/api/admin/status")
    assert status["database_rows"] == {"2026-09": len(SEPTEMBER), "2026-10": len(OCTOBER)}
    assert status["months"]["2026-09"]["status"] == "final"
    assert status["last_collector_run"] == {"failed": 0}
    assert status["last_pipeline_run"] is None

    client.post("/api/logout")
    assert client.get("/api/admin/status").status_code == 401
