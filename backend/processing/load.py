"""Load the cleaned files into the database (SQLite or PostgreSQL, see DATABASE_URL).

Usage: python backend/processing/load.py   (run process.py first)

The website stays up while this runs: rows go into new tables (items_new, ...), which are then
swapped in by renaming, in one short transaction. A failed run leaves the old tables as they were.
"""
import io
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from sqlalchemy import Date, func, insert as sql_insert, literal, select, text
from sqlalchemy.exc import OperationalError

import storage
from process import OUT

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import database as db  # noqa: E402

BATCH = 100_000  # rows per transaction, so other users of the database never wait long
TABLES = ("items", "shops", "prices", "monthly_stats")


def insert(connection, table, frame):
    """Add a DataFrame's rows to a table, in the fastest way the database offers."""
    columns = [column.name for column in table.columns]
    names = ", ".join(columns)
    frame = frame[columns]
    cursor = connection.connection.cursor()
    if connection.dialect.name == "postgresql":
        with cursor.copy(f"COPY {table.name} ({names}) FROM STDIN WITH (FORMAT csv)") as copy:
            part = io.StringIO()
            frame.to_csv(part, index=False, header=False)
            copy.write(part.getvalue())
    else:
        rows = frame.astype(object).where(frame.notna(), None)
        places = ", ".join("?" for _ in columns)
        cursor.executemany(f"INSERT INTO {table.name} ({names}) VALUES ({places})",
                           rows.itertuples(index=False, name=None))


def insert_in_batches(engine, table, frame):
    for start in range(0, len(frame), BATCH):
        with engine.begin() as connection:
            insert(connection, table, frame.iloc[start:start + BATCH])


def summarise(connection, new, month):
    """Fill monthly_stats_new for one month ("2026-09") from the price rows just loaded."""
    first = date.fromisoformat(f"{month}-01")
    p, s = new.prices.c, new.shops.c
    per_shop = (select(p.item_code, p.premise_code, func.count().label("records"),
                       func.avg(p.price).label("average"), func.min(p.price).label("lowest"),
                       func.max(p.price).label("highest"))
                .where(p.date >= first, p.date < (first + timedelta(days=32)).replace(day=1))
                .group_by(p.item_code, p.premise_code)).subquery()
    c = per_shop.c
    place = (s.state, s.district, s.premise_type)
    rows = (select(literal(first, Date), c.item_code, *place, func.count(), func.sum(c.records),
                   func.sum(c.average), func.min(c.lowest), func.max(c.highest))
            .join_from(per_shop, new.shops, c.premise_code == s.premise_code)
            .group_by(c.item_code, *place))
    names = [column.name for column in new.monthly_stats.columns]
    connection.execute(sql_insert(new.monthly_stats).from_select(names, rows))


def fill_new_tables(engine, folder, files):
    """Create the "_new" tables and fill them. Returns the number of price rows."""
    new = db.make_tables("_new")
    with engine.begin() as connection:
        new.metadata.drop_all(connection)  # left over from a failed run
        new.metadata.create_all(connection)

    items = pd.read_parquet(folder / "items.parquet").astype({"item_code": int})
    shops = pd.read_parquet(folder / "premises.parquet").astype({"premise_code": int})
    insert_in_batches(engine, new.items, items)
    insert_in_batches(engine, new.shops, shops)

    total = 0
    for file in files:  # one month at a time, to save memory
        prices = pd.read_parquet(file).astype({"premise_code": int, "item_code": int})
        prices["date"] = prices.date.astype(str).str[:10]  # YYYY-MM-DD
        insert_in_batches(engine, new.prices, prices)
        total += len(prices)
        print(f"{file.name}: loaded {len(prices):,} rows")

    print("Adding indexes so searches are fast ...")
    run = int(time.time() * 1000)  # index names must differ from the ones still in use
    with engine.begin() as connection:
        for name, (table, columns) in db.INDEXES.items():
            connection.execute(text(f"CREATE INDEX {name}_{run} ON {table}_new ({columns})"))
    print("Working out the monthly figures ...")
    for file in files:
        with engine.begin() as connection:
            summarise(connection, new, file.stem.removeprefix("prices_"))
    with engine.begin() as connection:
        for name in TABLES:
            connection.execute(text(f"ANALYZE {name}_new"))  # lets the database plan searches well
        stored = connection.scalar(select(func.count()).select_from(new.prices))
    if stored != total:
        raise RuntimeError(f"prices_new holds {stored:,} rows, expected {total:,}; nothing was swapped")
    return total


def rename_statements():
    for name in TABLES:
        yield f"DROP TABLE IF EXISTS {name}"
        yield f"ALTER TABLE {name}_new RENAME TO {name}"


def swap(engine, attempts=5):
    """Replace the old tables with the new ones, all at once."""
    for attempt in range(1, attempts + 1):
        try:
            if engine.dialect.name == "sqlite":
                # Python's sqlite3 does not start a transaction for DROP/ALTER, so do it by hand.
                with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                    connection.exec_driver_sql("BEGIN IMMEDIATE")
                    try:
                        for statement in rename_statements():
                            connection.exec_driver_sql(statement)
                        connection.exec_driver_sql("COMMIT")
                    except Exception:
                        connection.exec_driver_sql("ROLLBACK")
                        raise
            else:
                with engine.begin() as connection:
                    connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
                    for statement in rename_statements():
                        connection.exec_driver_sql(statement)
            return
        except OperationalError:
            if attempt == attempts:
                raise
            print("The database is busy; trying the swap again ...")
            time.sleep(attempt)


def month_counts(engine, months):
    """{"2026-09": rows now in the database for that month, ...}"""
    counts = {}
    with engine.connect() as connection:
        for month in months:
            first = date.fromisoformat(f"{month}-01")
            after = (first + timedelta(days=32)).replace(day=1)
            counts[month] = connection.scalar(select(func.count()).select_from(db.prices)
                                              .where(db.prices.c.date >= first, db.prices.c.date < after))
    return counts


def load(folder):
    """Load every cleaned file in the folder. Returns {month: rows now in the database}."""
    files = sorted(folder.glob("prices_*.parquet"))
    if not files:
        raise SystemExit(f"No cleaned files in {folder}. Run backend/processing/process.py first.")

    engine = db.make_engine()
    try:
        if engine.dialect.name == "sqlite":
            # WAL mode lets the website keep reading while this writes.
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                connection.exec_driver_sql("PRAGMA journal_mode=WAL")
        total = fill_new_tables(engine, folder, files)
        swap(engine)
        print(f"Database ready ({engine.dialect.name}): {total:,} price rows")
        return month_counts(engine, [file.stem.removeprefix("prices_") for file in files])
    finally:
        engine.dispose()


def main():
    with storage.processed_folder(OUT) as folder:
        load(folder)


if __name__ == "__main__":
    main()
