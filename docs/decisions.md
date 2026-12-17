# Decisions log

One entry per design choice: date, decision, why, alternatives considered. This file becomes
the Methodology chapter of the thesis.

| Date | Decision | Why | Alternatives |
|---|---|---|---|
| 2026-11-11 | An observation point is one (collector, peer) session | Matches how spread is measured in the proposal | Count peer ASNs only |
| 2026-11-11 | Event join window 900 s (to be tuned on real data) | Keeps one incident in one event without merging separate ones | 300 s, 3600 s |
| 2026-11-11 | Europe = AS registered in a listed European country | Simple, reproducible, public data | PeeringDB presence; RIPE region |
| 2026-11-12 | Cut-off = 2-component Gaussian mixture on log10(duration); Otsu as cross-check; bootstrap 95% CI | Derived from data, as the proposal requires; two methods expose a weak split | Fixed threshold (e.g. 5 min), percentile |
| 2026-11-12 | Components mapped to 0..1 by fixed transforms | Scores comparable across datasets and weeks | Percentile rank within dataset |
| 2026-11-12 | Severity = 100 x weighted geometric mean of spread, duration, dependency (1/3 each) | High only if all three are high | Weighted sum (one large component dominates) |
| 2026-11-12 | Dependency D_r = 1 - prod(1 - H_r(origin)) over affected origins | Bounded 0..1; one central origin is enough | Sum (unbounded), max (ignores many medium origins) |
| 2026-11-12 | Score CI: binomial resample of spread + resample of point spans for duration | Avoids the downward bias of resampling unique points | Point resample for both |
| 2026-11-12 | ASPA at collectors: downstream if relationship unknown, store both | Never manufactures an Invalid from a guess | Upstream (stricter) |
