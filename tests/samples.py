"""Small cleaned files, like the ones process.py writes."""
from datetime import date

import pandas as pd

ITEMS = [(1, "AYAM", "1kg"), (2, "TELUR", "10 biji"), (3, "GULA", "1kg")]  # no prices for GULA
SHOPS = [(10, "Kedai A", "Johor", "Muar"), (11, "Kedai B", "Johor", "Muar"),
         (12, "Kedai C", "Johor", "Segamat"), (13, "Kedai D", "Kedah", "Langkawi")]

# (date, premise_code, item_code, price)
SEPTEMBER = [(date(2026, 9, 5), 10, 1, 8.0), (date(2026, 9, 6), 10, 1, 10.0), (date(2026, 9, 6), 13, 1, 12.0)]
OCTOBER = [
    (date(2026, 10, 1), 10, 1, 99.0),  # replaced by the same shop's newer price below
    (date(2026, 10, 20), 10, 1, 7.0),
    (date(2026, 10, 21), 11, 1, 7.0),
    (date(2026, 10, 22), 12, 1, 11.0),
    (date(2026, 10, 23), 13, 1, 15.0),
    (date(2026, 10, 23), 13, 2, 5.0),
]


def write_cleaned(folder, months):
    """months: {"2026-09": rows, ...}"""
    pd.DataFrame([(code, name, unit, "BARANGAN", name) for code, name, unit in ITEMS],
                 columns=["item_code", "item", "unit", "item_group", "item_category"]
                 ).to_parquet(folder / "items.parquet", index=False)
    pd.DataFrame([(code, name, "Jalan 1", "Pasar", state, district) for code, name, state, district in SHOPS],
                 columns=["premise_code", "premise", "address", "premise_type", "state", "district"]
                 ).to_parquet(folder / "premises.parquet", index=False)
    for month, rows in months.items():
        pd.DataFrame(rows, columns=["date", "premise_code", "item_code", "price"]
                     ).to_parquet(folder / f"prices_{month}.parquet", index=False)
