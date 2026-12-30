"""The backend: shows the website and answers its questions from the database.

Run:  python backend/app.py
Then open http://localhost:5000

It writes nothing to disk and remembers nothing between requests (the admin login lives in a
signed cookie), so several copies can run behind a load balancer.
"""
import csv
import io
import logging
import os
import sys
import time
import traceback
from datetime import date

from flask import Flask, Response, g, jsonify, request
from sqlalchemy import exists, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import HTTPException

import admin
import cloud
import dashboard
import database as db

# One line per message on stdout, so journald (and then CloudWatch) can collect them.
logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("werkzeug").setLevel(logging.WARNING)  # requests are logged below instead
log = logging.getLogger("pricetracker")

engine = db.make_engine(read_only=True)
app = Flask(__name__, static_folder=db.ROOT / "frontend", static_url_path="")
app.json.sort_keys = False
admin.configure(app)
app.register_blueprint(admin.admin)


def request_line():
    """"GET /path", with any line breaks in the path made harmless."""
    return f"{request.method} {request.path.encode('unicode_escape').decode()}"


def describe(error):
    """An error as one line. Database messages are left out: they can name hosts and users."""
    if isinstance(error, SQLAlchemyError):
        return type(getattr(error, "orig", None) or error).__name__
    where = traceback.extract_tb(error.__traceback__)[-1]
    message = " ".join(str(error).split())
    return f"{type(error).__name__}: {message} ({os.path.basename(where.filename)}:{where.lineno})"


@app.before_request
def start_timer():
    g.started = time.perf_counter()


@app.after_request
def log_request(response):
    took = (time.perf_counter() - g.started) * 1000
    log.info("%s %s %.0fms", request_line(), response.status_code, took)
    return response


@app.errorhandler(Exception)
def unexpected_error(error):
    if isinstance(error, HTTPException):
        return error  # ordinary "not found" and the like
    log.error("%s failed: %s", request_line(), describe(error))
    if isinstance(error, SQLAlchemyError):
        return jsonify({"error": "The database is not available."}), 503
    return jsonify({"error": "Something went wrong."}), 500


def query(statement):
    """Run one SELECT and return the rows as dictionaries."""
    with engine.connect() as connection:
        return [dict(row._mapping) for row in connection.execute(statement)]


def month_start(day):
    """27 Dec 2026 -> 1 Dec 2026"""
    return day.replace(day=1)


next_month = dashboard.next_month


def latest_date(code=None):
    """The newest date with prices, for one item or for all."""
    statement = select(func.max(db.prices.c.date).label("day"))
    if code is not None:
        statement = statement.where(db.prices.c.item_code == code)
    return query(statement)[0]["day"]


def latest_price_per_shop(code, since):
    """Each shop's newest price for one item. Works in SQLite and PostgreSQL."""
    p = db.prices.c
    newest_first = func.row_number().over(partition_by=p.premise_code, order_by=(p.date.desc(), p.price))
    ranked = (select(p.premise_code, p.price, p.date, newest_first.label("position"))
              .where(p.item_code == code, p.date >= since)).subquery()
    s = db.shops.c
    return query(select(s.premise.label("shop"), s.state, s.district, ranked.c.price, ranked.c.date)
                 .join_from(ranked, db.shops, ranked.c.premise_code == s.premise_code)
                 .where(ranked.c.position == 1))


def cheapest_and_dearest(rows):
    """The lowest and highest price in a list of shops, and how many shops share each."""
    result = {}
    for name, pick in (("cheapest", min), ("dearest", max)):
        price = pick(row["price"] for row in rows)
        same = sorted((row for row in rows if row["price"] == price), key=lambda row: row["shop"])
        result[name] = {**same[0], "others": len(same) - 1}
    return result


def months_with_prices():
    """["2026-09", ...]. Jumps from month to month using the date index, without reading every row."""
    months, after = [], None
    while True:
        statement = select(func.min(db.prices.c.date).label("day"))
        if after:
            statement = statement.where(db.prices.c.date >= after)
        day = query(statement)[0]["day"]
        if day is None:
            return months
        months.append(f"{day:%Y-%m}")
        after = next_month(day)


@app.get("/healthz")
def healthz():
    """For the load balancer. Leaves the database alone, so a database restart
    does not get healthy web servers replaced."""
    return "OK"


@app.get("/health")
def health():
    """Also checks the database."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as error:
        log.error("health check failed: %s", describe(error))
        return jsonify({"status": "error"}), 503
    return jsonify({"status": "ok", "instance": cloud.get_instance_id()})


@app.get("/api/info")
def info():
    latest = latest_date()
    return jsonify({"last_updated": latest.isoformat() if latest else None,
                    "months": months_with_prices()})


@app.get("/")
def home():
    """The website's front page. Its other files are served automatically."""
    return app.send_static_file("index.html")


@app.get("/api/states")
def states():
    column = db.shops.c.state
    rows = query(select(column).where(column != "").distinct())
    return jsonify(sorted(row["state"] for row in rows))  # sorted here so both databases agree


@app.get("/api/items")
def items():
    """Items that have prices. With ?state=, only those priced there in the latest month."""
    state = request.args.get("state")
    priced = db.prices.c.item_code == db.items.c.item_code
    if state:
        shops_there = select(db.shops.c.premise_code).where(db.shops.c.state == state)
        priced = priced & (db.prices.c.date >= month_start(latest_date())) \
            & db.prices.c.premise_code.in_(shops_there)
    rows = query(select(db.items).where(exists(select(db.prices.c.item_code).where(priced))))
    rows.sort(key=lambda r: r["item"])
    return jsonify([{"code": r["item_code"], "name": r["item"], "unit": r["unit"],
                     "category": r["item_category"], "group": r["item_group"]} for r in rows])


@app.get("/api/items/<int:code>")
def item_prices(code):
    """Cheapest and most expensive shop for one item, per state (or per district with ?state=)."""
    found = query(select(db.items.c.item, db.items.c.unit).where(db.items.c.item_code == code))
    latest = latest_date(code)
    if not found or latest is None:
        return jsonify({"error": "Item not found."}), 404

    shops = latest_price_per_shop(code, month_start(latest))
    for shop in shops:
        shop["date"] = shop["date"].isoformat()

    state = request.args.get("state")
    area = "state"
    if state:
        shops = [shop for shop in shops if shop["state"] == state]
        area = "district"
        if not shops:
            return jsonify({"error": f"No recent prices for this item in {state}."}), 404

    groups = {}
    for shop in shops:
        groups.setdefault(shop[area], []).append(shop)
    areas = [{"name": name, "shops": len(rows), **cheapest_and_dearest(rows)}
             for name, rows in groups.items()]
    areas.sort(key=lambda a: (a["cheapest"]["price"], a["name"]))

    return jsonify({"code": code, "name": found[0]["item"], "unit": found[0]["unit"],
                    "latest_date": latest.isoformat(), "state": state, **cheapest_and_dearest(shops),
                    "areas": areas})


def month_prices(code, month, state=None):
    """One item's average, lowest and highest price in one month, for the trend chart.

    Each shop counts once in the average, however often its price was recorded.
    """
    p = db.prices.c
    first = date.fromisoformat(month + "-01")
    wanted = (p.item_code == code) & (p.date >= first) & (p.date < next_month(first))
    if state:
        wanted &= p.premise_code.in_(select(db.shops.c.premise_code).where(db.shops.c.state == state))
    else:
        wanted &= p.premise_code.in_(select(db.shops.c.premise_code))
    per_shop = (select(func.avg(p.price).label("average"), func.min(p.price).label("lowest"),
                       func.max(p.price).label("highest"))
                .where(wanted).group_by(p.premise_code)).subquery()
    c = per_shop.c
    found = query(select(func.avg(c.average).label("average"), func.min(c.lowest).label("lowest"),
                         func.max(c.highest).label("highest"), func.count().label("shops")))[0]
    if found["average"] is not None:
        found["average"] = round(float(found["average"]), 2)
    return {"month": month, **found}


@app.get("/api/items/<int:code>/trend")
def item_trend(code):
    """One entry per month in the database. With ?state=, only shops in that state."""
    if not query(select(db.items.c.item_code).where(db.items.c.item_code == code)):
        return jsonify({"error": "Item not found."}), 404
    state = request.args.get("state")
    return jsonify([month_prices(code, month, state) for month in months_with_prices()])


@app.get("/api/options")
def options():
    """What the search form offers."""
    s = db.shops.c
    places = {}
    for row in query(select(s.state, s.district).where(s.state != "").distinct()):
        places.setdefault(row["state"], []).append(row["district"])
    return jsonify({"states": [{"name": state, "districts": sorted(d for d in places[state] if d)}
                               for state in sorted(places)],
                    "premise_types": list(dashboard.PREMISE_TYPES),
                    "months": months_with_prices()})


@app.get("/api/stores")
def stores():
    """Stores whose name contains ?q= (two letters or more), names starting with it first."""
    typed = (request.args.get("q") or "").strip().lower()
    if len(typed) < 2:
        return jsonify([])
    s = db.shops.c
    found = query(select(s.premise_code.label("code"), s.premise.label("name"), s.district, s.state)
                  .where(func.lower(s.premise).contains(typed, autoescape=True)))
    found.sort(key=lambda r: (not r["name"].lower().startswith(typed), r["name"]))
    return jsonify(found[:10])


def view_asked_for():
    """The item, place and period in the address, as arguments for dashboard.py."""
    args = request.args
    code, store = args.get("item", type=int), args.get("store", type=int)
    if code is None:
        raise dashboard.BadRequest("Choose an item.")
    if args.get("store") and store is None:
        raise dashboard.BadRequest("Unknown store.")
    return dict(code=code, store=store, state=args.get("state"), district=args.get("district") or None,
                types=args.getlist("type"), period=args.get("period"), start=args.get("from"),
                end=args.get("to"))


@app.errorhandler(dashboard.BadRequest)
def bad_request(error):
    return jsonify({"error": str(error)}), 400


@app.errorhandler(dashboard.NotFound)
def not_found(error):
    return jsonify({"error": str(error)}), 404


@app.get("/api/dashboard")
def dashboard_figures():
    return jsonify(dashboard.build(query, months_with_prices(), **view_asked_for()))


def spreadsheet_safe(value):
    """Stops a spreadsheet from running a name as a formula."""
    return "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value


@app.get("/api/dashboard.csv")
def dashboard_csv():
    rows = dashboard.records(query, months_with_prices(), **view_asked_for())
    text_file = io.StringIO()
    writer = csv.writer(text_file)
    writer.writerow(["date", "item", "unit", "store", "premise_type", "district", "state", "price_rm"])
    for row in rows:
        writer.writerow([spreadsheet_safe(value) for value in row.values()])
    # The first character tells Excel the file is UTF-8.
    return Response("\ufeff" + text_file.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=prices.csv"})


def rows_per_month():
    """{"2026-09": price rows in the database, ...}"""
    counts = {}
    for month in months_with_prices():
        first = date.fromisoformat(month + "-01")
        statement = (select(func.count().label("n")).select_from(db.prices)
                     .where(db.prices.c.date >= first, db.prices.c.date < next_month(first)))
        counts[month] = query(statement)[0]["n"]
    return counts


@app.get("/api/admin/status")
def admin_status():
    if not admin.logged_in():
        return jsonify({"error": "Please log in."}), 401
    latest = latest_date()
    response = jsonify(admin.status_report(latest.isoformat() if latest else None,
                                           rows_per_month(), cloud.get_instance_id()))
    response.headers["Cache-Control"] = "no-store"
    return response


if __name__ == "__main__":
    port = int(os.environ.get("PORT") or 5000)
    log.info("Website on http://localhost:%s (press Ctrl+C to stop)", port)
    app.run(port=port)
