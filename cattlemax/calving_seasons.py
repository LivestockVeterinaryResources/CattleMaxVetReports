"""Calving-season runner: the deterministic step behind the setup-herd skill
(port of R/calving_seasons.R).

Detection lives in cattlemax.birth_cohorts - one definition. This is only the
runner the skill calls on a NEW herd: read the export, decide who is
home-raised, run the detector, and emit the approval ARTIFACT for the user to
eyeball and sign off.

Eligibility and date parsing use the same functions as the pipeline
(home_raised, to_date, to_boolean) - one definition, so the seasons approved
here are exactly the seasons the tables will use.

PUBLIC-REPO DISCIPLINE. The method ships in the repo; the ANSWER never does.
Every output is derived from real calving dates and counts, so it goes to a
gitignored directory and must not be committed.

    python -m cattlemax.calving_seasons <pull or account id> [--review-min-n 40]
    python -m cattlemax.calving_seasons approve <pull or account id> --by <name>

Outputs (all in that pull's table folder, data/silver-data/<pull>/, gitignored): calving_seasons_approval.csv (one row
per season), _approval_meta.csv (approved PENDING -> APPROVED by `approve`),
_approval_flags.csv (future-dated births), _approval.png (the graphic).
The pipeline step build_calving_seasons refuses to run until the meta says
APPROVED for this pull and the seasons it recomputes match these exactly.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import re
import sys
from pathlib import Path

from .birth_cohorts import birth_cohorts, home_raised
from .io import date_to_days, read_export_csv, to_boolean, to_date

# Cohorts smaller than this are SURFACED for the user to confirm during setup -
# NOT dropped and NOT a detection threshold. 40 is LVR's review number
# (2026-12-21); a small season is hers to accept or merge, not the engine's.
REVIEW_MIN_N = 40


def _pull_date(pull_dir: Path) -> dt.date:
    m = re.search(r"_([0-9]{12})$", pull_dir.name)
    if not m:
        raise ValueError(f"cannot read a pull date from '{pull_dir.name}' - pass --pull-date")
    return dt.datetime.strptime(m.group(1), "%Y%m%d%H%M").date()


def _herd_name(pull_dir: Path) -> str:
    m = re.match(r"^[0-9]+_(.+)_[0-9]{12}$", pull_dir.name)
    return (m.group(1) if m else pull_dir.name).replace("_", " ")


def _write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def _plot(days, seasons, png: Path, herd: str, pull_date: dt.date) -> bool:
    """Weekly home-raised births with one line per season onset. Greyscale
    bars, accent lines (golden rule 10). Returns False if matplotlib is absent."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return False
    import numpy as np
    from .io import days_to_date
    d = np.array([x for x in days if x == x])
    if not len(d):
        return False
    wk = d - ((d + 3) % 7)
    allw = np.arange(wk.min(), wk.max() + 1, 7)
    cnt = np.bincount(((wk - wk.min()) // 7).astype(int), minlength=len(allw))
    x = [days_to_date(w) for w in allw]
    fig, ax = plt.subplots(figsize=(14, 6.2), dpi=110)
    ax.vlines(x, 0, cnt, color="#9a9a9a", linewidth=2.2)
    accent = "#c0392b"
    for s in seasons or []:
        on = dt.date.fromisoformat(s["first_birth"])
        ax.axvline(on, color=accent, linewidth=1.4)
        label = s["birth_cohort"] + (" (review)" if s["flag_small"] else "")
        ax.text(on, ax.get_ylim()[1], label, rotation=90, va="top", ha="right",
                fontsize=7, color=accent)
    ax.set_ylabel("home-raised births / week")
    ax.set_title(f"{herd} - calving seasons (pull {pull_date.isoformat()})")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    fig.savefig(png)
    plt.close(fig)
    return True


def run(pull_dir: str | Path, out_dir: str | Path, pull_date: dt.date | None = None,
        herd: str | None = None, review_min_n: int = REVIEW_MIN_N, verbose: bool = True,
        approve_hint: str | None = None):
    pull_dir, out_dir = Path(pull_dir), Path(out_dir)
    if not pull_dir.is_dir():
        raise FileNotFoundError(pull_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pull_date = pull_date or _pull_date(pull_dir)
    herd = herd or _herd_name(pull_dir)

    _, a = read_export_csv(pull_dir / "animals.csv")
    if "birth_date" not in a:
        raise KeyError("animals.csv has no birth_date column")
    bdays = [date_to_days(to_date(v)) for v in a["birth_date"]]
    eligible = home_raised(a["status"], [to_boolean(v) for v in a["purchased"]])

    coh = birth_cohorts(bdays, pull_date, eligible=eligible, verbose=verbose)
    seasons = coh.seasons
    if seasons:
        for s in seasons:
            s["flag_small"] = s["n"] < review_min_n        # flagged for review, not a filter

    # future-dated births: held out of detection - surface the exact animals, never corrected
    fut = [i for i, s in enumerate(coh.cohort_status) if s == "future_dated"]
    get = lambda c, i: a[c][i] if c in a else None
    flags = [{"issue": "future_dated", "id": get("id", i), "ear_tag": get("ear_tag", i),
              "name": get("name", i), "status": get("status", i),
              "birth_date": a["birth_date"][i]} for i in fut]
    if flags:
        _write_csv(out_dir / "calving_seasons_approval_flags.csv", flags)

    csv_path = out_dir / "calving_seasons_approval.csv"
    png_path = out_dir / "calving_seasons_approval.png"
    if seasons:
        _write_csv(csv_path, seasons)
        _write_csv(out_dir / "calving_seasons_approval_meta.csv", [{
            "herd": herd, "pull_date": pull_date.isoformat(), "horizon": coh.horizon.isoformat(),
            "n_home_raised": sum(s == "assigned" for s in coh.cohort_status),
            "n_offseason_folded": sum(coh.flag_offseason), "n_future_dated": len(fut),
            "review_min_n": review_min_n, "n_small_cohorts": sum(s["flag_small"] for s in seasons),
            "approved": "PENDING", "approved_by": "", "approved_on": ""}])
    plotted = _plot([b for b, e in zip(bdays, eligible) if e], seasons, png_path, herd, pull_date)

    if verbose and seasons:
        print(f"\n{herd} - {len(seasons)} calving seasons (horizon {coh.horizon.isoformat()}):")
        print(f"  {'birth_cohort':>12}  {'first_birth':<10}  {'last_birth':<10}  {'n':>5}  offseason  small")
        for s in seasons:
            print(f"  {s['birth_cohort']:>12}  {s['first_birth']}  {s['last_birth']}  {s['n']:>5}  "
                  f"{str(s['flag_offseason']):<9}  {s['flag_small']}")
        print("\nartifact :", csv_path)
        print("graphic  :", png_path if plotted else
              "NOT PRODUCED - matplotlib is not installed (install the 'plot' extra). "
              "Setup cannot be approved without the graphic.")
        if flags:
            print(f"\nFLAGGED: {len(flags)} future-dated birth(s) (born after the pull) held out "
                  "- review, not corrected:")
            for f in flags:
                print("  ", f)
        small = [s for s in seasons if s["flag_small"]]
        if small:
            print(f"\nREVIEW: {len(small)} cohort(s) under n={review_min_n} "
                  "- ask the user to accept or merge (not dropped):")
            for s in small:
                print(f"   {s['birth_cohort']:>12}  {s['first_birth']}  {s['last_birth']}  n={s['n']}")
        print("approval : PENDING - show the graphic to the user, then record their sign-off with")
        print(f"           python -m cattlemax.calving_seasons approve {approve_hint or '<pull>'} --by <name>")
        print("           The pipeline will not build season-dependent tables until then.")
    elif verbose:
        print(herd, ": too few home-raised births in horizon to detect seasons.")
    return seasons


def approve(out_dir: str | Path, by: str) -> None:
    """Record the user's sign-off on the seasons they were shown."""
    meta = Path(out_dir) / "calving_seasons_approval_meta.csv"
    if not meta.is_file():
        raise FileNotFoundError(f"{meta} - run the season detection first")
    with open(meta, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    rows[0].update(approved="APPROVED", approved_by=by, approved_on=dt.date.today().isoformat())
    _write_csv(meta, rows)
    print(f"calving seasons APPROVED by {by} for pull {rows[0]['pull_date']}")


def main(argv: list[str]) -> int:
    from .config import PullRequired, cm_config
    try:
        if argv[:1] == ["approve"]:
            ap = argparse.ArgumentParser(prog="python -m cattlemax.calving_seasons approve")
            ap.add_argument("pull", nargs="?", help="pull folder or account id")
            ap.add_argument("--by", required=True, help="who approved the seasons")
            a = ap.parse_args(argv[1:])
            approve(cm_config(a.pull).silver, a.by)
            return 0
        ap = argparse.ArgumentParser(prog="python -m cattlemax.calving_seasons")
        ap.add_argument("pull", nargs="?", help="pull folder or account id")
        ap.add_argument("--review-min-n", type=int, default=REVIEW_MIN_N)
        a = ap.parse_args(argv)
        cfg = cm_config(a.pull)
    except PullRequired as e:
        print(e, file=sys.stderr)
        return 1
    run(cfg.pull_dir, cfg.silver, pull_date=cfg.pull_date, herd=cfg.herd,
        review_min_n=a.review_min_n, approve_hint=cfg.pull)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
