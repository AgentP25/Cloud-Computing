"""Clean the raw PriceCatcher files. No averages yet.

Usage: python backend/processing/process.py
Reads  data/raw/pricecatcher/   (downloaded by the collector)
Writes data/processed/          (cleaned copies; the raw files are not changed)
With PC_STORAGE=s3 it reads from raw/pricecatcher/ and writes to processed/ in the bucket.
"""
import os
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

import storage

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
DATA = ROOT / os.environ.get("PC_LOCAL_DIR", "./data")
RAW = DATA / os.environ.get("PC_PREFIX", "raw/pricecatcher")
OUT = DATA / "processed"


def trim_text(table):
    """Remove spaces at the start and end of every text column."""
    for column in table.columns:
        if pd.api.types.is_string_dtype(table[column]):
            table[column] = table[column].str.strip()
    return table


def clean_items(folder):
    items = trim_text(pd.read_parquet(folder / "lookup_item.parquet"))
    return items[items.item_code >= 0]  # also drops rows with no code


def clean_premises(folder):
    premises = trim_text(pd.read_parquet(folder / "lookup_premise.parquet"))
    premises = premises.dropna(subset=["premise_code"])
    premises = premises[premises.premise_code != -1]
    # The source data holds dummy shops called "Premis Test"; their prices are dropped with them.
    return premises[premises.premise.str.upper() != "PREMIS TEST"]


MIN_PRICES_FOR_OUTLIERS = 5  # with fewer prices than this, the median says too little


def outlier_factor():
    factor = float(os.environ.get("OUTLIER_FACTOR") or 5)
    if not factor > 1:
        raise SystemExit("OUTLIER_FACTOR must be a number above 1")
    return factor


def drop_invalid(prices, items, premises):
    prices = prices[prices.price > 0]  # also drops empty prices
    prices = prices[prices.item_code.isin(items.item_code)]
    return prices[prices.premise_code.isin(premises.premise_code)]


def drop_outliers(prices, factor):
    """Drop typing mistakes: prices far from the item's median for the month being cleaned."""
    by_item = prices.groupby("item_code").price
    median, count = by_item.transform("median"), by_item.transform("size")
    outlier = (count >= MIN_PRICES_FOR_OUTLIERS) & (
        (prices.price > median * factor) | (prices.price < median / factor))
    return prices[~outlier]


def clean_prices(prices, items, premises, factor=5):
    """Returns (the rows to keep, how many were invalid, how many were outliers)."""
    valid = drop_invalid(prices, items, premises)
    cleaned = drop_outliers(valid, factor)
    return cleaned, len(prices) - len(valid), len(valid) - len(cleaned)


def save(table, folder, name):
    table.to_parquet(folder / name, index=False)
    storage.upload_processed(folder / name)


def process(folder, out, outliers=None):
    """Clean the raw files in `folder` into `out`. Returns {month: rows} for the price files.

    Pass a dictionary as `outliers` to get {month: rows dropped as outliers} filled in.
    """
    factor = outlier_factor()
    items = clean_items(folder)
    premises = clean_premises(folder)
    save(items, out, "items.parquet")
    save(premises, out, "premises.parquet")
    print(f"items: {len(items):,}   shops: {len(premises):,}")

    # One month at a time, so it does not need much memory.
    months = {}
    for file in sorted(folder.glob("pricecatcher_*.parquet")):
        raw = pd.read_parquet(file)
        cleaned, invalid, dropped = clean_prices(raw, items, premises, factor)
        month = file.stem.removeprefix("pricecatcher_")
        save(cleaned, out, f"prices_{month}.parquet")
        months[month] = len(cleaned)
        if outliers is not None:
            outliers[month] = dropped
        print(f"prices_{month}.parquet: kept {len(cleaned):,}, dropped {invalid + dropped:,} "
              f"(invalid {invalid:,}, outliers {dropped:,})")
    return months


def main():
    with storage.raw_folder(RAW) as folder, storage.work_folder(OUT) as out:
        if not process(folder, out):
            print("No raw price files to clean.")


if __name__ == "__main__":
    main()
