"""
DK-RMM: critical slowing down, critical transition and Dragon King on the three
dimensions of the ecosystem.

The three dimensions together cover the whole ecosystem:

- **S, service**: the work inside the facility (parcels received and not yet
  dispatched, `snapshot.backlog`);
- **C, productive capacity**: the fleet's energy deficit (one minus its mean
  charge) plus the robots out of work while work waits (blocked 20 ticks or
  more, or idle beside ready tasks), as a share of the fleet;
- **I, infrastructure**: the load on the shared means, in class-equivalents:
  dock fill, shelf fill, charge points occupied, routes with no van at the bay,
  stages of the line stopped (share of four), bus messages lost (share).

The chain, per dimension d, after the warm-up (burn-in) of every run:

**CSD. The early warning is the monitor's evidence
state UNSTABLE (`monitor.classify`: confirmed evidence in two layers, or one
kind active for three readings running), on every dimension, read during the
warm-up too. Dragon-King theory counts the maturation towards an instability
as a precursor of a critical transition, not only critical slowing down
(Sornette 2009; Sornette & Ouillon 2012, section 5); reading it as UNSTABLE is
this model's own adaptation. The Kendall-tau trend of variance and lag-1
autocorrelation (`csd_statistics`, Scheffer et al. 2009; Dakos et al. 2012) is
kept in this module for the calibration tools and tests, but no longer decides
CSD.

**RCT**, a persistent departure from the healthy regime. The level of d (mean
of its last L_d readings, L_d its decorrelation time) stays above the bound
U_d for P_d readings; the departure starts at the first reading of the level
above U_d. (U_d, P_d) are chosen together: the shortest persistence, not
below one decorrelation time, at which healthy operation shows at most
RCT_FALSE_ALARM departures per RATE_TICKS ticks, with the lowest bound among
those. Its warning is *warned* (a CSD, i.e. UNSTABLE, in the WARNING_LOOKBACK
readings before the start) or *unwarned* (none). That a departure is a regime shift (an
alternative state) is tested by experiment (`regime_shift_test`), never
claimed at runtime.

**DK** (Sornette 2009; Sornette & Ouillon 2012; Pisarenko & Sornette 2012).
An event of d is a cluster of readings of the signal above u_d (a healthy
quantile chosen by tail stability; declustered with run length g_d, Ferro &
Segers 2003), sized by its peak excess, which persistence alone does not
grow. The ordinary events are the healthy clusters; their peak excesses
follow a generalised Pareto law GPD(xi, sigma) (nesting the exponential,
xi = 0, and the Pareto, xi > 0). Under it z = log(1 + xi y / sigma) / xi is a
standard exponential, so the DK-test of Pisarenko & Sornette (2012, eqs.
5-8) applies: on the DK_TAIL largest z of the ordinary events plus the open
one, T = w_1 / mean(w_2..w_n), p = P(F(2, 2(n-1)) >= T). The event is a
Dragon King on d when p < DK_ALPHA under every tail of the set {xi_lo,
xi_hat, xi_hi}: the tail fitted to the ordinary events and the ends of xi's
(1 - DK_BETA) interval, as the original test compares an event with the
fitted tail of the rest. The level of the whole test is at most DK_ALPHA +
DK_BETA = 0.01 (Berger & Boos 1994). (Until 2026-12-17 the exponential was
always added to the set; the 99.5% interval of xi lies below 0 on all three
dimensions, so the data reject it, and with it in the set the dock's cap kept
the service DK out of reach.) Ordinary events still open at the end of a
healthy run enter at their expected size under each tail, E[Y | Y > c].
The ecosystem's Dragon King: Dragon Kings on at least COLLECTIVE dimensions
at once, one of them in an RCT (the collective rule is this model's own).

Everything reads the snapshot and the indicator values the monitor already
has; nothing writes to the facility. Every calibrated value is in
`criticality_reference.json`, written by `tools/calibrate_criticality.py`;
the rule and justification of each is in `docs/dkrmm-criticality.md`.
"""

from __future__ import annotations

import json
import math
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Mapping, Optional, Sequence, Tuple

DIMENSIONS: Tuple[str, ...] = ("S", "C", "I")
NAMES: Dict[str, str] = {"S": "service", "C": "productive capacity", "I": "infrastructure"}

# ------------------------------------------------ design constants (doc §7)
#: Ticks per reading (the monitor's EVERY).
EVERY = 20
#: Stages of the parcel line (intake, sorting, floor, dispatch).
STAGES = 4
#: CSD defaults; each dimension's buffer B_d and bandwidth h_d are chosen in
#: calibration (by power on synthetic approaches with its own memory) and
#: stored in the reference. A CSD is computed on a full buffer only.
BUFFER = 80
BANDWIDTH = 10
BUFFERS = (60, 80, 120)
BANDWIDTHS = (5, 10, 20)
LOOKBACK = BUFFER // 2
#: Look-back of an RCT's warning label, in readings (2026-12-17): 60 readings,
#: 1,200 ticks. It is the look-back used until CSD became UNSTABLE (half the
#: 120-reading trend buffer), kept so that results stay comparable; it spans
#: over four decorrelation times of the slowest signal (S: 13.5 readings), so
#: an UNSTABLE older than that no longer bears on the state at the start.
WARNING_LOOKBACK = 60
#: CSD: highest probability that a healthy lookback window holds an alarm on
#: any dimension; each dimension gets a third of it (Bonferroni).
CSD_FALSE_ALARM = 0.05
#: RCT: highest number of healthy departures per dimension per RATE_TICKS
#: assessed ticks (about one experiment run after its warm-up).
RCT_FALSE_ALARM = 0.01
RATE_TICKS = 10_000
#: Healthy calibration runs' length.
RUN_TICKS = 12_000
#: DK: level of the DK-test, and 1 - DK_BETA the coverage of the xi interval
#: over which it must hold; the whole test's level is at most their sum
#: (Berger & Boos 1994), 0.01, the level Pisarenko & Sornette use.
DK_ALPHA = 0.005
DK_BETA = 0.005
#: DK: the largest events the DK-test reads (Pisarenko & Sornette 2012 advise
#: n of about 20-30) and the dimensions that must be Dragon Kings at once.
DK_TAIL = 30
COLLECTIVE = 2
#: Calibration: candidate event thresholds are the healthy quantiles from
#: U_START in steps of U_STEP while at least MIN_CLUSTERS complete events
#: remain (Pisarenko & Sornette's tests need "a few tens of observations").
U_START = 0.90
U_STEP = 0.005
MIN_CLUSTERS = 20
MSER_BATCH = 5

REFERENCE_PATH = Path(__file__).with_name("criticality_reference.json")


# ---------------------------------------------------------------- signals
def _get(d: Mapping[str, Any], *keys: str) -> Optional[float]:
    cur: Any = d
    for k in keys:
        if not isinstance(cur, Mapping) or k not in cur:
            return None
        cur = cur[k]
    try:
        return None if cur is None else float(cur)
    except (TypeError, ValueError):
        return None


def signals(snapshot: Mapping[str, Any], values: Mapping[str, Any]) -> Dict[str, Optional[float]]:
    """The three dimension signals at one reading (None where not readable)."""
    s = _get(snapshot, "backlog")
    fleet = _get(snapshot, "battery", "fleet") or _get(snapshot, "resources", "robots", "roster")
    charge = _get(snapshot, "energy", "fleet_mean")
    c = None
    if fleet and charge is not None:
        out_of_work = float(values.get("robots_blocked_long") or 0.0) + \
            float(values.get("idle_robots_with_work") or 0.0)
        c = (1.0 - min(100.0, charge) / 100.0) + out_of_work / fleet
    parts = [_get(snapshot, "resources", "dock", "value"),
             _get(snapshot, "resources", "storage", "value"),
             _get(snapshot, "resources", "charge_points", "value"),
             _get(snapshot, "resources", "routes", "value")]
    stopped = values.get("stopped_stages")
    parts.append(None if stopped is None else min(1.0, float(stopped) / STAGES))
    lost = values.get("message_failure_share")
    parts.append(None if lost is None else min(1.0, float(lost)))
    known = [p for p in parts if p is not None]
    i = sum(known) if known else None
    return {"S": s, "C": c, "I": i}


# ------------------------------------------------------------- statistics
def _mean(y: Sequence[float]) -> float:
    return sum(y) / len(y) if y else 0.0


def variance(y: Sequence[float]) -> float:
    if len(y) < 2:
        return 0.0
    m = _mean(y)
    return sum((v - m) ** 2 for v in y) / len(y)


def autocorrelation(y: Sequence[float]) -> float:
    """Lag-1 autocorrelation; 0 for a flat or too short series."""
    if len(y) < 3:
        return 0.0
    m = _mean(y)
    den = sum((v - m) ** 2 for v in y)
    if den <= 1e-12:
        return 0.0
    return sum((y[j] - m) * (y[j + 1] - m) for j in range(len(y) - 1)) / den


_KERNELS: Dict[Tuple[int, float], List[List[float]]] = {}


def _kernel(n: int, bandwidth: float) -> List[List[float]]:
    key = (n, float(bandwidth))
    if key not in _KERNELS:
        rows = []
        for i in range(n):
            w = [math.exp(-0.5 * ((i - j) / bandwidth) ** 2) for j in range(n)]
            total = sum(w)
            rows.append([v / total for v in w])
        _KERNELS[key] = rows
    return _KERNELS[key]


def detrend(y: Sequence[float], bandwidth: float = BANDWIDTH) -> List[float]:
    """Residuals after a Gaussian-kernel smoother over the series (Dakos et al. 2012)."""
    k = _kernel(len(y), bandwidth)
    return [y[i] - sum(w * v for w, v in zip(k[i], y)) for i in range(len(y))]


def kendall_tau(y: Sequence[float]) -> float:
    """Kendall's tau-b of a series against time (0 when the series is flat)."""
    n = len(y)
    if n < 3:
        return 0.0
    conc = disc = ties = 0
    for i in range(n - 1):
        for j in range(i + 1, n):
            d = y[j] - y[i]
            if abs(d) <= 1e-12:
                ties += 1
            elif d > 0:
                conc += 1
            else:
                disc += 1
    n0 = n * (n - 1) / 2
    den = math.sqrt(n0 * (n0 - ties))
    return (conc - disc) / den if den > 0 else 0.0


def csd_statistics(series: Sequence[float], buffer: int = BUFFER,
                   bandwidth: float = BANDWIDTH) -> Dict[str, Any]:
    """Kendall's tau of rolling variance and lag-1 AC of the detrended last `buffer` readings."""
    n = len(series)
    if n < buffer:
        return {"enough": False, "points": n, "tau_var": 0.0, "tau_ac": 0.0}
    resid = detrend(list(series)[-buffer:], bandwidth)
    w = buffer // 2
    var = [variance(resid[i:i + w]) for i in range(buffer - w + 1)]
    ac = [autocorrelation(resid[i:i + w]) for i in range(buffer - w + 1)]
    return {"enough": True, "points": buffer, "window": w,
            "tau_var": round(kendall_tau(var), 4), "tau_ac": round(kendall_tau(ac), 4),
            "variance": round(var[-1], 6), "autocorrelation": round(ac[-1], 4)}


def levels(series: Sequence[Optional[float]], window: int) -> List[float]:
    """Levels (means of the last `window` readings), missing readings skipped, from the first full window."""
    x = [v for v in series if v is not None]
    return [sum(x[k - window + 1:k + 1]) / window for k in range(window - 1, len(x))]


def clusters(lev: Sequence[float], u: float, gap: int) -> List[Dict[str, Any]]:
    """
    Clusters of values (the signal, missing readings dropped) above `u`: a reading above u opens a cluster, which
    closes once gap - 1 readings in a row are not above u (the next
    exceedance would come gap or more readings after the last one, Ferro &
    Segers 2003 runs declustering with run length gap). A cluster still open at
    the end of the series is right-censored and flagged. Size = peak excess.
    """
    out: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    below = 0
    for k, x in enumerate(lev):
        if x > u:
            if cur is None:
                cur = {"start": k, "end": k, "peak": x}
            cur["peak"] = max(cur["peak"], x)
            cur["end"] = k
            below = 0
        elif cur is not None:
            below += 1
            if below >= gap - 1:
                out.append(dict(cur, size=cur["peak"] - u, censored=False))
                cur, below = None, 0
    if cur is not None:
        out.append(dict(cur, size=cur["peak"] - u, censored=True))
    return out


def episodes(lev: Sequence[float], u: float) -> List[int]:
    """Lengths of the runs of consecutive levels above u (RCT persistence)."""
    out, run = [], 0
    for x in lev:
        if x > u:
            run += 1
        elif run:
            out.append(run)
            run = 0
    if run:
        out.append(run)
    return out


# ------------------------------------------------------------- calibration
def mser_truncation(y: Sequence[float], batch: int = MSER_BATCH) -> int:
    """
    MSER-5 warm-up truncation (White 1997; Hoad, Robinson & Davies 2010): on
    batch means of `batch` readings, the truncation d minimising the marginal
    standard error  sum_{i>d} (b_i - mean_{>d})^2 / (m - d)^2, searched over
    the first half of the series. Returned in readings.
    """
    m = len(y) // batch
    b = [sum(y[i * batch:(i + 1) * batch]) / batch for i in range(m)]
    best, best_d = float("inf"), 0
    for d in range(0, m // 2 + 1):
        rest = b[d:]
        mu = _mean(rest)
        se = sum((v - mu) ** 2 for v in rest) / (len(rest) ** 2)
        if se < best:
            best, best_d = se, d
    return best_d * batch


def decorrelation_time(runs: Sequence[Sequence[float]], max_lag: int = 60) -> float:
    """Integrated autocorrelation time 1 + 2 sum rho_l, over lags until rho first drops to 0 (mean ACF of the runs)."""
    acfs = []
    for x in runs:
        if len(x) < max_lag + 10:
            continue
        m = _mean(x)
        den = sum((v - m) ** 2 for v in x)
        if den <= 1e-12:
            continue
        acfs.append([sum((x[j] - m) * (x[j + l] - m) for j in range(len(x) - l)) / den
                     for l in range(1, max_lag + 1)])
    if not acfs:
        return 1.0
    rho = [_mean([a[l] for a in acfs]) for l in range(max_lag)]
    tau = 1.0
    for r in rho:
        if r <= 0:
            break
        tau += 2 * r
    return tau


def extremal_gap(runs: Sequence[Sequence[float]], u: float) -> Dict[str, Any]:
    """
    Run length for declustering by Ferro & Segers (2003): the extremal index
    theta by the intervals estimator on the inter-exceedance times T_i (within
    runs), C = floor(theta N) + 1 clusters, and the run length the C-th largest
    T_i (at least 2: adjacent exceedances are one event).
    """
    t: List[int] = []
    n_exc = 0
    for lev in runs:
        idx = [k for k, x in enumerate(lev) if x > u]
        n_exc += len(idx)
        t.extend(b - a for a, b in zip(idx, idx[1:]))
    if len(t) < 2:
        return {"theta": 1.0, "gap": 2, "exceedances": n_exc}
    s1 = sum(t)
    if max(t) <= 2:
        theta = min(1.0, 2 * s1 ** 2 / ((len(t)) * sum(v * v for v in t)))
    else:
        a = sum(v - 1 for v in t)
        b = sum((v - 1) * (v - 2) for v in t)
        theta = min(1.0, 2 * a ** 2 / (len(t) * b)) if b > 0 else 1.0
    c = int(theta * n_exc) + 1
    # Runs are separate series: each run's first exceedance already opens a
    # cluster, so only c - (runs with an exceedance) clusters are separated
    # by an inter-exceedance time inside a run (the largest ones).
    runs_with = sum(1 for lev in runs if any(x > u for x in lev))
    within = c - runs_with
    srt = sorted(t, reverse=True)
    gap = (max(t) + 1) if within <= 0 else srt[min(len(srt), within) - 1]
    return {"theta": round(theta, 4), "gap": max(2, int(gap)), "exceedances": n_exc,
            "clusters_expected": c, "runs_with_exceedance": runs_with}


def gpd_nll(y: Sequence[float], xi: float, sigma: float, censored: Sequence[float] = ()) -> float:
    """
    Negative log-likelihood of excesses y under GPD(xi, sigma), with
    right-censored excesses `censored` (events still open at the end of a
    run: their peak so far is a lower bound) entering by their survival
    S(c) = (1 + xi c / sigma)^(-1/xi).
    """
    if sigma <= 0:
        return float("inf")
    n = len(y)
    if abs(xi) < 1e-6:
        return n * math.log(sigma) + (sum(y) + sum(censored)) / sigma
    tot = tot_c = 0.0
    for v in y:
        a = 1.0 + xi * v / sigma
        if a <= 0:
            return float("inf")
        tot += math.log(a)
    for v in censored:
        a = 1.0 + xi * v / sigma
        if a <= 0:
            return float("inf")
        tot_c += math.log(a)
    return n * math.log(sigma) + (1.0 + 1.0 / xi) * tot + tot_c / xi


def _sigma_hat(y: Sequence[float], xi: float, censored: Sequence[float] = ()) -> Tuple[float, float]:
    """Profile: sigma minimising the NLL at fixed xi (golden section on log sigma)."""
    ymax = max(list(y) + list(censored))
    lo = math.log(max(1e-9, (-xi * ymax) * 1.000001)) if xi < 0 else math.log(_mean(y) * 1e-3 + 1e-12)
    hi = math.log(_mean(y) * 50 + 1e-9)
    g = (math.sqrt(5) - 1) / 2
    a, b = lo, hi
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = gpd_nll(y, xi, math.exp(c), censored), gpd_nll(y, xi, math.exp(d), censored)
    for _ in range(80):
        if fc < fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = gpd_nll(y, xi, math.exp(c), censored)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = gpd_nll(y, xi, math.exp(d), censored)
    s = math.exp((a + b) / 2)
    return s, gpd_nll(y, xi, s, censored)


#: xi from -0.9 (below -1 the likelihood is unbounded, Smith 1985) to 1.0
#: (beyond, no finite mean), in steps of 0.01, finer than any interval found.
XI_GRID = [round(-0.9 + 0.01 * i, 2) for i in range(191)]
#: Chi-square(1) quantiles for the profile-likelihood intervals.
CHI2_1 = {0.95: 3.841, 0.99: 6.635, 0.995: 7.879}


def gpd_fit(y: Sequence[float], censored: Sequence[float] = (),
            xi_grid: Optional[Sequence[float]] = None, level: float = 0.95) -> Dict[str, Any]:
    """
    Maximum-likelihood GPD fit by the profile likelihood over xi (right-
    censored excesses by their survival), with the `level` profile-likelihood
    interval {xi : 2 (l_max - l_p(xi)) <= chi2_1(level)} (Coles 2001, §4.3).
    The profile is computed on every fifth grid point, then on every grid
    point where it can matter (near the minimum and the interval's ends).
    Below xi = -0.5 the estimator is not regular (Smith 1985): a bounded tail.
    """
    y = [float(v) for v in y if v > 0]
    cz = [float(v) for v in censored if v > 0]
    grid = list(xi_grid) if xi_grid else XI_GRID
    crit = CHI2_1.get(level, 3.841)
    prof: Dict[float, Tuple[float, float]] = {}
    for xi in grid[::5] + [grid[-1]]:
        prof[xi] = _sigma_hat(y, xi, cz)
    best = min(v[1] for v in prof.values())
    coarse = sorted(prof)
    keep = set()
    for a, b in zip(coarse, coarse[1:]):
        if min(prof[a][1], prof[b][1]) - best <= crit / 2 + 2.0:
            keep.update(x for x in grid if a <= x <= b)
    for xi in sorted(keep):
        if xi not in prof:
            prof[xi] = _sigma_hat(y, xi, cz)
    xi_hat = min(prof, key=lambda x: prof[x][1])
    s_hat, nll = prof[xi_hat]
    inside = sorted(x for x in prof if 2 * (prof[x][1] - nll) <= crit)
    lo, hi = inside[0], inside[-1]
    return {"n": len(y), "censored": len(cz), "level": level, "xi": xi_hat, "sigma": round(s_hat, 6),
            "nll": round(nll, 4), "xi_lo": lo, "sigma_lo": round(prof[lo][0], 6),
            "xi_hi": hi, "sigma_hi": round(prof[hi][0], 6),
            "exponential_in_interval": lo <= 0.0 <= hi}


def expected_excess(c: float, xi: float, sigma: float) -> float:
    """E[Y | Y > c] under GPD(xi, sigma), xi < 1: c + (sigma + xi c) / (1 - xi)."""
    return c + (sigma + xi * c) / (1.0 - xi)


def tail_set(gpd: Mapping[str, Any]) -> List[Tuple[str, float, float]]:
    """The tails the DK-test must hold under: xi_lo, xi_hat and xi_hi, the fitted
    tail and the ends of its interval (2026-12-17: no exponential forced in)."""
    return [("lo", gpd["xi_lo"], gpd["sigma_lo"]), ("hat", gpd["xi"], gpd["sigma"]),
            ("hi", gpd["xi_hi"], gpd["sigma_hi"])]


def reference_z(complete: Sequence[float], censored: Sequence[float], xi: float, sigma: float) -> List[float]:
    """The ordinary events on one tail's exponential scale, open ones at their expected size."""
    return [gpd_z(v, xi, sigma) for v in complete] + \
        [gpd_z(expected_excess(c, xi, sigma), xi, sigma) for c in censored]


def dequantize(values: Sequence[float]) -> List[float]:
    """
    Spread tied values evenly over one resolution step centred on the tie
    (the resolution: the smallest positive gap between distinct values), so
    the DK-test's spacings are not zero by rounding (jittering of rounded
    data, deterministic). The result keeps the input's order.
    """
    vals = [float(x) for x in values]
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    distinct = sorted(set(vals))
    gaps = [b - a for a, b in zip(distinct, distinct[1:]) if b - a > 1e-12]
    step = min(gaps) if gaps else 0.0
    out = list(vals)
    i = 0
    while i < len(order):
        j = i
        while j < len(order) and abs(vals[order[j]] - vals[order[i]]) <= 1e-12:
            j += 1
        m = j - i
        if m > 1:
            for k in range(m):
                out[order[i + k]] = vals[order[i]] + step * ((k + 0.5) / m - 0.5)
        i = j
    return [max(1e-12, x) for x in out]


# ---------------------------------------------------------------- DK-test
def gpd_z(y: float, xi: float, sigma: float) -> float:
    """Transform an excess to the standard exponential scale of GPD(xi, sigma)."""
    if y <= 0:
        return 0.0
    if abs(xi) < 1e-6:
        return y / sigma
    a = 1.0 + xi * y / sigma
    if a <= 0:                       # beyond the end point of a bounded tail
        return float("inf")
    return math.log(a) / xi


def _binom(n: int, k: int) -> float:
    return math.comb(n, k) if 0 <= k <= n else 0.0


def f_sf(t: float, r: int, m: int) -> float:
    """P(F_{2r, 2m} >= t) exactly, for integer r, m: 1 - I_x(r, m), x = r t / (r t + m)."""
    if t <= 0:
        return 1.0
    if math.isinf(t):
        return 0.0
    x = r * t / (r * t + m)
    nn = r + m - 1
    # I_x(r, m) = sum_{j=r}^{nn} C(nn, j) x^j (1-x)^(nn-j); its complement:
    return sum(_binom(nn, j) * x ** j * (1 - x) ** (nn - j) for j in range(0, r))


def dk_statistic(z: Sequence[float], r: int = 1, n: int = DK_TAIL) -> Dict[str, Any]:
    """
    Pisarenko & Sornette (2012, eqs. 5-8) on exponential-scale values z: the
    n largest in descending order z_1 >= ... >= z_n, spacings y_k = z_k -
    z_{k+1}, where z_{n+1} is the next value of the sample (0, the threshold,
    when the sample has only n values: P&S's y_n = z_n), rescaled w_k = k y_k,
    i.i.d. exponential under the null (Renyi's representation);
    T = mean(w_1..w_r) / mean(w_{r+1}..w_n) is F(2r, 2(n-r)), p = P(F >= T).
    """
    srt = sorted((float(v) for v in z), reverse=True)
    top = srt[:n]
    origin = srt[n] if len(srt) > n else 0.0
    n = len(top)
    if n < r + 2:
        return {"n": n, "r": r, "T": 0.0, "p": 1.0}
    if math.isinf(top[0]):
        return {"n": n, "r": r, "T": float("inf"), "p": 0.0}
    w = [(k + 1) * (top[k] - (top[k + 1] if k + 1 < n else origin)) for k in range(n)]
    num = sum(w[:r]) / r
    den = sum(w[r:]) / (n - r)
    t = num / den if den > 0 else float("inf")
    return {"n": n, "r": r, "T": round(t, 4), "p": f_sf(t, r, n - r)}


def dk_test(reference_z: Sequence[float], z: float, n: int = DK_TAIL) -> Dict[str, Any]:
    """The open event (z) against the ordinary events: DK-test with r = 1 if it is the largest, else p = 1."""
    if z <= 0 or (reference_z and z < max(reference_z)):
        return {"n": n, "largest": False, "T": 0.0, "p": 1.0}
    out = dk_statistic(list(reference_z) + [z], r=1, n=n)
    out["largest"] = True
    return out


def dk_test_robust(reference: Sequence[float], size: float, gpd: Mapping[str, Any],
                   censored: Sequence[float] = (), n: int = DK_TAIL) -> Dict[str, Any]:
    """The DK-test under each tail of `tail_set`; p = the largest."""
    per = {name: dk_test(reference_z(reference, censored, xi, sg), gpd_z(size, xi, sg), n=n)
           for name, xi, sg in tail_set(gpd)}
    p = max(t["p"] for t in per.values())
    return {"p": p, "largest": per["hat"]["largest"], "T": per["hat"]["T"], "tails": per}


def regime_shift_test(faulted: Sequence[float], control: Sequence[float], bound: float,
                      tau_int: float) -> Dict[str, Any]:
    """
    Offline, in an experiment: is a departure an alternative state (Scheffer
    et al. 2001, 2009) or a slow recovery? Both series are levels after the
    driver is removed: `faulted` continues the faulted run; `control` starts
    from the same post-departure state with healthy parameters. The control
    must return to `bound` or below (its drain time t_c); a regime shift means
    the faulted run stays above `bound` for t_c + 10 tau_int readings, ten
    decorrelation times longer than a recovery takes. The stronger tests (a
    quasi-static sweep of the driver up and down with two branches, or two
    levels across replicates at one parameter) belong to the experiment.
    """
    t_c = next((k for k, x in enumerate(control) if x <= bound), None)
    if t_c is None:
        return {"verdict": "inconclusive", "reason": "the control did not recover"}
    horizon = t_c + int(math.ceil(10 * tau_int))
    if len(faulted) < horizon:
        return {"verdict": "inconclusive", "reason": "faulted series shorter than the horizon",
                "drain_time": t_c, "horizon": horizon}
    stays = all(x > bound for x in faulted[:horizon])
    return {"verdict": "regime shift" if stays else "recovery", "drain_time": t_c, "horizon": horizon}


# ------------------------------------------------------------- reference
def load_reference(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    p = Path(path) if path else REFERENCE_PATH
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------ per dimension
class Dimension:
    """One dimension's CSD buffer, level, departure (RCT) and open event (DK), for one run."""

    def __init__(self, name: str, ref: Optional[Mapping[str, Any]]) -> None:
        self.name = name
        self.ref = dict(ref or {})
        self.window = int(self.ref.get("level_window") or 1)
        self.u = self.ref.get("u")                       # event threshold, on the signal
        self.bound = self.ref.get("rct_bound")           # envelope bound, on the level
        self.gap = int(self.ref.get("gap") or 2)
        self.persist = self.ref.get("persist")
        self.b = int(self.ref.get("buffer") or BUFFER)
        self.h = float(self.ref.get("bandwidth") or BANDWIDTH)
        self.lookback = WARNING_LOOKBACK
        self.recent: Deque[float] = deque(maxlen=self.window)
        #: Ticks of the readings at which the monitor's evidence state was
        #: UNSTABLE, which is CSD (2026-12-17).
        self.unstable_ticks: Deque[int] = deque(maxlen=4 * WARNING_LOOKBACK)
        self.out_since: Optional[int] = None
        self.out_count = 0
        self.rct: Optional[Dict[str, Any]] = None
        self.rcts: List[Dict[str, Any]] = []
        self.event: Optional[Dict[str, Any]] = None
        self.below = 0
        self.events: List[Dict[str, Any]] = []
        self.last_alarm = False
        gpd = self.ref.get("gpd")
        self.gpd = gpd if gpd and "xi" in gpd else None
        self.reference = list(self.ref.get("ordinary_sizes") or [])
        self.censored = list(self.ref.get("censored_sizes") or [])
        #: The ordinary events on the exponential scale of each tail of
        #: `tail_set`, computed once.
        self.tails = [] if self.gpd is None else [
            (name, xi, sg, reference_z(self.reference, self.censored, xi, sg))
            for name, xi, sg in tail_set(self.gpd)]

    def _warning(self, start: int) -> Dict[str, Any]:
        lo = start - self.lookback * EVERY
        alarms = [t for t in self.unstable_ticks if lo <= t < start]
        if alarms:
            return {"warning": "warned", "lead": start - min(alarms), "first_alarm": min(alarms)}
        return {"warning": "unwarned", "lead": None}

    def read(self, tick: int, x: Optional[float], unstable: bool = False) -> Dict[str, Any]:
        out: Dict[str, Any] = {"signal": x}
        if unstable:
            self.unstable_ticks.append(tick)
        if x is None:                       # a missing reading is skipped (as in calibration)
            out["available"] = False
            return out
        self.recent.append(x)
        # CSD = UNSTABLE (2026-12-17).
        csd = bool(unstable)
        out["csd"] = {"warning": csd, "unstable": csd, "raised": csd and not self.last_alarm}
        self.last_alarm = csd
        level = _mean(self.recent) if len(self.recent) == self.window else None
        out["level"] = None if level is None else round(level, 4)
        # RCT: persistent departure above the envelope
        started = False
        if level is not None and self.bound is not None and self.persist:
            if level > self.bound:
                if self.out_since is None:
                    self.out_since = tick
                self.out_count += 1
                if self.out_count >= self.persist and self.rct is None:
                    self.rct = {"start": self.out_since, "declared": tick, "active": True,
                                **self._warning(self.out_since)}
                    self.rct["warned"] = self.rct["warning"] == "warned"
                    self.rcts.append(self.rct)
                    started = True
            else:
                self.out_since, self.out_count = None, 0
                if self.rct is not None:
                    self.rct["active"] = False
                    self.rct["end"] = tick
                    self.rct = None
        out["rct"] = dict(self.rct, started=started) if self.rct else {"active": False}
        # DK: the open cluster's peak excess against the ordinary events
        dk: Dict[str, Any] = {"dragon_king": False}
        if self.u is not None:
            if x > self.u:
                if self.event is None:
                    self.event = {"start": tick, "peak": x, "dragon_king": False}
                self.event["peak"] = max(self.event["peak"], x)
                self.event["end"] = tick
                self.event["size"] = self.event["peak"] - self.u
                self.below = 0
            elif self.event is not None:
                self.below += 1
                if self.below >= self.gap - 1:
                    self.events.append(self.event)
                    self.event, self.below = None, 0
            if self.event is not None and self.tails:
                per = {name: dk_test(rz, gpd_z(self.event["size"], xi, sg))
                       for name, xi, sg, rz in self.tails}
                test = {"p": max(t["p"] for t in per.values()), "T": per["hat"]["T"],
                        "largest": per["hat"]["largest"]}
                if test["p"] < DK_ALPHA and not self.event["dragon_king"]:
                    self.event["dragon_king"] = True
                    self.event["dk_at"] = tick
                dk = {"dragon_king": bool(self.event["dragon_king"]),
                      "test": {"p": test["p"], "T": test["T"], "largest": test["largest"]},
                      "event": {k: (round(v, 4) if isinstance(v, float) else v)
                                for k, v in self.event.items()}}
        out["dk"] = dk
        out["available"] = True
        return out


# ------------------------------------------------------------- ecosystem
class Criticality:
    """The three dimensions together, for one run: CSD -> RCT -> DK."""

    def __init__(self, reference: Optional[Mapping[str, Any]] = None) -> None:
        self.reference = reference
        dims = (reference or {}).get("dimensions") or {}
        self.dims = {d: Dimension(d, dims.get(d)) for d in DIMENSIONS}
        self.calibrated = bool(dims)
        self.burn_in_ticks = int((reference or {}).get("burn_in", {}).get("readings", 0)) * EVERY
        self.dk_declared: Optional[int] = None

    def read(self, tick: int, snapshot: Mapping[str, Any], values: Mapping[str, Any],
             unstable: bool = False) -> Dict[str, Any]:
        return self.read_signals(tick, signals(snapshot, values), unstable=unstable)

    def read_signals(self, tick: int, sig: Mapping[str, Optional[float]],
                     unstable: bool = False) -> Dict[str, Any]:
        """
        One reading from the three signals (live, or replayed offline).
        `unstable`: the monitor's evidence state is UNSTABLE at this reading,
        which is CSD on every dimension (2026-12-17).
        """
        unstable = bool(unstable)
        base = {"available": self.calibrated,
                "signals": {d: (None if v is None else round(v, 4)) for d, v in sig.items()}}
        if tick < self.burn_in_ticks:       # warm-up: only CSD (UNSTABLE) is read
            if unstable:
                for dim in self.dims.values():
                    dim.unstable_ticks.append(tick)
            return {**base, "warming_up": True, "dimensions": {}, "csd": unstable,
                    "csd_dimensions": list(DIMENSIONS) if unstable else [],
                    "csd_unstable": unstable,
                    "rct": False, "rct_dimensions": [], "warned": False, "warning": None,
                    "dragon_king": False, "dk_dimensions": [], "dragon_king_declared": False,
                    "stage": "CSD" if unstable else None}
        per = {d: self.dims[d].read(tick, sig[d], unstable) for d in DIMENSIONS}
        csd = [d for d in DIMENSIONS if per[d].get("csd", {}).get("warning")]
        rct = [d for d in DIMENSIONS if per[d].get("rct", {}).get("active")]
        dkd = [d for d in DIMENSIONS if per[d].get("dk", {}).get("dragon_king")]
        dragon = len(dkd) >= COLLECTIVE and any(d in rct for d in dkd)
        raised_dk = dragon and self.dk_declared is None
        if raised_dk:
            self.dk_declared = tick
        labels = [per[d]["rct"].get("warning") for d in rct]
        warning = ("warned" if "warned" in labels else "unwarned" if labels else None)
        stage = "DK" if dragon else "RCT" if rct else "CSD" if (csd or unstable) else None
        return {
            **base, "warming_up": False,
            "dimensions": per,
            "csd": unstable, "csd_dimensions": csd, "csd_unstable": unstable,
            "rct": bool(rct), "rct_dimensions": rct,
            "warned": warning == "warned", "warning": warning,
            "dragon_king": dragon, "dk_dimensions": dkd, "dragon_king_declared": raised_dk,
            "stage": stage,
        }


# ------------------------------------------------- readers of one reading
def _record(reading: Any) -> Mapping[str, Any]:
    if isinstance(reading, Mapping):
        return reading.get("dk") or {}
    return getattr(reading, "dk", None) or {}


def csd_at(reading: Any) -> bool:
    return bool(_record(reading).get("csd"))


def rct_at(reading: Any) -> bool:
    return bool(_record(reading).get("rct"))


def dragon_king_at(reading: Any) -> bool:
    return bool(_record(reading).get("dragon_king"))


def stage_at(reading: Any) -> Optional[str]:
    return _record(reading).get("stage")
