import csv
import io

import pytest
from werkzeug.security import generate_password_hash

import app as website
import dashboard
import database as db
import ingest_worker
import load
from samples import OCTOBER, SEPTEMBER, write_cleaned


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    folder = tmp_path_factory.mktemp("dashboard")
    write_cleaned(folder, {"2026-09": SEPTEMBER, "2026-10": OCTOBER})
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", f"sqlite:///{(folder / 'dashboard.db').as_posix()}")
        load.load(folder)
        return db.make_engine(read_only=True)


@pytest.fixture
def client(engine, monkeypatch):
    monkeypatch.setattr(website, "engine", engine)
    return website.app.test_client()


def view(client, address):
    response = client.get("/api/dashboard?" + address)
    assert response.status_code == 200, response.json
    return response.json


def test_a_state(client):
    johor = view(client, "item=1&state=Johor")
    # October: shops average 53 (99 and 7), 7 and 11; each shop counts once
    assert [(m["month"], m["average"], m["shops"]) for m in johor["trend"]] == [
        ("2026-09", 9.0, 1), ("2026-10", 23.67, 3)]
    summary = johor["summary"]
    assert (summary["average"], summary["records"], summary["lowest"], summary["highest"]) == (23.67, 4, 7.0, 99.0)
    assert summary["change_pct"] == 163.0 and summary["first_average"] == 9.0
    assert summary["compare"]["with"] is None and summary["compare"]["average"] == 21.5  # all of Malaysia
    assert [s["name"] for s in johor["stores"]] == ["Kedai B", "Kedai C", "Kedai A"]  # cheapest first
    assert [d["name"] for d in johor["districts"]] == ["Muar", "Segamat"]
    assert johor["latest_date"] == "2026-10-22"
    assert [d["date"] for d in johor["daily"]] == ["2026-10-01", "2026-10-20", "2026-10-21", "2026-10-22"]


def test_a_district_is_compared_with_its_state(client):
    muar = view(client, "item=1&state=Johor&district=Muar")
    assert muar["summary"]["average"] == 30.0
    compare = muar["summary"]["compare"]
    assert (compare["with"], compare["average"], compare["rank"], compare["of"]) == ("Johor", 23.67, 1, 2)


def test_one_store(client):
    shop = view(client, "item=1&store=11")
    assert shop["place"]["store"]["name"] == "Kedai B"
    assert [m["average"] for m in shop["trend"]] == [None, 7.0]
    assert shop["summary"]["change_pct"] is None  # only one month of prices
    assert [s["name"] for s in shop["stores"]] == ["Kedai B", "Kedai A"]  # its district


def test_period_and_premise_type(client):
    assert view(client, "item=1&state=Johor&from=2026-09&to=2026-09")["months"] == ["2026-09"]
    assert view(client, "item=1&state=Johor&period=6")["months"] == ["2026-09", "2026-10"]
    # All the sample shops are of a type the site does not list
    assert client.get("/api/dashboard?item=1&state=Johor&type=hypermarket").status_code == 404


def test_chosen_months():
    stored = ["2026-07", "2026-08", "2026-09", "2026-10"]
    assert dashboard.chosen_months(stored, "3") == stored[1:]
    assert dashboard.chosen_months(stored, start="2026-08", end="2026-09") == stored[1:3]


@pytest.mark.parametrize("address, status", [
    ("state=Johor", 400), ("item=1", 400), ("item=999&state=Johor", 404), ("item=1&store=999", 404),
    ("item=1&state=Johor&period=4", 400), ("item=1&state=Johor&from=2020-01", 400),
    ("item=1&state=Johor&type=nothing", 400), ("item=3&state=Johor", 404),
])
def test_mistakes(client, address, status):
    assert client.get("/api/dashboard?" + address).status_code == status


def test_csv(client):
    response = client.get("/api/dashboard.csv?item=1&state=Johor&district=Muar&from=2026-10")
    assert response.mimetype == "text/csv" and "attachment" in response.headers["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(response.get_data(as_text=True).lstrip("\ufeff"))))
    assert rows[0][0] == "date" and [row[-1] for row in rows[1:]] == ["99.0", "7.0", "7.0"]


def test_spreadsheet_formulas_are_disarmed():
    assert website.spreadsheet_safe("=1+1") == "'=1+1"
    assert website.spreadsheet_safe(-1.5) == -1.5


def test_stores_and_options(client):
    assert [s["name"] for s in client.get("/api/stores?q=dai a").json] == ["Kedai A"]
    assert client.get("/api/stores?q=%25%25").json == []  # % is not a wildcard
    assert client.get("/api/stores?q=k").json == []
    found = client.get("/api/options").json
    assert found["states"][0] == {"name": "Johor", "districts": ["Muar", "Segamat"]}


def test_ingest_request(client, tmp_path, monkeypatch):
    monkeypatch.setenv("PC_LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(ingest_worker.process, "RAW", tmp_path / "raw" / "pricecatcher")
    assert client.post("/api/admin/ingest", json={}).status_code == 401
    monkeypatch.setattr(website.app, "secret_key", "test-key")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", generate_password_hash("pw"))
    client.post("/api/login", json={"username": "admin", "password": "pw"})

    assert ingest_worker.check(run=lambda: True) is False  # nothing asked yet
    asked = client.post("/api/admin/ingest", json={})
    assert asked.status_code == 202
    assert client.post("/api/admin/ingest", json={}).json == asked.json  # not asked twice

    assert ingest_worker.check(run=lambda: True) is True
    state = client.get("/api/admin/status").json["ingest"]
    assert state["ok"] is True and state["finished_at"]
    assert ingest_worker.check(run=lambda: True) is False  # handled only once
