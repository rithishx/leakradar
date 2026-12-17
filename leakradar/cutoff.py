"""Objective 3: separate brief side effects of normal routing from sustained leaks,
using a cut-off derived from the measured durations, not chosen by hand.

Durations of leak events span seconds to hours, so we work on log10(duration).
Two independent methods are run; if they disagree a lot, the data is not clearly bimodal
and that is itself a finding to report.

1. Two-component Gaussian mixture on log10(duration), fitted by EM. The cut-off is the
   duration where an event is equally likely to belong to the "brief" and the
   "sustained" component.
2. Otsu's threshold: the split of the log-duration histogram that maximises the
   between-group variance (classic image-thresholding method, parameter-free).

A bootstrap (resampling events with replacement) gives a 95% confidence interval.
"""
import math

import numpy as np


def _clean(durations, floor=1.0):
    d = np.asarray([x for x in durations if x is not None], dtype=float)
    return np.log10(np.maximum(d, floor))       # sub-second durations count as 1 s


def gmm_cutoff(log_d, iters=300, tol=1e-8):
    """Return (cutoff_seconds, params) for a 2-component 1-D Gaussian mixture."""
    x = np.asarray(log_d, dtype=float)
    if len(x) < 4 or np.ptp(x) == 0:
        return None, None
    mu = np.percentile(x, [20, 80]).astype(float)
    sd = np.array([x.std() / 2 + 1e-3] * 2)
    w = np.array([0.5, 0.5])
    prev = -np.inf
    for _ in range(iters):
        pdf = np.stack([w[k] / (sd[k] * math.sqrt(2 * math.pi)) *
                        np.exp(-0.5 * ((x - mu[k]) / sd[k]) ** 2) for k in range(2)])
        tot = pdf.sum(axis=0) + 1e-300
        ll = np.log(tot).sum()
        r = pdf / tot
        nk = r.sum(axis=1) + 1e-12
        w = nk / len(x)
        mu = (r * x).sum(axis=1) / nk
        sd = np.sqrt((r * (x - mu[:, None]) ** 2).sum(axis=1) / nk) + 1e-3
        if abs(ll - prev) < tol:
            break
        prev = ll
    lo, hi = np.argsort(mu)
    # find where posterior of the "brief" component crosses 0.5, between the two means
    grid = np.linspace(mu[lo], mu[hi], 2000)
    pb = w[lo] / sd[lo] * np.exp(-0.5 * ((grid - mu[lo]) / sd[lo]) ** 2)
    ps = w[hi] / sd[hi] * np.exp(-0.5 * ((grid - mu[hi]) / sd[hi]) ** 2)
    idx = np.where(np.diff(np.sign(pb - ps)) != 0)[0]
    cut_log = grid[idx[0]] if len(idx) else (mu[lo] + mu[hi]) / 2
    params = dict(brief_mean_s=10 ** mu[lo], sustained_mean_s=10 ** mu[hi],
                  brief_weight=float(w[lo]), separation=float((mu[hi] - mu[lo]) / (sd[lo] + sd[hi])))
    return float(10 ** cut_log), params


def otsu_cutoff(log_d, bins=64):
    x = np.asarray(log_d, dtype=float)
    if len(x) < 4 or np.ptp(x) == 0:
        return None
    hist, edges = np.histogram(x, bins=bins)
    centers = (edges[:-1] + edges[1:]) / 2
    p = hist / hist.sum()
    omega = np.cumsum(p)
    mu = np.cumsum(p * centers)
    mu_t = mu[-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (mu_t * omega - mu) ** 2 / (omega * (1 - omega))
    between[~np.isfinite(between)] = 0
    k = int(np.argmax(between))
    return float(10 ** edges[k + 1])


def derive_cutoff(durations, n_boot=500, seed=0):
    """Return a dict with both cut-offs (seconds) and bootstrap 95% intervals."""
    x = _clean(durations)
    rng = np.random.default_rng(seed)
    g, params = gmm_cutoff(x)
    o = otsu_cutoff(x)
    gb, ob = [], []
    for _ in range(n_boot if len(x) >= 10 else 0):
        s = rng.choice(x, size=len(x), replace=True)
        c, _ = gmm_cutoff(s)
        if c:
            gb.append(c)
        c2 = otsu_cutoff(s)
        if c2:
            ob.append(c2)
    ci = lambda v: [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))] if v else None
    return dict(n_events=int(len(x)), gmm_cutoff_s=g, gmm_ci_s=ci(gb), gmm_params=params,
                otsu_cutoff_s=o, otsu_ci_s=ci(ob),
                cutoff_s=g if g else o,          # the value the score uses (GMM by default)
                method="gmm" if g else "otsu")
