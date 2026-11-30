# Findings: why 10,000 views turn into only 96 bookings

**Listing:** Bright 1BR in Le Marais (Paris 3e) - Jul to Sep 2026 - 10,000 views, 96 bookings (0.96% conversion)

## 1. Pricing - hypothesis rejected: the listing is already cheap
- Benchmarked against **1,305 real comparable listings** (Inside Airbnb Paris 2026-09-16: entire 1-bedroom homes in Paris 3e/4e, active in the last 12 months, short-stay only).
- Nightly price EUR 189 vs a market median of EUR 274 (**-30.9%**). Only 16% of comparable listings are cheaper; the middle half charge EUR 213-350.
- Rating 4.84 vs market median 4.83: the listing is good value. **Cutting the nightly price would give away revenue without fixing the problem.**
- Lesson: the reel's first instinct ("is it overpriced?") had to be checked against real data before acting on it.

## 2. Hidden costs - the cleaning fee causes "sticker shock"
- Cleaning fee EUR 85. Inside Airbnb does not publish cleaning fees, so this is diagnosed from our own funnel data rather than benchmarked.
- On a 2-night stay, cleaning + service fees add **40%** on top of price x nights (all-in EUR 528).
- When fees add 30%+ to the price the guest expected, only 29.7% continue to checkout vs 51.5% otherwise (p = 1.7e-10). Short stays are hit hardest because the flat fee is spread over fewer nights.

## 3. Conversion funnel - three leaks
- **Availability:** 17.6% of guests who pick dates are rejected by the 2-night minimum; 43% of comparable listings accept 1-night stays.
- **Price breakdown -> checkout:** the biggest controllable drop (see fee shock above).
- **Mobile payment:** mobile is ~62% of traffic, but only 19.4% of mobile checkouts complete vs 44.2% on desktop (p = 3.1e-06).
- Weekly conversion is flat (~1%) across the quarter, so this is structural, not seasonal or a tracking glitch.

### Opportunity sizing (extra bookings per quarter, rough, overlapping - not additive)
- Fix mobile checkout (match desktop completion): **~49**
- Lower cleaning fee / show total upfront (2-3 night stays): **~40**
- Allow 1-night stays (43% of comps do): **~18**

## 4. Recommendations
1. **Keep the nightly price** (EUR 189 is already 31% below the market median). Consider testing a small increase later.
2. Cut the cleaning fee to ~EUR 40 and show the all-in total on the listing page.
3. Allow 1-night stays (optionally weekdays only).
4. Investigate the mobile payment step (payment failures, 3-D Secure, form UX) - a product fix, tested separately.

## 5. Measuring impact - A/B test (Oct 5 to Nov 15, 2026, 5,000 views per arm)
B = same nightly price, cleaning fee cut to EUR 40, all-in total shown upfront, 1-night stays allowed. Mobile checkout was left unchanged to isolate the hypothesis.

| Metric | A (control) | B (treatment) | Change |
|---|---|---|---|
| Conversion (view -> booking) | 1.08% | 2.12% | **+96%** (p = 3.4e-05) |
| Host revenue per view | EUR 9.42 | EUR 13.13 | **+39%** (95% CI of diff: EUR -0.28 to 7.53) |

- Conversion change is significant (95% CI on the absolute lift: +0.55 to +1.53 pts).
- B earns less per booking (lower fee, more short stays) but more per view - revenue per view is the metric that matters to the host.
- Host revenue per view is up, but the gain is **likely, not yet proven**: its 95% interval (EUR -0.28 to 7.53) still includes zero; bootstrap P(B better) = 97%.
- Power check: detecting a 30% relative lift at a ~1% baseline needs ~20,663 views per arm, so smaller tweaks need longer tests.

**Decision:** ship B (conversion gain is certain, revenue downside small) and keep tracking revenue per view for 4-6 more weeks. Next, test the mobile checkout fix on its own.

## Data and caveats
- Competitor benchmark: Inside Airbnb Paris 2026-09-16.
- Our listing's clickstream and the A/B test are **simulated** (seeded): Airbnb does not publish view-to-booking funnels. The methods transfer directly to real event data.
- The biggest raw drop (engaged -> dates selected) is not explained by this data; it needs extra tracking (search-result comparisons, calendar opens).
- Inside Airbnb prices are the nightly price quoted at scrape time (Sep 2026) and do not include fees.
