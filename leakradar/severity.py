"""Objective 4: one severity score per event and per region, with a confidence interval.

Three components, each mapped to 0..1 by a fixed, published transform (not by ranking
within the dataset), so scores from different weeks can be compared:

- spread    s = observation points that saw the event / all observation points
- duration  u = log10(duration / cutoff) / log10(max_duration / cutoff), clipped to 0..1;
                events shorter than the cut-off get u = 0 and are flagged "brief"
- dependency D_r from hegemony.py (per region r)

Score (0..100) = 100 * weighted geometric mean of (s, u, D_r). A geometric mean is low
whenever any one component is low: a long leak nobody depended on, or a widely seen
two-second blip, does not score high. Weights default to 1/3 each and are reported.

Confidence interval (bootstrap, 200 replicates by default): each replicate draws a
spread from a binomial with the observed share, and a duration by resampling the
event's observation-point spans with replacement. The 2.5th and 97.5th percentiles of
the replicate scores form the 95% interval. Dependency is treated as fixed.
"""
import math

import numpy as np

from .hegemony import region_dependency

DEFAULT_WEIGHTS = dict(spread=1 / 3, duration=1 / 3, dependency=1 / 3)


def duration_component(dur, cutoff, max_duration=24 * 3600):
    if dur is None or cutoff is None or dur <= cutoff:
        return 0.0
    return min(1.0, math.log10(dur / cutoff) / math.log10(max_duration / cutoff))


def geo_mean(values, weights):
    if any(v <= 0 for v in values):
        return 0.0
    tw = sum(weights)
    return math.exp(sum(w * math.log(v) for v, w in zip(values, weights)) / tw)


def _span_duration(spans, now):
    starts = [s for s, e in spans]
    ends = [e if e is not None else now for s, e in spans]
    return max(ends) - min(starts) if spans else None


def score_event(ev, total_points, hege_table, cutoff, now=None, weights=None,
                max_duration=24 * 3600, n_boot=200, seed=0, regions=None):
    """ev: an event dict from events.to_dict(). Returns a dict of results per region."""
    w = weights or DEFAULT_WEIGHTS
    wv = [w["spread"], w["duration"], w["dependency"]]
    spans = [(s, e) for _, s, e in ev.get("point_spans", [])]
    now = now if now is not None else ev.get("end") or max((e or s) for s, e in spans)
    dur = ev.get("duration_s")
    if dur is None:
        dur = _span_duration(spans, now)
    s = ev["n_points"] / total_points if total_points else 0.0
    u = duration_component(dur, cutoff, max_duration)
    brief = u == 0.0
    rng = np.random.default_rng(seed + int(ev.get("id", 0)))
    out = {}
    for region, table in hege_table.items():
        if regions and region not in regions:
            continue
        d = region_dependency(ev.get("origins", []), table)
        score = 100 * geo_mean([s, u, d], wv)
        boots = []
        if spans and n_boot:
            for _ in range(n_boot):
                idx = rng.integers(0, len(spans), len(spans))
                sample = [spans[i] for i in idx]
                sb = rng.binomial(total_points, s) / total_points   # spread: binomial resample
                ub = duration_component(_span_duration(sample, now), cutoff, max_duration)
                boots.append(100 * geo_mean([sb, ub, d], wv))
        ci = [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))] if boots else None
        out[region] = dict(score=round(score, 2), ci95=[round(c, 2) for c in ci] if ci else None,
                           spread=round(s, 4), duration_component=round(u, 4),
                           dependency=round(d, 4), brief=brief)
    return dict(id=ev.get("id"), leaker=ev.get("leaker"), duration_s=dur,
                n_points=ev.get("n_points"), brief=brief, regions=out)


def ablation(scored, weights=None):
    """For the 'what each component contributes' analysis: rank correlation between the
    full score and the score with one component removed, per region."""
    from scipy.stats import spearmanr  # optional dependency for analysis only
    w = weights or DEFAULT_WEIGHTS
    res = {}
    regions = sorted({r for e in scored for r in e["regions"]})
    for r in regions:
        rows = [e["regions"][r] for e in scored if r in e["regions"]]
        full = [x["score"] for x in rows]
        comps = {"spread": "spread", "duration": "duration_component", "dependency": "dependency"}
        res[r] = {}
        for drop, key in comps.items():
            keep = [(k, comps[k]) for k in comps if k != drop]
            alt = [100 * geo_mean([x[c] for _, c in keep], [w[k] for k, _ in keep]) for x in rows]
            rho = spearmanr(full, alt).statistic if len(rows) > 2 else None
            res[r][f"without_{drop}"] = None if rho is None or rho != rho else round(float(rho), 3)
    return res
