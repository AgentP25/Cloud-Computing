"""The figures behind the dashboard: one item, one place, one period.

Every average counts each shop once, however often its price was recorded. Area figures come from
the monthly_stats table that load.py prepares, so filtering stays fast. Single stores and the daily
view read the price rows of one item.

Each function takes `query`, which runs one SELECT and returns the rows as dictionaries.
"""
from datetime import date, timedelta

from sqlalchemy import func, select

import database as db

# What the website calls each kind of shop -> the names PriceCatcher uses
PREMISE_TYPES = {
    "hypermarket": ["Hypermarket"],
    "supermarket": ["Pasar Raya / Supermarket"],
    "minimarket": ["Pasar Mini"],
    "wetmarket": ["Pasar Basah"],
    "grocery": ["Kedai Runcit", "Kedai Serbaneka"],
    "restaurant": ["Restoran Melayu", "Restoran Cina", "Restoran India Muslim"],
    "foodcourt": ["Foodcourt", "Medan Selera"],
    "wholesale": ["Borong"],
}
TYPE_OF = {name: key for key, names in PREMISE_TYPES.items() for name in names}


class BadRequest(Exception):
    """The address asks for something that makes no sense (400)."""


class NotFound(Exception):
    """There is no such item or store, or nothing to show (404)."""


def next_month(day):
    """27 Dec 2026 -> 1 Jan 2027"""
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def first_day(month):
    """"2026-09" -> 1 Sep 2026"""
    return date.fromisoformat(month + "-01")


def chosen_months(stored, period=None, start=None, end=None):
    """The months to show: the last 3 or 6 that are stored, or a custom range within them."""
    if start or end:
        for month in (start, end):
            if month and month not in stored:
                raise BadRequest("Choose months from the stored data.")
        start, end = start or stored[0], end or stored[-1]
        if start > end:
            raise BadRequest("The period starts after it ends.")
        return [month for month in stored if start <= month <= end]
    if period not in (None, "", "3", "6"):
        raise BadRequest("The period must be 3 or 6 months, or a range.")
    return stored[-int(period or 6):]


def average(rows):
    """The average over shops, from monthly_stats rows. None if there are no rows."""
    shops = sum(row["shops"] for row in rows)
    return round(sum(row["sum_average"] for row in rows) / shops, 2) if shops else None


def percent(now, before):
    if now is None or not before:
        return None
    return round((now - before) / before * 100, 1)


def grouped(rows, key):
    groups = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row)
    return groups


def find_store(query, code):
    s = db.shops.c
    found = query(select(s.premise_code.label("code"), s.premise.label("name"), s.district, s.state,
                         s.premise_type).where(s.premise_code == code))
    if not found:
        raise NotFound("Store not found.")
    return found[0]


def type_names(types):
    unknown = [key for key in types if key not in PREMISE_TYPES]
    if unknown:
        raise BadRequest("Unknown premise type.")
    return [name for key in types for name in PREMISE_TYPES[key]]


def shops_in(state, district, names):
    """The premise codes in a place, optionally only of some types."""
    s = db.shops.c
    codes = select(s.premise_code).where(s.state == state)
    if district:
        codes = codes.where(s.district == district)
    if names:
        codes = codes.where(s.premise_type.in_(names))
    return codes


def item_stats(query, code, months, names):
    """monthly_stats rows for one item: all places, the chosen months and premise types."""
    c = db.monthly_stats.c
    statement = select(db.monthly_stats).where(
        c.item_code == code, c.month >= first_day(months[0]), c.month <= first_day(months[-1]))
    if names:
        statement = statement.where(c.premise_type.in_(names))
    rows = query(statement)
    for row in rows:
        row["month"] = f"{row['month']:%Y-%m}"
    return rows


def store_stats(query, code, store, months):
    """The same shape as item_stats, for one store."""
    p = db.prices.c
    rows = []
    for month in months:
        first = first_day(month)
        found = query(select(func.count().label("records"), func.avg(p.price).label("average"),
                             func.min(p.price).label("lowest"), func.max(p.price).label("highest"))
                      .where(p.item_code == code, p.premise_code == store, p.date >= first,
                             p.date < next_month(first)))[0]
        if found["records"]:
            rows.append({"month": month, "shops": 1, "records": found["records"],
                         "sum_average": float(found["average"]), "lowest": found["lowest"],
                         "highest": found["highest"]})
    return rows


def stores_in_month(query, code, month, codes):
    """Each shop's average price in one month, cheapest first."""
    p, s = db.prices.c, db.shops.c
    first = first_day(month)
    per_shop = (select(p.premise_code, func.avg(p.price).label("average"))
                .where(p.item_code == code, p.date >= first, p.date < next_month(first),
                       p.premise_code.in_(codes))
                .group_by(p.premise_code)).subquery()
    rows = query(select(s.premise_code.label("code"), s.premise.label("name"), s.premise_type,
                        s.district, per_shop.c.average)
                 .join_from(per_shop, db.shops, per_shop.c.premise_code == s.premise_code))
    for row in rows:
        row["type"] = TYPE_OF.get(row.pop("premise_type"))
        row["average"] = round(float(row["average"]), 2)
    rows.sort(key=lambda row: (row["average"], row["name"]))
    return rows


def daily(query, code, month, codes):
    """The average price on each day of one month."""
    p = db.prices.c
    first = first_day(month)
    rows = query(select(p.date, func.avg(p.price).label("average"),
                        func.count(p.premise_code.distinct()).label("shops"))
                 .where(p.item_code == code, p.date >= first, p.date < next_month(first),
                        p.premise_code.in_(codes))
                 .group_by(p.date).order_by(p.date))
    return [{"date": row["date"].isoformat(), "average": round(float(row["average"]), 2),
             "shops": row["shops"]} for row in rows]


def build(query, stored_months, code, state=None, district=None, store=None, types=(),
          period=None, start=None, end=None):
    """Everything the dashboard shows."""
    i = db.items.c
    item = query(select(i.item_code.label("code"), i.item.label("name"), i.unit)
                 .where(i.item_code == code))
    if not item:
        raise NotFound("Item not found.")
    if not stored_months:
        raise NotFound("No prices have been loaded yet.")
    months = chosen_months(stored_months, period, start, end)

    shop = None
    if store is not None:
        shop = find_store(query, store)
        state, district, types = shop["state"], shop["district"], ()
    if not state:
        raise BadRequest("Choose a state or a store.")
    names = type_names(types)

    everywhere = item_stats(query, code, months, names)
    in_state = [row for row in everywhere if row["state"] == state]
    if shop:
        here = store_stats(query, code, store, months)
        codes = select(db.shops.c.premise_code).where(db.shops.c.premise_code == store)
    else:
        here = [row for row in in_state if not district or row["district"] == district]
        codes = shops_in(state, district, names)
    by_month = grouped(here, lambda row: row["month"])
    if not by_month:
        raise NotFound("No prices for this item here in this period.")

    trend, previous = [], None
    for month in months:
        rows = by_month.get(month, [])
        value = average(rows)
        trend.append({"month": month, "average": value, "shops": sum(r["shops"] for r in rows),
                      "change_pct": percent(value, previous)})
        previous = value

    first, latest = min(by_month), max(by_month)
    now = by_month[latest]
    value = average(now)

    # Districts of the state in the latest month, dearest first
    districts = [{"name": name, "average": average(rows), "shops": sum(r["shops"] for r in rows)}
                 for name, rows in grouped((r for r in in_state if r["month"] == latest),
                                           lambda r: r["district"]).items()]
    districts.sort(key=lambda d: (-d["average"], d["name"]))

    # A store or a district is compared with its state; a whole state with the country
    wider = in_state if (shop or district) else everywhere
    wider_value = average([row for row in wider if row["month"] == latest])
    compare = {"with": state if (shop or district) else None, "average": wider_value,
               "change_pct": percent(value, wider_value)}
    if district and not shop:
        compare["rank"] = 1 + [d["name"] for d in districts].index(district)
        compare["of"] = len(districts)

    by_type = []
    if not shop:
        for key, rows in grouped(now, lambda r: TYPE_OF.get(r["premise_type"])).items():
            if key:
                by_type.append({"type": key, "average": average(rows)})
        by_type.sort(key=lambda t: -t["average"])

    # For one store, the list shows the other stores of its district around it
    listed = shops_in(state, district, names)
    p = db.prices.c
    newest = query(select(func.max(p.date).label("day"))
                   .where(p.item_code == code, p.date >= first_day(latest),
                          p.date < next_month(first_day(latest)), p.premise_code.in_(codes)))[0]["day"]

    return {
        "item": item[0],
        "place": {"state": state, "district": district, "store": shop and {
            "code": shop["code"], "name": shop["name"], "type": TYPE_OF.get(shop["premise_type"])}},
        "types": list(types),
        "months": months,
        "latest_month": latest,
        "latest_date": newest.isoformat(),
        "summary": {
            "average": value,
            "shops": sum(row["shops"] for row in now),
            "records": sum(row["records"] for row in now),
            "lowest": min(row["lowest"] for row in now),
            "highest": max(row["highest"] for row in now),
            "first_month": first,
            "first_average": average(by_month[first]),
            "change_pct": percent(value, average(by_month[first])) if first != latest else None,
            "compare": compare,
        },
        "trend": trend,
        "daily": daily(query, code, latest, codes),
        "by_type": by_type,
        "districts": districts,
        "stores": stores_in_month(query, code, latest, listed),
    }


def records(query, stored_months, code, state=None, district=None, store=None, types=(),
            period=None, start=None, end=None):
    """The price records behind a view, for the CSV download."""
    if not stored_months:
        raise NotFound("No prices have been loaded yet.")
    months = chosen_months(stored_months, period, start, end)
    p, s, i = db.prices.c, db.shops.c, db.items.c
    if store is not None:
        find_store(query, store)
        codes = select(s.premise_code).where(s.premise_code == store)
    elif state:
        codes = shops_in(state, district, type_names(types))
    else:
        raise BadRequest("Choose a state or a store.")
    return query(select(p.date, i.item, i.unit, s.premise, s.premise_type, s.district, s.state, p.price)
                 .join_from(db.prices, db.shops, p.premise_code == s.premise_code)
                 .join(db.items, p.item_code == i.item_code)
                 .where(p.item_code == code, p.date >= first_day(months[0]),
                        p.date < next_month(first_day(months[-1])), p.premise_code.in_(codes))
                 .order_by(p.date, s.premise))
