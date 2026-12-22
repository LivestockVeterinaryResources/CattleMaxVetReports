"""Stage counts on any date, the stage at exit, and the stage + day of stage
for any event. The ONE definition every head count uses (LVR 2026-12-22).

Reads animal_phases (one row per animal per stage; half-open intervals).
Stage rules live in cattlemax.build_animal_phases; this module only counts.
Picture: reference/stage_timeline.svg.

  stage_counts(rows, dates)          -> head count per stage on each date
  exit_stage(rows)                   -> {animal_id: stage it was in when it left}
  phase_on(index, animal_id, date)   -> (stage, day_of_stage, start_recorded)
  tag_events(rows, events)           -> each event with its stage and day of stage

Day of stage = event date - phase_start (day 0 = first day, like age). It
comes with start_recorded so a reader can leave out stages whose start is a
purchase rather than a recorded event.
"""
from __future__ import annotations

import bisect
import datetime as dt
from collections import Counter, defaultdict

STAGES = ["nursing", "weaned", "growing", "bred_heifer", "cow", "breeding_bull", "unknown"]
LABELS = {"nursing": "Nursing calves", "weaned": "Weaned calves", "growing": "Growing",
          "bred_heifer": "Bred heifers", "cow": "Cows", "breeding_bull": "Breeding bulls",
          "unknown": "Stage unknown"}
DEFINITIONS = {
    "nursing": "birth to weaning; to 1 year of age when no weaning date is recorded",
    "weaned": "weaning to 1 year of age",
    "growing": "1 year of age to first breeding; steers stay here until they leave",
    "bred_heifer": "first breeding to first calving",
    "cow": "first calving onward",
    "breeding_bull": "first use as a sire onward",
    "unknown": "purchased with no birth date, before any breeding or calving",
}
GROWING_SEX = {"Heifer": "heifers", "Bull": "bulls", "Steer": "steers", None: "no sex recorded"}


def _in(r: dict, d: dt.date) -> bool:
    return r["in_herd_start"] <= d and (r["phase_end"] is None or d < r["phase_end"])


def stage_counts(rows: list[dict], dates: list[dt.date]) -> list[dict]:
    """Head count per stage on each date, plus Growing split by sex and the
    nursing calves with no weaning date recorded."""
    out = []
    for d in dates:
        c, g, nw = Counter(), Counter(), 0
        for r in rows:
            if _in(r, d):
                c[r["phase"]] += 1
                if r["phase"] == "growing":
                    g[GROWING_SEX.get(r["sex"], r["sex"])] += 1
                if r["phase"] == "nursing" and not r["weaning_recorded"]:
                    nw += 1
        out.append({"date": d, **{s: c[s] for s in STAGES}, "Total": sum(c.values()),
                    **{f"growing: {v}": g[v] for v in GROWING_SEX.values()},
                    "nursing: no weaning date": nw})
    return out


def exit_stage(rows: list[dict]) -> dict:
    """The stage each animal was in on its last day (its last row)."""
    last = {}
    for r in rows:
        if r["animal_id"] not in last or r["phase_seq"] > last[r["animal_id"]]["phase_seq"]:
            last[r["animal_id"]] = r
    return {a: r["phase"] for a, r in last.items()}


def index(rows: list[dict]) -> dict:
    ix = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r["animal_id"], r["in_herd_start"], r["phase_seq"])):
        ix[r["animal_id"]].append(r)
    return ix


def phase_on(ix: dict, animal_id: str, d: dt.date):
    rs = [r for r in ix.get(animal_id, []) if _in(r, d)]
    if not rs:
        return None, None, None
    r = rs[0]
    return r["phase"], (d - r["phase_start"]).days, r["start_recorded"]


def tag_events(rows: list[dict], events: list[dict], id_key="animal_id", date_key="date") -> list[dict]:
    ix = index(rows)
    out = []
    for e in events:
        ph, day, rec = phase_on(ix, e[id_key], e[date_key])
        out.append({**e, "phase": ph, "day_of_phase": day, "phase_start_recorded": rec})
    return out
