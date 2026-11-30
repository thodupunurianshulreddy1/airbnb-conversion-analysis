# Airbnb Listing Conversion Analysis

**Business question:** an Airbnb listing gets 10,000 views in a quarter but only ~100 bookings (≈1% conversion). Why, and what should the host change?

End-to-end analytics project: clickstream → DuckDB SQL pipeline → benchmark against **1,305 real Paris listings** → statistical diagnosis → recommendations → A/B test readout.

> **Data:** competitor benchmark = real [Inside Airbnb](https://insideairbnb.com) Paris snapshot (16 Sep 2026, used under its Creative Commons Attribution 4.0 licence). The listing's own clickstream and the A/B test are **simulated** (seeded, reproducible), because Airbnb does not publish view-to-booking funnels.

## Key findings

| # | Question | Finding |
|---|---|---|
| 1 | Pricing | **Hypothesis rejected by real data.** €189/night vs a €274 median across 1,305 real Le Marais 1-bedrooms (−31%; only 16% are cheaper), with a market-level rating (4.84 vs 4.83). Cutting price would lose revenue |
| 2 | Hidden costs | €85 cleaning + service fees add 40% to a 2-night stay (€528 all-in). When fees add ≥30%, checkout rate drops from 51.5% to 29.7% (p ≈ 2e-10) |
| 3 | Funnel | 17.6% of date selections rejected by a 2-night minimum (43% of real comps accept 1 night); mobile checkout completes 19.4% vs 44.2% on desktop (p ≈ 3e-6) |
| 4 | Recommendations | Keep the price, cut cleaning fee to ~€40 and show the all-in total upfront, allow 1-night stays, fix mobile payment separately |
| 5 | Impact (A/B test) | Conversion 1.08% → 2.12% (+96%, p ≈ 3e-5). Host revenue per view +39% (€9.42 → €13.13); 95% CI −€0.27 to +€7.55 just crosses zero, so keep monitoring |

Full write-up: [`outputs/findings.md`](outputs/findings.md)

## Project structure

```
src/generate_data.py   # seeded simulation: sessions, events (JSON props), competitors, A/B test
src/load_real_listings.py # real Inside Airbnb Paris listings -> comparable set (replaces simulated comps)
sql/01_staging.sql     # raw CSV -> typed staging tables, JSON property extraction
sql/02_marts.sql       # session-level funnel fact + analysis marts (funnel, fees, pricing, device, experiment)
src/run_pipeline.py    # runs the SQL in DuckDB, exports marts to outputs/marts/*.csv
src/analysis.py        # z-tests, bootstrap CI, power calc, opportunity sizing -> findings.md + metrics.json
```

## Run it

```bash
pip install duckdb pandas numpy scipy
python src/generate_data.py   # -> data/raw/ (simulated funnel + simulated comps)

# real competitor benchmark (~40 MB download)
mkdir -p data/real
curl -L -o data/real/listings.csv.gz \
  https://data.insideairbnb.com/france/ile-de-france/paris/2026-09-16/data/listings.csv.gz
python src/load_real_listings.py  # overwrites data/raw/competitor_listings.csv with real comps

python src/run_pipeline.py    # -> warehouse.duckdb, outputs/marts/
python src/analysis.py        # -> outputs/findings.md, outputs/metrics.json
```

## Data model

- `sessions`: one row per listing-page visit (device, traffic source, nights, guests, lead time)
- `events`: clickstream in long format: `listing_view → listing_engaged → dates_selected → (dates_unavailable) → price_breakdown_viewed → checkout_started → booking_confirmed`, plus `checkout_abandoned` / `payment_failed`. Properties are JSON (price quote, fee shock, reason).
- `competitor_listings`: real comparable listings from Inside Airbnb — entire 1-bedroom homes in Temple (3e) and Hôtel-de-Ville (4e), reviewed in the last 12 months, minimum stay < 30 nights, price trimmed to the 1st–99th percentile (77,149 → 1,305 listings). Falls back to 60 simulated comps if the real file isn't loaded
- `experiment_sessions` / `experiment_events`: 50/50 test, A = current listing, B = €165/night, €40 cleaning, total shown upfront, 1-night stays allowed

## Methods

- **Funnel analysis**: session-level step flags with `MAX(CASE WHEN ...)`, step conversion via window functions (`LAG`, `FIRST_VALUE`)
- **Benchmarking**: percentiles (`QUANTILE_CONT`) against real comparable listings; the "overpriced" hypothesis from the original case study is tested and rejected
- **Fee shock**: (total − price×nights) / price×nights; checkout rate by shock band, two-proportion z-test, point-biserial correlation
- **A/B test**: two-proportion z-test on conversion; 5,000-resample bootstrap CI on host revenue per view (the metric the host actually cares about); sample-size calculation for a 30% MDE
- **Opportunity sizing**: counterfactual bookings per fix (overlapping, not additive)

## Limitations / next steps

- Funnel and A/B test are simulated: with a real host's data, swap in their event logs
- Inside Airbnb publishes no cleaning fees, so the fee finding rests on funnel data, not a market benchmark
- The largest raw drop (engaged → dates selected) can't be explained without more tracking (search-result comparisons, calendar opens)
- Booking more nights is capped by calendar capacity; a real test should also track occupancy and cancellations

## Resume bullet

*Built an end-to-end conversion analysis for a Paris short-term rental (DuckDB/SQL + Python): modelled a 10k-session clickstream into funnel marts and benchmarked against 1,305 real Inside Airbnb listings, which rejected the overpricing hypothesis and isolated three real causes of a 1% conversion rate (fee shock, minimum-stay rule, mobile payment); designed an A/B test that doubled conversion (p < 0.001) with bootstrap analysis of revenue impact.*
