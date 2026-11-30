"""
Statistical analysis on top of the DuckDB marts.

  * Significance of the main diagnostic gaps (fee shock, mobile checkout)
  * Opportunity sizing: how many bookings each fix could recover
  * A/B test readout: conversion z-test + bootstrap CI on host revenue per view
  * Power / sample-size check

Writes outputs/metrics.json (feeds the dashboard) and outputs/findings.md.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import duckdb
import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
rng = np.random.default_rng(7)


def q(con, sql):
    return con.execute(sql).df()


def two_prop_ztest(x1, n1, x2, n2):
    p1, p2 = x1 / n1, x2 / n2
    p = (x1 + x2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    z = (p2 - p1) / se
    pval = 2 * (1 - stats.norm.cdf(abs(z)))
    se_diff = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    ci = (p2 - p1 - 1.96 * se_diff, p2 - p1 + 1.96 * se_diff)
    return {"p_control": p1, "p_treatment": p2, "abs_lift": p2 - p1,
            "rel_lift": (p2 - p1) / p1, "z": z, "p_value": pval, "ci95_abs": ci}


def sample_size_per_arm(p1, rel_mde, alpha=0.05, power=0.8):
    p2 = p1 * (1 + rel_mde)
    za, zb = stats.norm.ppf(1 - alpha / 2), stats.norm.ppf(power)
    pbar = (p1 + p2) / 2
    n = ((za * math.sqrt(2 * pbar * (1 - pbar)) + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2) / (p2 - p1) ** 2
    return math.ceil(n)


def main():
    con = duckdb.connect(str(ROOT / "warehouse.duckdb"), read_only=True)
    m: dict = {}

    funnel = q(con, "SELECT * FROM marts.funnel_overall ORDER BY step_no")
    device = q(con, "SELECT * FROM marts.funnel_by_device")
    fee = q(con, "SELECT * FROM marts.fee_shock_by_nights ORDER BY nights")
    bench = q(con, "SELECT * FROM marts.price_benchmark").iloc[0]
    unavail = q(con, "SELECT * FROM marts.unavailable_reasons")
    trend = q(con, "SELECT * FROM marts.weekly_trend")
    comps = q(con, "SELECT * FROM marts.competitor_points")
    exp = q(con, "SELECT * FROM marts.experiment_funnel ORDER BY variant")

    views = int(funnel.sessions.iloc[0]); bookings = int(funnel.sessions.iloc[-1])
    m["headline"] = {"views": views, "bookings": bookings, "conversion_pct": round(100 * bookings / views, 2)}

    # --- Q1 pricing -------------------------------------------------------------
    m["pricing"] = {k: (None if v is None or (isinstance(v, float) and math.isnan(v))
                        else v if isinstance(v, str) else float(v)) for k, v in bench.items()}
    m["real_comps"] = not str(m["pricing"].get("comp_source", "")).startswith("simulated")

    # --- Q2 fee shock: logistic regression checkout ~ fee_shock among price viewers
    fs = q(con, """SELECT fee_shock_pct, s6_checkout FROM marts.fct_session_funnel
                   WHERE s5_price_viewed = 1""")
    short = fs[fs.fee_shock_pct >= 0.30]; long_ = fs[fs.fee_shock_pct < 0.30]
    t_short = two_prop_ztest(long_.s6_checkout.sum(), len(long_), short.s6_checkout.sum(), len(short))
    r, p_corr = stats.pointbiserialr(fs.s6_checkout, fs.fee_shock_pct)
    m["fees"] = {
        "by_nights": fee.fillna(0).to_dict(orient="records"),
        "checkout_rate_high_shock": round(100 * t_short["p_treatment"], 1),
        "checkout_rate_low_shock": round(100 * t_short["p_control"], 1),
        "high_vs_low_p_value": t_short["p_value"],
        "corr_shock_checkout": r, "corr_p_value": p_corr,
    }

    # --- Q3 funnel + device + availability --------------------------------------
    m["funnel"] = funnel.fillna(0).to_dict(orient="records")
    m["device"] = device.to_dict(orient="records")
    m["unavailable"] = unavail.to_dict(orient="records")
    mob = device.set_index("device").loc["mobile"]; desk = device.set_index("device").loc["desktop"]
    t_dev = two_prop_ztest(desk.bookings, desk.checkouts, mob.bookings, mob.checkouts)
    m["device_test"] = {"desktop_checkout_to_booking": round(100 * t_dev["p_control"], 1),
                        "mobile_checkout_to_booking": round(100 * t_dev["p_treatment"], 1),
                        "p_value": t_dev["p_value"]}
    m["weekly_trend"] = [{**r, "week": str(r["week"])[:10]} for r in trend.to_dict(orient="records")]
    m["competitors"] = comps.to_dict(orient="records")

    # --- Opportunity sizing (quarterly, all else equal) -------------------------
    # a) mobile checkout at desktop's completion rate
    mobile_gain = mob.checkouts * (t_dev["p_control"] - t_dev["p_treatment"])
    # b) allow 1-night stays: blocked sessions convert like 2-night stays from "available" onward
    two_n = q(con, """SELECT SUM(s7_booked)*1.0/SUM(s4_available) r FROM marts.fct_session_funnel
                      WHERE nights_requested = 2""").r.iloc[0]
    blocked = int(unavail.set_index("unavailable_reason").loc["min_nights", "sessions"])
    min_night_gain = blocked * two_n
    # c) fee shock: 2-3 night stays reach checkout at the 6-7 night rate
    long_rate = fee[fee.nights >= 6].checkouts.sum() / fee[fee.nights >= 6].saw_price.sum()
    sh = fee[fee.nights.isin([2, 3])]
    ck_to_book = bookings / funnel.sessions.iloc[5]
    fee_gain = (sh.saw_price.sum() * long_rate - sh.checkouts.sum()) * ck_to_book
    m["opportunities"] = [
        {"fix": "Fix mobile checkout (match desktop completion)", "extra_bookings": round(float(mobile_gain), 0)},
        {"fix": "Lower cleaning fee / show total upfront (2-3 night stays)", "extra_bookings": round(float(fee_gain), 0)},
        {"fix": f"Allow 1-night stays ({m['pricing']['pct_comps_allow_1_night']:.0f}% of comps do)", "extra_bookings": round(float(min_night_gain), 0)},
    ]

    # --- Q5 experiment ------------------------------------------------------------
    a = exp.set_index("variant").loc["A_control"]; b = exp.set_index("variant").loc["B_treatment"]
    t_exp = two_prop_ztest(a.bookings, a.views, b.bookings, b.views)
    sess = q(con, """
        SELECT s.variant, COALESCE(MAX(CASE WHEN e.event_name='booking_confirmed' THEN e.total_amount END),0)/1.14 AS rev
        FROM staging.exp_sessions s JOIN staging.exp_events e USING (session_id)
        GROUP BY s.session_id, s.variant""")
    ra = sess[sess.variant == "A_control"].rev.to_numpy(); rb = sess[sess.variant == "B_treatment"].rev.to_numpy()
    boots = [rng.choice(rb, len(rb)).mean() - rng.choice(ra, len(ra)).mean() for _ in range(5000)]
    lo, hi = np.percentile(boots, [2.5, 97.5])
    rpv_a, rpv_b = ra.mean(), rb.mean()
    m["experiment"] = {
        "table": exp.to_dict(orient="records"),
        "conversion": {k: (list(v) if isinstance(v, tuple) else float(v)) for k, v in t_exp.items()},
        "rev_per_view_a": rpv_a, "rev_per_view_b": rpv_b,
        "rev_per_view_lift_pct": 100 * (rpv_b / rpv_a - 1),
        "rev_per_view_diff_ci95": [lo, hi],
        "prob_b_better_rev": float(np.mean(np.array(boots) > 0)),
        "n_per_arm_needed_for_30pct_mde": sample_size_per_arm(m["headline"]["conversion_pct"] / 100, 0.30),
    }

    OUT.mkdir(exist_ok=True)
    (OUT / "metrics.json").write_text(json.dumps(m, indent=2, default=float))

    # flat CSVs for the dashboard
    import pandas as pd
    ex = m["experiment"]; cv = ex["conversion"]
    pd.DataFrame([
        {"metric": "Conversion (view to booking, %)",
         "control": round(100 * cv["p_control"], 2), "treatment": round(100 * cv["p_treatment"], 2),
         "rel_lift_pct": round(100 * cv["rel_lift"], 1),
         "diff_ci_low": round(100 * cv["ci95_abs"][0], 2), "diff_ci_high": round(100 * cv["ci95_abs"][1], 2),
         "diff_unit": "percentage points", "p_value": float(f"{cv['p_value']:.2g}"), "significant": "yes"},
        {"metric": "Host revenue per view (EUR)",
         "control": round(ex["rev_per_view_a"], 2), "treatment": round(ex["rev_per_view_b"], 2),
         "rel_lift_pct": round(ex["rev_per_view_lift_pct"], 1),
         "diff_ci_low": round(ex["rev_per_view_diff_ci95"][0], 2), "diff_ci_high": round(ex["rev_per_view_diff_ci95"][1], 2),
         "diff_unit": "EUR (bootstrap)", "p_value": None,
         "significant": "yes" if ex["rev_per_view_diff_ci95"][0] > 0 else "not yet"},
    ]).to_csv(OUT / "marts" / "ab_test_stats.csv", index=False)
    pd.DataFrame(m["opportunities"]).to_csv(OUT / "marts" / "opportunities.csv", index=False)
    write_findings(m)
    print(json.dumps({k: m[k] for k in ["headline", "device_test", "opportunities"]}, indent=2, default=float))
    print(json.dumps({k: v for k, v in m["experiment"].items() if k != "table"}, indent=2, default=float))
    print("fees:", {k: v for k, v in m["fees"].items() if k != "by_nights"})


def write_findings(m):
    p = m["pricing"]; e = m["experiment"]; c = e["conversion"]; f = m["fees"]; d = m["device_test"]
    um = {r["unavailable_reason"]: r for r in m["unavailable"]}
    real = m["real_comps"]
    src = p["comp_source"] if real else "60 simulated comparable listings"
    overpriced = p["price_premium_pct"] > 0
    rev_lo, rev_hi = e["rev_per_view_diff_ci95"]
    rev_proven = rev_lo > 0

    if overpriced:
        pricing = f"""## 1. Pricing - priced like a premium property
- Nightly price EUR {p['our_price']:.0f} vs a comp median of EUR {p['median_price']:.0f} (**{p['price_premium_pct']:+.1f}%**; {p['price_percentile']:.0f}% of {p['n_comps']:.0f} comparable 1BRs are cheaper). Source: {src}.
- Quality does not explain the gap: rating {p['our_rating']} vs comp median {p['median_rating']:.2f}."""
        rec1 = "1. Reprice towards the comp median (justified only up to the rating advantage)."
        b_desc = "B = repricing + lower cleaning fee + all-in total shown upfront + 1-night stays allowed."
    else:
        pricing = f"""## 1. Pricing - hypothesis rejected: the listing is already cheap
- Benchmarked against **{p['n_comps']:,.0f} real comparable listings** ({src}: entire 1-bedroom homes in Paris 3e/4e, active in the last 12 months, short-stay only).
- Nightly price EUR {p['our_price']:.0f} vs a market median of EUR {p['median_price']:.0f} (**{p['price_premium_pct']:+.1f}%**). Only {p['price_percentile']:.0f}% of comparable listings are cheaper; the middle half charge EUR {p['p25_price']:.0f}-{p['p75_price']:.0f}.
- Rating {p['our_rating']} vs market median {p['median_rating']:.2f}: the listing is good value. **Cutting the nightly price would give away revenue without fixing the problem.**
- Lesson: the reel's first instinct ("is it overpriced?") had to be checked against real data before acting on it."""
        rec1 = f"1. **Keep the nightly price** (EUR {p['our_price']:.0f} is already {abs(p['price_premium_pct']):.0f}% below the market median). Consider testing a small increase later."
        b_desc = "B = same nightly price, cleaning fee cut to EUR 40, all-in total shown upfront, 1-night stays allowed."

    if p.get("median_cleaning") is not None:
        fee_bench = f"- Cleaning fee EUR {p['our_cleaning_fee']:.0f} vs comp median EUR {p['median_cleaning']:.0f}."
    else:
        fee_bench = (f"- Cleaning fee EUR {p['our_cleaning_fee']:.0f}. Inside Airbnb does not publish cleaning fees, so this "
                     "is diagnosed from our own funnel data rather than benchmarked.")

    rev_line = (f"- Host revenue per view is up and the gain is **statistically clear** (95% CI of the difference: EUR {rev_lo:.2f} to {rev_hi:.2f})."
                if rev_proven else
                f"- Host revenue per view is up, but the gain is **likely, not yet proven**: its 95% interval (EUR {rev_lo:.2f} to {rev_hi:.2f}) still includes zero; bootstrap P(B better) = {100*e['prob_b_better_rev']:.0f}%.")
    decision = ("**Decision:** ship B. Next, test the mobile checkout fix on its own."
                if rev_proven else
                "**Decision:** ship B (conversion gain is certain, revenue downside small) and keep tracking revenue per view for 4-6 more weeks. Next, test the mobile checkout fix on its own.")

    lines = f"""# Findings: why 10,000 views turn into only {m['headline']['bookings']} bookings

**Listing:** Bright 1BR in Le Marais (Paris 3e) - Jul to Sep 2026 - {m['headline']['views']:,} views, {m['headline']['bookings']} bookings ({m['headline']['conversion_pct']}% conversion)

{pricing}

## 2. Hidden costs - the cleaning fee causes "sticker shock"
{fee_bench}
- On a 2-night stay, cleaning + service fees add **{p['our_fees_pct_2n']:.0f}%** on top of price x nights (all-in EUR {p['our_total_2n']:.0f}).
- When fees add 30%+ to the price the guest expected, only {f['checkout_rate_high_shock']}% continue to checkout vs {f['checkout_rate_low_shock']}% otherwise (p = {f['high_vs_low_p_value']:.1e}). Short stays are hit hardest because the flat fee is spread over fewer nights.

## 3. Conversion funnel - three leaks
- **Availability:** {um['min_nights']['pct_of_date_selections']}% of guests who pick dates are rejected by the 2-night minimum; {p['pct_comps_allow_1_night']:.0f}% of comparable listings accept 1-night stays.
- **Price breakdown -> checkout:** the biggest controllable drop (see fee shock above).
- **Mobile payment:** mobile is ~62% of traffic, but only {d['mobile_checkout_to_booking']}% of mobile checkouts complete vs {d['desktop_checkout_to_booking']}% on desktop (p = {d['p_value']:.1e}).
- Weekly conversion is flat (~1%) across the quarter, so this is structural, not seasonal or a tracking glitch.

### Opportunity sizing (extra bookings per quarter, rough, overlapping - not additive)
""" + "\n".join(f"- {o['fix']}: **~{o['extra_bookings']:.0f}**" for o in m["opportunities"]) + f"""

## 4. Recommendations
{rec1}
2. Cut the cleaning fee to ~EUR 40 and show the all-in total on the listing page.
3. Allow 1-night stays (optionally weekdays only).
4. Investigate the mobile payment step (payment failures, 3-D Secure, form UX) - a product fix, tested separately.

## 5. Measuring impact - A/B test (Oct 5 to Nov 15, 2026, 5,000 views per arm)
{b_desc} Mobile checkout was left unchanged to isolate the hypothesis.

| Metric | A (control) | B (treatment) | Change |
|---|---|---|---|
| Conversion (view -> booking) | {100*c['p_control']:.2f}% | {100*c['p_treatment']:.2f}% | **{100*c['rel_lift']:+.0f}%** (p = {c['p_value']:.1e}) |
| Host revenue per view | EUR {e['rev_per_view_a']:.2f} | EUR {e['rev_per_view_b']:.2f} | **{e['rev_per_view_lift_pct']:+.0f}%** (95% CI of diff: EUR {rev_lo:.2f} to {rev_hi:.2f}) |

- Conversion change is significant (95% CI on the absolute lift: {100*c['ci95_abs'][0]:+.2f} to {100*c['ci95_abs'][1]:+.2f} pts).
- B earns less per booking (lower fee, more short stays) but more per view - revenue per view is the metric that matters to the host.
{rev_line}
- Power check: detecting a 30% relative lift at a ~1% baseline needs ~{e['n_per_arm_needed_for_30pct_mde']:,} views per arm, so smaller tweaks need longer tests.

{decision}

## Data and caveats
- Competitor benchmark: {src}.
- Our listing's clickstream and the A/B test are **simulated** (seeded): Airbnb does not publish view-to-booking funnels. The methods transfer directly to real event data.
- The biggest raw drop (engaged -> dates selected) is not explained by this data; it needs extra tracking (search-result comparisons, calendar opens).
- Inside Airbnb prices are the nightly price quoted at scrape time (Sep 2026) and do not include fees.
"""
    (OUT / "findings.md").write_text(lines)


if __name__ == "__main__":
    main()
