"""
Generate a realistic synthetic dataset for the Airbnb conversion case study.

Scenario: "Bright 1BR in Le Marais" (Paris 3e) gets ~10,000 listing views in a
quarter but only ~100 bookings. We simulate:

  * raw/sessions.csv            one row per listing-page session
  * raw/events.csv              clickstream (long format, JSON properties)
  * raw/competitor_listings.csv comparable 1BR listings in Paris 3e/4e
  * raw/experiment_sessions.csv / experiment_events.csv
                                a 50/50 A/B test run after the diagnosis

Root causes are planted on purpose so the analysis has something to find:
  1. Nightly price ~25% above the SIMULATED comparable listings (a hypothesis the
     real Inside Airbnb benchmark later rejects -- see load_real_listings.py)
  2. Cleaning fee (EUR 85) far above market -> "fee shock" at the price breakdown,
     much worse for short stays
  3. 2-night minimum silently rejects 1-night requests
  4. Mobile checkout converts far worse than desktop (payment-step friction)

Everything is seeded, so the dataset is reproducible.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"

SERVICE_FEE_RATE = 0.14  # guest service fee as a share of (nights*price + cleaning)


@dataclass
class ListingConfig:
    listing_id: str = "L-MARAIS-001"
    nightly_price: float = 189.0
    cleaning_fee: float = 85.0
    min_nights: int = 2
    show_total_upfront: bool = False   # total incl. fees shown on listing page?
    mobile_checkout_fixed: bool = False


@dataclass
class FunnelParams:
    p_engaged: dict = field(default_factory=lambda: {"desktop": 0.60, "mobile": 0.52, "tablet": 0.56})
    p_dates_selected: float = 0.385
    p_booked_out: float = 0.11            # requested dates already taken
    p_price_viewed_base: float = 0.55     # clicks "Reserve" -> sees full breakdown
    checkout_base: float = 0.62           # checkout propensity with zero fee shock
    checkout_shock_slope: float = 1.55    # how hard fee shock hurts
    p_book: dict = field(default_factory=lambda: {"desktop": 0.46, "mobile": 0.24, "tablet": 0.36})


def price_quote(cfg: ListingConfig, nights: int) -> dict:
    base = cfg.nightly_price * nights
    service = round(SERVICE_FEE_RATE * (base + cfg.cleaning_fee), 2)
    total = round(base + cfg.cleaning_fee + service, 2)
    return {
        "nightly_price": cfg.nightly_price,
        "nights": nights,
        "base_amount": round(base, 2),
        "cleaning_fee": cfg.cleaning_fee,
        "service_fee": service,
        "total_amount": total,
        # fee shock: how much the total exceeds what the guest expected (price x nights)
        "fee_shock_pct": round((total - base) / base, 4),
    }


def simulate(
    n_sessions: int,
    start: datetime,
    days: int,
    cfg: ListingConfig,
    fp: FunnelParams,
    rng: np.random.Generator,
    session_prefix: str = "S",
    variant: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    devices = rng.choice(["mobile", "desktop", "tablet"], size=n_sessions, p=[0.62, 0.33, 0.05])
    sources = rng.choice(["search", "wishlist", "external", "direct"], size=n_sessions, p=[0.70, 0.10, 0.12, 0.08])
    nights = rng.choice([1, 2, 3, 4, 5, 6, 7], size=n_sessions, p=[0.18, 0.24, 0.22, 0.14, 0.09, 0.05, 0.08])
    guests = rng.choice([1, 2, 3, 4], size=n_sessions, p=[0.22, 0.58, 0.12, 0.08])
    lead_days = rng.gamma(shape=2.0, scale=14.0, size=n_sessions).astype(int) + 1

    sessions, events = [], []
    for i in range(n_sessions):
        sid = f"{session_prefix}{i+1:06d}"
        uid = f"U{rng.integers(1, int(n_sessions * 0.8)):06d}"
        ts = start + timedelta(seconds=float(rng.uniform(0, days * 86400)))
        dev, src, n, g = devices[i], sources[i], int(nights[i]), int(guests[i])
        checkin = (ts + timedelta(days=int(lead_days[i]))).date()
        quote = price_quote(cfg, n)

        sessions.append({
            "session_id": sid, "user_id": uid, "listing_id": cfg.listing_id,
            "session_start": ts.isoformat(timespec="seconds"), "device": dev,
            "traffic_source": src, "guests": g, "nights_requested": n,
            "checkin_date": checkin.isoformat(), "lead_time_days": int(lead_days[i]),
            **({"variant": variant} if variant else {}),
        })

        t = ts

        def emit(name: str, props: dict | None = None, gap=(2, 40)):
            nonlocal t
            t = t + timedelta(seconds=float(rng.uniform(*gap)))
            events.append({
                "session_id": sid, "event_name": name,
                "event_ts": t.isoformat(timespec="seconds"),
                "properties": json.dumps(props or {}),
            })

        view_props = {"displayed_price": cfg.nightly_price}
        if cfg.show_total_upfront:
            view_props["displayed_total"] = quote["total_amount"]
        emit("listing_view", view_props, gap=(0, 0))

        # 1. engagement (photos / reviews / scroll)
        if rng.random() > fp.p_engaged[dev]:
            continue
        emit("listing_engaged", {"photos_viewed": int(rng.integers(3, 25))}, gap=(15, 120))

        # 2. date selection
        if rng.random() > fp.p_dates_selected:
            continue
        emit("dates_selected", {"checkin": checkin.isoformat(), "nights": n, "guests": g})

        # 3. availability (min-night rule + already-booked dates)
        if n < cfg.min_nights:
            emit("dates_unavailable", {"reason": "min_nights", "min_nights": cfg.min_nights})
            continue
        if rng.random() < fp.p_booked_out:
            emit("dates_unavailable", {"reason": "already_booked"})
            continue

        # 4. click Reserve -> full price breakdown. Higher displayed price = fewer clicks.
        # If total is shown upfront, people who'd be shocked self-select out earlier,
        # but those who continue are not surprised later.
        p_reserve = fp.p_price_viewed_base * (189.0 / cfg.nightly_price) ** 1.2
        if src == "wishlist":
            p_reserve *= 1.25
        if rng.random() > min(p_reserve, 0.95):
            continue
        emit("price_breakdown_viewed", quote)

        # 5. checkout start -- fee shock is the killer
        shock = quote["fee_shock_pct"]
        if cfg.show_total_upfront:
            shock *= 0.45  # expectation already set on listing page
        p_checkout = max(0.03, fp.checkout_base - fp.checkout_shock_slope * max(0.0, shock - 0.15))
        if rng.random() > p_checkout:
            emit("checkout_abandoned", {"stage": "price_breakdown"}, gap=(5, 60))
            continue
        emit("checkout_started", {"total_amount": quote["total_amount"]})

        # 6. payment / booking confirmation
        p_book = fp.p_book[dev]
        if cfg.mobile_checkout_fixed and dev == "mobile":
            p_book = 0.40
        if rng.random() > p_book:
            emit("payment_failed" if rng.random() < 0.55 else "checkout_abandoned",
                 {"stage": "payment"}, gap=(20, 180))
            continue
        emit("booking_confirmed", {"total_amount": quote["total_amount"], "nights": n})

    return pd.DataFrame(sessions), pd.DataFrame(events)


def competitor_listings(rng: np.random.Generator, n: int = 60) -> pd.DataFrame:
    hoods = rng.choice(["Paris 3e - Le Marais", "Paris 4e - Hotel-de-Ville"], size=n, p=[0.6, 0.4])
    price = np.round(rng.lognormal(mean=np.log(151), sigma=0.17, size=n))
    cleaning = np.round(np.clip(rng.normal(45, 15, size=n), 0, 110))
    rating = np.round(np.clip(rng.normal(4.72, 0.12, size=n), 4.2, 5.0), 2)
    reviews = rng.negative_binomial(3, 0.03, size=n)
    min_n = rng.choice([1, 2, 3], size=n, p=[0.62, 0.30, 0.08])
    occ = np.round(np.clip(rng.normal(0.74, 0.09, size=n), 0.35, 0.97), 2)
    return pd.DataFrame({
        "listing_id": [f"C-{i+1:03d}" for i in range(n)],
        "neighbourhood": hoods, "room_type": "Entire home/apt", "bedrooms": 1,
        "accommodates": rng.choice([2, 3, 4], size=n, p=[0.55, 0.25, 0.20]),
        "nightly_price": price, "cleaning_fee": cleaning, "rating": rating,
        "review_count": reviews, "min_nights": min_n, "occupancy_rate": occ,
        "source": "simulated",
    })


def main() -> None:
    rng = np.random.default_rng(SEED)
    RAW.mkdir(parents=True, exist_ok=True)

    # --- Baseline quarter: Jul 1 - Sep 29, 2026 -----------------------------------
    cfg = ListingConfig()
    s, e = simulate(10_000, datetime(2026, 7, 1), 90, cfg, FunnelParams(), rng)
    s.to_csv(RAW / "sessions.csv", index=False)
    e.to_csv(RAW / "events.csv", index=False)

    # Our listing's own attributes (for benchmarking)
    pd.DataFrame([{
        "listing_id": cfg.listing_id, "neighbourhood": "Paris 3e - Le Marais",
        "room_type": "Entire home/apt", "bedrooms": 1, "accommodates": 3,
        "nightly_price": cfg.nightly_price, "cleaning_fee": cfg.cleaning_fee,
        "rating": 4.84, "review_count": 112, "min_nights": cfg.min_nights,
        "occupancy_rate": None,
    }]).to_csv(RAW / "our_listing.csv", index=False)

    competitor_listings(rng).to_csv(RAW / "competitor_listings.csv", index=False)

    # --- A/B test: Oct 5 - Nov 15, 2026 -------------------------------------------
    # B = "transparent pricing": nightly price UNCHANGED at 189 (the real benchmark
    #     shows it is already below market), cleaning fee 40, all-in total shown
    #     upfront, 1-night stays allowed. Mobile checkout unchanged (kept out of
    #     the test so we isolate the fee/min-stay hypothesis).
    n_exp = 10_000
    a_cfg = ListingConfig()
    b_cfg = ListingConfig(nightly_price=189.0, cleaning_fee=40.0, min_nights=1, show_total_upfront=True)
    sa, ea = simulate(n_exp // 2, datetime(2026, 10, 5), 42, a_cfg, FunnelParams(), rng, "XA", "A_control")
    sb, eb = simulate(n_exp // 2, datetime(2026, 10, 5), 42, b_cfg, FunnelParams(), rng, "XB", "B_treatment")
    pd.concat([sa, sb]).to_csv(RAW / "experiment_sessions.csv", index=False)
    pd.concat([ea, eb]).to_csv(RAW / "experiment_events.csv", index=False)

    print(f"baseline sessions={len(s):,} events={len(e):,} "
          f"bookings={(e.event_name == 'booking_confirmed').sum()}")
    print(f"experiment sessions={len(sa)+len(sb):,} "
          f"bookings A={(ea.event_name == 'booking_confirmed').sum()} "
          f"B={(eb.event_name == 'booking_confirmed').sum()}")


if __name__ == "__main__":
    main()
