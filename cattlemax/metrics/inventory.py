"""Presence-level helpers for head-count reports: the reporting calendar, where
the record starts, exits per month, and who cannot be placed.

Head counts themselves are by STAGE and are defined once, in
cattlemax.metrics.phases (LVR 2026-12-22 replaced the age/sex classes with
the stage model: birth, weaning, 1 year, 1st breeding, 1st calving).

An animal is PRESENT on day d when entry_date <= d and it had not left
(exit_date empty, or after d). Animals that cannot be placed (no recorded
entry or exit date) are not counted on any date; every report lists them.
"""
from __future__ import annotations

import calendar
import datetime as dt
from collections import Counter


def month_ends(first: dt.date, last: dt.date) -> list[dt.date]:
    """Last day of each month from first's month through the month before last,
    then last itself (the pull date)."""
    out, y, m = [], first.year, first.month
    while (y, m) < (last.year, last.month):
        out.append(dt.date(y, m, calendar.monthrange(y, m)[1]))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    out.append(last)
    return out


def record_start(presence: list[dict]) -> dt.date | None:
    """First recorded exit. Before it the export holds no departures, so a head
    count would include every animal that left before recording began."""
    xs = [r["exit_date"] for r in presence if r["placed"] and r["exit_date"] is not None]
    return min(xs) if xs else None


def present(presence: list[dict], dates: list[dt.date]) -> list[int]:
    """Plain head count on each date - the check every stage total must equal."""
    placed = [r for r in presence if r["placed"]]
    return [sum(1 for r in placed if r["entry_date"] <= d and (r["exit_date"] is None or r["exit_date"] > d))
            for d in dates]


def exits_by_month(presence: list[dict], first: dt.date, last: dt.date,
                   stage_at_exit: dict, stages: list[str]) -> list[dict]:
    """Animals sold and died per calendar month, with the stage each was in
    when it left (stage_at_exit from metrics.phases.exit_stage)."""
    rows = {}
    for d in month_ends(first, last):
        rows[(d.year, d.month)] = {"month": dt.date(d.year, d.month, 1), "sold": 0, "died": 0,
                                   **{f"sold {k}": 0 for k in stages},
                                   **{f"died {k}": 0 for k in stages}}
    for r in presence:
        if not r["placed"] or r["exit_date"] is None:
            continue
        key = (r["exit_date"].year, r["exit_date"].month)
        if key not in rows:
            continue
        k = stage_at_exit.get(r["animal_id"])
        if k is None:
            raise RuntimeError(f"animal {r['animal_id']} left the herd but has no stage row")
        rows[key][r["exit_type"]] += 1
        rows[key][f"{r['exit_type']} {k}"] += 1
    return list(rows.values())


def not_placed(presence: list[dict]) -> list[dict]:
    """Who is left out of every count by date, and why."""
    c = Counter((r["status"], r["not_placed_reason"]) for r in presence if not r["placed"])
    return [{"status": s, "reason": why, "n": n} for (s, why), n in c.most_common()]
