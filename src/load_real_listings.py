"""
Replace the simulated competitor set with REAL comparable listings from
Inside Airbnb (Paris, scraped 2026-09-16).

Download first (about 40 MB):
    curl -L -o data/real/listings.csv.gz \
      https://data.insideairbnb.com/france/ile-de-france/paris/2026-09-16/data/listings.csv.gz

Comparable set = what a guest looking at our listing would also see:
  * Le Marais area: neighbourhoods Temple (3e) and Hotel-de-Ville (4e)
  * Entire home/apt, exactly 1 bedroom
  * Active: at least one review in the last 12 months, has a price
  * Short-stay market only: minimum_nights < 30 (drops mid-term rentals)
  * Price trimmed to the 1st-99th percentile (drops data-entry outliers)

Writes data/raw/competitor_listings.csv in the same schema as the simulated file,
so the SQL pipeline runs unchanged. Inside Airbnb does not publish cleaning fees,
so cleaning_fee is left empty.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "real" / "listings.csv.gz"
OUT = ROOT / "data" / "raw" / "competitor_listings.csv"
SNAPSHOT = "Inside Airbnb Paris 2026-09-16"

COLS = ["id", "neighbourhood_cleansed", "room_type", "bedrooms", "accommodates", "price",
        "review_scores_rating", "number_of_reviews", "number_of_reviews_ltm",
        "minimum_nights", "estimated_occupancy_l365d"]


def main() -> None:
    if not SRC.exists():
        raise SystemExit(f"Missing {SRC}. Download it first (see the docstring).")
    df = pd.read_csv(SRC, usecols=COLS, low_memory=False)
    n_all = len(df)

    df = df[df.neighbourhood_cleansed.isin(["Temple", "Hôtel-de-Ville"])
            & (df.room_type == "Entire home/apt") & (df.bedrooms == 1)]
    n_area = len(df)
    df = df[df.price.notna() & (df.number_of_reviews_ltm > 0) & (df.minimum_nights < 30)].copy()
    n_active = len(df)

    df["nightly_price"] = df.price.str.replace(r"[$,]", "", regex=True).astype(float)
    lo, hi = df.nightly_price.quantile([0.01, 0.99])
    df = df[df.nightly_price.between(lo, hi)]

    hood = {"Temple": "Paris 3e - Le Marais", "Hôtel-de-Ville": "Paris 4e - Hotel-de-Ville"}
    out = pd.DataFrame({
        "listing_id": "IA-" + df.id.astype(str),
        "neighbourhood": df.neighbourhood_cleansed.map(hood),
        "room_type": df.room_type,
        "bedrooms": df.bedrooms.astype(int),
        "accommodates": df.accommodates.astype(int),
        "nightly_price": df.nightly_price.round(2),
        "cleaning_fee": pd.NA,                     # not published by Inside Airbnb
        "rating": df.review_scores_rating,
        "review_count": df.number_of_reviews.astype(int),
        "min_nights": df.minimum_nights.astype(int),
        "occupancy_rate": (df.estimated_occupancy_l365d / 365).round(2),  # share of the year booked
        "source": SNAPSHOT,
    })
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, index=False)
    print(f"{n_all:,} Paris listings -> {n_area:,} Marais 1BR entire homes -> "
          f"{n_active:,} active short-stay -> {len(out):,} after trimming price outliers "
          f"(EUR {lo:.0f}-{hi:.0f})")
    print(f"median price EUR {out.nightly_price.median():.0f}, "
          f"1-night stays allowed: {100 * (out.min_nights == 1).mean():.0f}%")


if __name__ == "__main__":
    main()
