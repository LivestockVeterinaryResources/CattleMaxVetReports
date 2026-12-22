"""animals.parquet -> calving_seasons.parquet : the herd's APPROVED calving
seasons, stored once, read by every table that needs a season.

Before this table existed the seasons were recomputed in memory by each
build and nothing tied them to the user's approval (LVR 2026-12-21: "where
are the calving seasons stored?"). Now:

  1. Setup (cattlemax.calving_seasons) detects the seasons and shows the user
     the graphic; `approve` stamps calving_seasons_approval_meta.csv.
  2. This step recomputes the seasons from animals.parquet with the same rule
     and checks they are IDENTICAL to what was approved, for the same pull.
     If not approved, or not identical, it STOPS and says why (golden rule 3).
  3. It writes one row per season WINDOW (a range of dates), carrying the
     approval stamp. calves and cow_lactations assign seasons from this table.

    python -m cattlemax.build_calving_seasons [--allow-unapproved-seasons]

--allow-unapproved-seasons is for development only: the table is still
written, stamped approved = false, so nothing downstream can mistake it for
an approved definition.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pyarrow as pa

from .birth_cohorts import SeasonWindows, birth_cohorts, home_raised
from .config import Config, cm_announce, cm_config
from .io import date_to_days, days_to_date, read_export_csv, read_silver, write_silver

APPROVAL_CSV = "calving_seasons_approval.csv"
APPROVAL_META = "calving_seasons_approval_meta.csv"

SCHEMA = pa.schema([
    ("window_id", pa.int32()),
    ("window_start_excl", pa.date32()), ("window_end_incl", pa.date32()),
    ("calving_season", pa.string()), ("season", pa.string()), ("season_year", pa.int32()),
    ("offseason_window", pa.bool_()),
    ("first_birth", pa.date32()), ("last_birth", pa.date32()), ("n_home_raised", pa.int32()),
    ("fold_order", pa.int32()),
    ("horizon", pa.date32()), ("pull_date", pa.date32()),
    ("approved", pa.bool_()), ("approved_by", pa.string()), ("approved_on", pa.string()),
])


class SeasonsNotApproved(Exception):
    pass


def _summary_key(seasons: list[dict]) -> list[tuple]:
    return [(s["birth_cohort"], s["first_birth"], s["last_birth"], str(s["n"]),
             str(s["flag_offseason"]).lower()) for s in seasons]


def check_approval(cfg: Config, seasons: list[dict]) -> tuple[bool, str, str, str]:
    """(approved?, approved_by, approved_on, reason). Approval only counts for
    the same pull AND the identical season definition."""
    meta_p, csv_p = cfg.silver / APPROVAL_META, cfg.silver / APPROVAL_CSV
    if not meta_p.is_file() or not csv_p.is_file():
        return False, "", "", ("setup has not been run for this herd - run "
                               f"`python -m cattlemax.calving_seasons {cfg.pull}`")
    _, m = read_export_csv(meta_p)
    _, c = read_export_csv(csv_p)
    status = (m.get("approved") or [None])[0]
    by, on = (m.get("approved_by") or [""])[0] or "", (m.get("approved_on") or [""])[0] or ""
    if (m.get("pull_date") or [None])[0] != cfg.pull_date.isoformat():
        return False, by, on, "the seasons were approved for a different pull - re-run setup"
    approved_rows = [{"birth_cohort": c["birth_cohort"][i], "first_birth": c["first_birth"][i],
                      "last_birth": c["last_birth"][i], "n": c["n"][i],
                      "flag_offseason": c["flag_offseason"][i]} for i in range(len(c["birth_cohort"]))]
    if _summary_key(approved_rows) != _summary_key(seasons):
        return False, by, on, "the seasons computed now differ from the ones shown for approval - re-run setup"
    if status != "APPROVED":
        return False, by, on, (f"the seasons are {status or 'not approved'} - show the user the graphic, then "
                               f"`python -m cattlemax.calving_seasons approve {cfg.pull} --by <name>`")
    return True, by, on, ""


def build(cfg: Config, allow_unapproved: bool = False) -> pa.Table:
    a = read_silver(cfg.silver, "animals").to_pylist()
    elig = home_raised([r["status"] for r in a], [r["purchased"] for r in a])
    bdays = [date_to_days(r["birth_date"]) for r in a]
    coh = birth_cohorts(bdays, cfg.pull_date, eligible=elig, verbose=True)
    win = coh.windows
    if win is None:
        raise SeasonsNotApproved("no calving seasons could be detected for this herd")

    # self-check: the stored windows must give every home-raised birth its own season
    mine = [i for i, s in enumerate(coh.cohort_status) if s == "assigned"]
    back, _, _ = win.assign([bdays[i] for i in mine])
    bad = sum(b != coh.birth_cohort[i] for b, i in zip(back, mine))
    if bad:
        raise RuntimeError(f"season windows disagree with the birth cohorts on {bad} births")

    ok, by, on, why = check_approval(cfg, coh.seasons)
    if not ok:
        if not allow_unapproved:
            raise SeasonsNotApproved("calving seasons are not approved: " + why)
        print("WARNING: building with UNAPPROVED seasons (stamped approved = false):", why)

    rows = []
    for k, w in enumerate(win.rows, 1):
        lab = w["calving_season"]
        rows.append({
            "window_id": k,
            "window_start_excl": days_to_date(w["window_start_excl"]),
            "window_end_incl": days_to_date(w["window_end_incl"]),
            "calving_season": lab, "season": lab.split(" ")[0], "season_year": int(lab.split(" ")[1]),
            "offseason_window": w["offseason_window"],
            "first_birth": days_to_date(w["first_birth"]), "last_birth": days_to_date(w["last_birth"]),
            "n_home_raised": w["n_home_raised"], "fold_order": w["fold_order"],
            "horizon": coh.horizon, "pull_date": cfg.pull_date,
            "approved": ok, "approved_by": by or None, "approved_on": on or None})
    t = pa.Table.from_pylist(rows, schema=SCHEMA)
    print(f"calving seasons: {len(coh.seasons)} seasons in {t.num_rows} windows | "
          f"approved: {ok}" + (f" by {by} on {on}" if ok else ""))
    write_silver(t, cfg.silver, "calving_seasons")
    return t


def load_windows(cfg: Config) -> SeasonWindows:
    """The stored season windows, for any table that assigns seasons."""
    t = read_silver(cfg.silver, "calving_seasons").to_pylist()
    if not t:
        raise SeasonsNotApproved("calving_seasons table is empty")
    if t[0]["pull_date"] != cfg.pull_date:
        raise SeasonsNotApproved("calving_seasons was built for a different pull - rebuild it")
    rows = [{**r,
             "window_start_excl": date_to_days(r["window_start_excl"]),
             "window_end_incl": date_to_days(r["window_end_incl"]),
             "first_birth": date_to_days(r["first_birth"]),
             "last_birth": date_to_days(r["last_birth"])} for r in t]
    return SeasonWindows(rows=rows, horizon_days=date_to_days(t[0]["horizon"]),
                         pull_days=date_to_days(t[0]["pull_date"]))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m cattlemax.build_calving_seasons")
    ap.add_argument("pull", nargs="?", help="pull folder or account id")
    ap.add_argument("--allow-unapproved-seasons", action="store_true")
    a = ap.parse_args(argv)
    cfg = cm_config(a.pull)
    cm_announce(cfg)
    try:
        build(cfg, allow_unapproved=a.allow_unapproved_seasons)
    except SeasonsNotApproved as e:
        print("STOP:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
