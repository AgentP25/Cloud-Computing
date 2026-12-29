import pandas as pd

import process


def lookups(folder):
    pd.DataFrame({"item_code": [1, 2, -1], "item": [" AYAM ", "TELUR", "UNKNOWN"]}
                 ).to_parquet(folder / "lookup_item.parquet")
    pd.DataFrame({"premise_code": [10, 11, -1], "premise": ["  Kedai A ", "Premis Test ", "Nowhere"]}
                 ).to_parquet(folder / "lookup_premise.parquet")


def prices(*rows):
    """rows of (item_code, price), each in shop 10"""
    return pd.DataFrame({"item_code": [r[0] for r in rows], "premise_code": 10, "price": [r[1] for r in rows]})


ITEMS = pd.DataFrame({"item_code": [1, 2]})
SHOPS = pd.DataFrame({"premise_code": [10]})


def test_text_is_trimmed_and_test_entries_dropped(tmp_path):
    lookups(tmp_path)
    assert list(process.clean_items(tmp_path).item) == ["AYAM", "TELUR"]  # code -1 is gone
    assert list(process.clean_premises(tmp_path).premise) == ["Kedai A"]  # -1 and PREMIS TEST are gone


def test_invalid_prices_are_dropped():
    raw = prices((1, 5.0), (1, 0.0), (1, -2.0), (1, None), (99, 5.0))
    raw = pd.concat([raw, pd.DataFrame({"item_code": [1], "premise_code": [999], "price": [5.0]})])
    cleaned, invalid, outliers = process.clean_prices(raw, ITEMS, SHOPS)
    assert list(cleaned.price) == [5.0]
    assert (invalid, outliers) == (5, 0)


def test_outliers_are_dropped_on_both_sides():
    # median 10, so only prices above 50 or below 2 go; exactly 50 and 2 stay
    raw = prices(*[(1, price) for price in (10, 10, 10, 10, 50, 2, 51, 1.9, 999)])
    cleaned, invalid, outliers = process.clean_prices(raw, ITEMS, SHOPS)
    assert sorted(cleaned.price) == [2, 10, 10, 10, 10, 50]
    assert (invalid, outliers) == (0, 3)


def test_each_item_has_its_own_median():
    raw = prices(*[(1, 10)] * 5, *[(2, 1000)] * 5)
    assert process.clean_prices(raw, ITEMS, SHOPS)[2] == 0


def test_fewer_than_five_prices_means_no_filtering():
    raw = prices((1, 10), (1, 10), (1, 10), (1, 999))
    cleaned, _, outliers = process.clean_prices(raw, ITEMS, SHOPS)
    assert (len(cleaned), outliers) == (4, 0)


def test_outlier_factor_is_a_setting(monkeypatch):
    monkeypatch.setenv("OUTLIER_FACTOR", "2")
    assert process.outlier_factor() == 2
