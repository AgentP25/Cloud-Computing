"""The database and its tables. SQLite or PostgreSQL, chosen only by DATABASE_URL."""
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from dotenv import load_dotenv
from sqlalchemy import Column, Date, Float, Integer, MetaData, Table, Text, create_engine
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def database_url():
    # For Amazon RDS: postgresql://user:password@<rds-endpoint>:5432/pricetracker?sslmode=require
    # On EC2 the user-data script builds it from the settings in SSM and puts it in .env.
    url = os.environ.get("DATABASE_URL") or "sqlite:///data/pricetracker.db"
    if url.startswith("sqlite:///"):
        # A relative path means "from the project folder", wherever the script is run.
        return "sqlite:///" + (ROOT / url.removeprefix("sqlite:///")).resolve().as_posix()
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")  # use psycopg 3
    return url


def make_engine(read_only=False):
    """read_only is for the website: it can never create or change the database."""
    url = database_url()
    if url.startswith("sqlite:///"):
        path = Path(url.removeprefix("sqlite:///"))
        if not read_only:
            path.parent.mkdir(parents=True, exist_ok=True)
            return create_engine(url, connect_args={"timeout": 60})

        def connect():
            # mode=rw: fail if the file is missing instead of creating an empty one.
            connection = sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True, timeout=30,
                                         check_same_thread=False)
            connection.execute("PRAGMA query_only = ON")
            return connection

        return create_engine("sqlite://", creator=connect, poolclass=NullPool)
    try:
        # A short connect timeout keeps /health quick when the database is unreachable.
        return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 3})
    except Exception:
        # The original message can contain the whole address, password included.
        raise SystemExit("DATABASE_URL is not a valid database address") from None


def make_tables(suffix=""):
    """The tables. load.py fills copies ending in "_new" and then swaps them in."""
    metadata = MetaData()
    items = Table(
        "items" + suffix, metadata,
        Column("item_code", Integer, primary_key=True, autoincrement=False),
        Column("item", Text), Column("unit", Text),
        Column("item_group", Text), Column("item_category", Text),
    )
    shops = Table(
        "shops" + suffix, metadata,
        Column("premise_code", Integer, primary_key=True, autoincrement=False),
        Column("premise", Text), Column("address", Text), Column("premise_type", Text),
        Column("state", Text), Column("district", Text),
    )
    prices = Table(
        "prices" + suffix, metadata,
        Column("date", Date), Column("premise_code", Integer),
        Column("item_code", Integer), Column("price", Float),
    )
    # Worked out by load.py: one row per month, item, district and kind of shop.
    monthly_stats = Table(
        "monthly_stats" + suffix, metadata,
        Column("month", Date), Column("item_code", Integer),
        Column("state", Text), Column("district", Text), Column("premise_type", Text),
        Column("shops", Integer), Column("records", Integer),
        Column("sum_average", Float),  # the sum of each shop's average: divide by shops
        Column("lowest", Float), Column("highest", Float),
    )
    return SimpleNamespace(metadata=metadata, items=items, shops=shops, prices=prices,
                           monthly_stats=monthly_stats)


_tables = make_tables()
items, shops, prices = _tables.items, _tables.shops, _tables.prices
monthly_stats = _tables.monthly_stats

# Created by load.py after the rows are in: name -> (table, columns)
INDEXES = {"prices_by_item": ("prices", "item_code, date"), "prices_by_date": ("prices", "date"),
           "stats_by_item": ("monthly_stats", "item_code, month")}
