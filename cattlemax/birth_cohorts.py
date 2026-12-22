"""Birth cohorts from the birth-date distribution (port of R/birth_cohorts.R).

One definition, reused by every table that needs a cohort. Settled with LVR
2026-08-17/18; future-dated handling 2026-12-21.

POPULATION. Cohorts describe THIS herd's calving seasons, so detection runs on
home-raised calves only (see home_raised()). Only the last 10 years (pull year
- 10) are cohorted; earlier births are pre_horizon. A birth AFTER the pull is
future_dated: held out, never corrected.

THE RULE, distribution-driven, NO absolute count:
 1. Weekly births (weeks start Monday), SMOOTHED with a centred 5-week moving
    average so a 1-2 week lull inside a season fills in.
 2. STANDARDIZED to the local scale (each week / the local peak over +/-8 wk).
 3. A VALLEY is a run of >= 2 weeks below 0.12 of the local peak, not touching
    either end; cut at its DEEPEST week (first, on a tie) - skew-aware.
 4. Label = season + year of each distribution's ONSET. Fall onsets Jun-Oct,
    Spring onsets Nov-Mar (Nov/Dec -> next year's Spring). Adjacent same-label
    pieces are one lumpy season and merge.
 5. An off-season onset (Apr/May) is a blip: FOLDED into the nearest real
    season by date, flag_offseason = TRUE so it stays traceable.

EXACTNESS. R's stats::filter sums the window as x[i+2], x[i+1], x[i], x[i-1],
x[i-2], each times 0.2, accumulated left to right. The same order is used here
so every smoothed value is bit-identical - a different order can flip a tie in
the deepest-week choice and move a cut.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field

import numpy as np

from .io import days_to_date, date_to_days

SMOOTH_WEIGHT = 0.2      # 5-week centred moving average (1/5)
LOCAL_HALF = 8           # local-peak window, +/- weeks
VALLEY_Z = 0.12          # standardized floor that marks a valley


@dataclass
class SeasonWindows:
    """The season partition as WINDOWS OF DATES - the form stored in the
    calving_seasons table, so every table assigns seasons from one stored,
    approved definition instead of recomputing it (LVR 2026-12-21).

    One row per window: dates in (window_start_excl, window_end_incl] belong
    to it. A normal window carries its season; an off-season window's dates
    fold to the NEAREST real season by date (ties -> lowest fold_order, which
    reproduces the original rule exactly). A date in no window is outside the
    detected range. Rows are dicts with dates as days-since-1970 floats."""
    rows: list[dict]
    horizon_days: float
    pull_days: float

    def _spans(self):
        sp = {}
        for r in self.rows:
            if r["offseason_window"]:
                continue
            lo, hi, o = sp.get(r["calving_season"], (math.inf, -math.inf, r["fold_order"]))
            sp[r["calving_season"]] = (min(lo, r["first_birth"]), max(hi, r["last_birth"]), o)
        return sorted(((L, lo, hi) for L, (lo, hi, o) in sp.items()), key=lambda s: sp[s[0]][2])

    def assign(self, days) -> tuple[list, list, list]:
        """-> (season label or None, season_status, in_offseason_window) per date.
        season_status: assigned | no_date | pre_horizon | future_dated |
        outside_detected_range."""
        spans = self._spans()
        labels, status, off = [], [], []
        for x in np.asarray(days, dtype=float):
            if np.isnan(x):
                labels.append(None); status.append("no_date"); off.append(False); continue
            if x < self.horizon_days:
                labels.append(None); status.append("pre_horizon"); off.append(False); continue
            if x > self.pull_days:
                labels.append(None); status.append("future_dated"); off.append(False); continue
            w = next((r for r in self.rows if r["window_start_excl"] < x <= r["window_end_incl"]), None)
            if w is None:                      # before the first / after the last detected season
                labels.append(None); status.append("outside_detected_range"); off.append(False); continue
            off.append(bool(w["offseason_window"]))
            if not w["offseason_window"] or not spans:     # no real season to fold into
                labels.append(w["calving_season"]); status.append("assigned"); continue
            dst = [0.0 if lo <= x <= hi else min(abs(x - lo), abs(x - hi)) for _, lo, hi in spans]
            labels.append(spans[int(np.argmin(dst))][0]); status.append("assigned")
        return labels, status, off


@dataclass
class Cohorts:
    birth_cohort: list
    cohort_season: list
    cohort_year: list
    cohort_status: list
    flag_offseason: list
    seasons: list[dict] | None
    horizon: dt.date
    n: int = field(default=0)
    windows: SeasonWindows | None = None


def home_raised(status: list, purchased: list) -> np.ndarray:
    """Eligible for cohort detection: born in this herd and not a pedigree
    Reference record. One definition for every caller.

    status is never missing in any herd tested; if it is, refuse rather than
    guess (R silently treated it as eligible-but-never-pre_horizon)."""
    if any(s is None for s in status):
        raise ValueError("status is missing for some animals - cannot decide who is home-raised")
    is_ref = np.array([s == "Reference" for s in status], dtype=bool)
    bought = np.array([p is True for p in purchased], dtype=bool)
    return ~is_ref & ~bought


def _season(month: int) -> str:
    if 6 <= month <= 10:
        return "Fall"
    if month in (11, 12, 1, 2, 3):
        return "Spring"
    return "Other"


def _smooth(cnt: np.ndarray) -> np.ndarray:
    """Centred 5-wk MA, R's summation order; the 2 weeks at each edge keep the raw count."""
    c = cnt.astype(float)
    m = len(c)
    sm = c.copy()
    if m >= 5:
        z = SMOOTH_WEIGHT * c[4:m]          # j=0: x[i+2]
        z = z + SMOOTH_WEIGHT * c[3:m - 1]  # j=1: x[i+1]
        z = z + SMOOTH_WEIGHT * c[2:m - 2]  # j=2: x[i]
        z = z + SMOOTH_WEIGHT * c[1:m - 3]  # j=3: x[i-1]
        z = z + SMOOTH_WEIGHT * c[0:m - 4]  # j=4: x[i-2]
        sm[2:m - 2] = z
    return sm


def birth_cohorts(birth_days, pull_date: dt.date, eligible=None, verbose: bool = True) -> Cohorts:
    """birth_days: days since 1970-01-01 (NaN = no birth date), aligned to animals."""
    bdays = np.asarray(birth_days, dtype=float)
    n = len(bdays)
    elig = np.ones(n, bool) if eligible is None else np.asarray(eligible, dtype=bool)

    horizon = dt.date(pull_date.year - 10, 1, 1)
    h, p = date_to_days(horizon), date_to_days(pull_date)
    has = ~np.isnan(bdays)

    status = np.full(n, "assigned", dtype=object)
    status[~elig] = "out_of_scope"
    status[~has] = "no_birth_date"
    with np.errstate(invalid="ignore"):
        status[elig & has & (bdays < h)] = "pre_horizon"
        status[elig & has & (bdays > p)] = "future_dated"
    use = status == "assigned"

    out_label = [None] * n
    out_season = [None] * n
    out_year = [None] * n
    out_flag = [False] * n
    seasons = None
    windows = None

    idx = np.flatnonzero(use)
    bd = bdays[idx]
    if len(bd) >= 2:
        # weekly counts; a week starts on the Monday on/before each date (1970-01-01 was a Thursday)
        wk = bd - ((bd + 3) % 7)
        w0, w1 = wk.min(), wk.max()
        allw = np.arange(w0, w1 + 1, 7)
        cnt = np.bincount(((wk - w0) // 7).astype(int), minlength=len(allw))
        m = len(cnt)
        sm = _smooth(cnt)
        scale = np.array([sm[max(0, i - LOCAL_HALF):min(m, i + LOCAL_HALF + 1)].max() for i in range(m)])
        z = sm / np.maximum(scale, 1e-9)

        # valleys: runs below the floor, not touching an end, >= 2 weeks; cut at the deepest week
        low = z < VALLEY_Z
        cuts = []
        i = 0
        while i < m:
            if not low[i]:
                i += 1
                continue
            a = i
            while i < m and low[i]:
                i += 1
            b = i - 1
            if a != 0 and b != m - 1 and (b - a + 1) >= 2:
                cuts.append(allw[a + int(np.argmin(sm[a:b + 1]))])

        # segments are right-closed intervals (edge_k-1, edge_k], as R's cut()
        edges = np.array([w0 - 7, *sorted(cuts), w1 + 7])
        seg = np.searchsorted(edges, bd, side="left")
        ids = np.unique(seg)
        seglab, segother = {}, {}
        for g in ids:
            onset = days_to_date(bd[seg == g].min())
            ss = _season(onset.month)
            cy = onset.year + 1 if (ss == "Spring" and onset.month >= 11) else onset.year
            seglab[g] = f"{ss} {cy}"          # adjacent same-label pieces share this -> merged
            segother[g] = ss == "Other"

        lab_use = [seglab[g] for g in seg]
        flag_use = [segother[g] for g in seg]

        # fold each off-season blip into the NEAREST real season by date (LVR 2026-08-18)
        real_lab = list(dict.fromkeys(l for l, f in zip(lab_use, flag_use) if not f))
        spans = []
        for L in real_lab:
            xs = [x for x, l, f in zip(bd, lab_use, flag_use) if l == L and not f]
            spans.append((min(xs), max(xs)))
        wrows = []
        for g in ids:
            xs = bd[seg == g]
            lab = seglab[g]
            wrows.append({"window_start_excl": float(edges[g - 1]), "window_end_incl": float(edges[g]),
                          "calving_season": lab, "offseason_window": bool(segother[g]),
                          "first_birth": float(xs.min()), "last_birth": float(xs.max()),
                          "n_home_raised": int(len(xs)),
                          "fold_order": None if segother[g] else real_lab.index(lab)})
        windows = SeasonWindows(rows=wrows, horizon_days=h, pull_days=p)
        if any(flag_use) and not all(flag_use):
            for k, f in enumerate(flag_use):
                if not f:
                    continue
                x = bd[k]
                dst = [0.0 if lo <= x <= hi else min(abs(x - lo), abs(x - hi)) for lo, hi in spans]
                lab_use[k] = real_lab[int(np.argmin(dst))]

        for k, j in enumerate(idx):
            out_label[j] = lab_use[k]
            out_season[j] = lab_use[k].split(" ", 1)[0]
            out_year[j] = int(lab_use[k].rsplit(" ", 1)[1])
            out_flag[j] = flag_use[k]

        order = np.argsort(bd, kind="stable")
        ord_lab = list(dict.fromkeys(lab_use[k] for k in order))
        seasons = []
        for L in ord_lab:
            dd = [bd[k] for k in range(len(bd)) if lab_use[k] == L]
            seasons.append({"birth_cohort": L,
                            "first_birth": days_to_date(min(dd)).isoformat(),
                            "last_birth": days_to_date(max(dd)).isoformat(),
                            "n": len(dd),
                            "flag_offseason": any(flag_use[k] for k in range(len(bd)) if lab_use[k] == L)})
        if verbose:
            print("birth cohorts:", len(seasons), "on", int(use.sum()), "home-raised calves;",
                  sum(flag_use), "off-season calf(s) folded into the nearest season")

    return Cohorts(birth_cohort=out_label, cohort_season=out_season, cohort_year=out_year,
                   cohort_status=list(status), flag_offseason=out_flag, seasons=seasons,
                   horizon=horizon, n=n, windows=windows)
