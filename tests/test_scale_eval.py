"""The at-scale evaluation, on a small synthetic stand-in for the public dataset (no download needed)."""

import random
from pathlib import Path

import pandas as pd

from recon.scale_eval import build, evaluate, evaluate_wrong_mappings

MONTHS = ["January", "February", "March"]


def fake_hotels(path: Path, n: int = 600) -> Path:
    rng = random.Random(1)
    rows = [{
        "hotel": rng.choice(["City Hotel", "Resort Hotel"]), "is_canceled": 0,
        "arrival_date_year": 2017, "arrival_date_month": rng.choice(MONTHS),
        "arrival_date_day_of_month": rng.randint(1, 28),
        "stays_in_weekend_nights": rng.randint(0, 2), "stays_in_week_nights": rng.randint(1, 5),
        "adr": round(rng.uniform(40, 300), 2),
    } for _ in range(n)]
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def test_every_planted_trap_gets_the_right_status(tmp_path):
    data = build(fake_hotels(tmp_path / "hotels.csv"), n_bookings=500, seed=3)
    report = evaluate(data)
    assert report.statements > 10
    assert report.errors() == []
    assert {"matched", "partially_billed", "duplicate_on_statement", "missing_on_statement"} <= \
        {row["status"] for row in report.per_status()}


def test_wrong_mappings_never_produce_silent_matches(tmp_path):
    data = build(fake_hotels(tmp_path / "hotels.csv"), n_bookings=500, seed=3)
    result = evaluate_wrong_mappings(data)
    assert result["net and gross swapped"]["silently_matched"] == 0
    assert result["wrong decimal separator"]["silently_matched"] == 0
    assert result["correct mapping (false alarms)"]["drift_flagged"] == 0
    swapped = result["net and gross swapped"]
    assert swapped["drift_caught"] >= 0.9 * swapped["statements_checkable"]
