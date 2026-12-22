"""Render the standard reports into self-contained HTML (one file, no network,
emailable). Reports hold herd data, so they are written to reports/, which is
gitignored except reports/templates/.

    python -m cattlemax.report <account id or pull folder>
    python -m cattlemax.report            # only if data/ holds one herd

Every report is stamped with the pull, its date, the definitions used and the
code version (golden rule 4). The numbers come from cattlemax.metrics - the
report only lays them out.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

from .config import Config, PullRequired, cm_announce, cm_config
from .io import read_silver
from .metrics import inventory as inv
from .metrics import phases as ph


def code_version(root: Path) -> str:
    try:
        h = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", "cattlemax", "reports/templates"],
                               capture_output=True, text=True).stdout.strip()
        return h + (" + uncommitted changes" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown (not a git checkout)"


def _iso(v):
    return v.isoformat() if isinstance(v, (dt.date, dt.datetime)) else v


def herd_inventory(cfg: Config) -> Path:
    pres = read_silver(cfg.silver, "herd_presence").to_pylist()
    start = inv.record_start(pres)
    if start is None:
        raise SystemExit("STOP: no recorded exit dates - cannot place departures on a calendar")
    first = dt.date(start.year, start.month, 1)
    dates = inv.month_ends(first, cfg.pull_date)
    stage_rows = read_silver(cfg.silver, "animal_phases").to_pylist()
    raw = ph.stage_counts(stage_rows, dates)
    heads = inv.present(pres, dates)
    bad = [d for d, r, h in zip(dates, raw, heads) if r["Total"] != h]
    if bad:                                    # every animal present must be in exactly one stage
        raise RuntimeError(f"stage totals differ from the head count on {len(bad)} dates, first {bad[0]}")
    shown = [s for s in ph.STAGES if any(r[s] for r in raw)]
    lab = ph.LABELS
    counts = [{"date": r["date"], **{lab[s]: r[s] for s in shown}, "Total": r["Total"],
               **{f"Growing: {v}": r[f"growing: {v}"] for v in ph.GROWING_SEX.values()
                  if any(x[f"growing: {v}"] for x in raw)},
               "Nursing calves: no weaning date": r["nursing: no weaning date"]} for r in raw]
    exits = inv.exits_by_month(pres, first, cfg.pull_date,
                               {a: lab[s] for a, s in ph.exit_stage(stage_rows).items()},
                               [lab[s] for s in ph.STAGES])
    status = [r["status"] for r in pres]
    data = {
        "herd": cfg.herd, "brand": cfg.brand, "pull": cfg.pull, "pull_date": cfg.pull_date.isoformat(),
        "generated": dt.date.today().isoformat(), "code_version": code_version(cfg.root),
        "first_date": first.isoformat(), "classes": [lab[s] for s in shown],
        "definitions": {lab[s]: ph.DEFINITIONS[s] for s in ph.STAGES},
        "inventory": [{k: _iso(v) for k, v in r.items()} for r in counts],
        "exits": [{k: _iso(v) for k, v in r.items()} for r in exits],
        "not_placed": inv.not_placed(pres),
        "reconcile": {"cattlemax_active": status.count("Active"),
                      "counted_at_pull": counts[-1]["Total"],
                      "active_not_placed": sum(1 for r in pres if r["status"] == "Active" and not r["placed"]),
                      "active_entry_after_pull": sum(1 for r in pres if r["status"] == "Active" and r["placed"]
                                                     and r["entry_date"] > cfg.pull_date),
                      "sold_dead_after_pull": sum(1 for r in pres if r["status"] != "Active" and r["placed"]
                                                  and r["entry_date"] <= cfg.pull_date
                                                  and r["exit_date"] is not None and r["exit_date"] > cfg.pull_date)},
        "method": [
            "Present on a date: entered on or before it (purchase date if bought, birth date if born here) "
            "and not yet sold or dead. Reference (pedigree-only) animals are never counted.",
            "Bought with no purchase date: counted from the animal's first recorded breeding (as cow or "
            "bull) or first calving, whichever comes first (rule approved by LVR, 2026-12-22). It is not "
            f"counted before that date. Animals entered this way: "
            f"{sum(1 for r in pres if (r['entry_source'] or '').endswith('(no purchase_date)'))}.",
            "Exit dates: sale date, or the sale ticket's date when the animal has no sale date; death date. "
            "Nothing is estimated - an animal with no recorded date is left out and listed below.",
            f"Counts start {first.isoformat()}, the month of the first recorded sale or death in this export. "
            "Before that the export holds no departures, so a head count would include animals that had already left.",
            "Stages run between the cut points birth, weaning, 1 year of age, first breeding and first calving "
            "(picture: reference/stage_timeline.svg in the repository). A breeding, calving or use as a sire "
            "before 1 year moves the animal straight to that stage. With no weaning date recorded, a calf is "
            "a nursing calf until 1 year of age - no weaning date is ever filled in; the table counts them.",
            "Sold and died are counted by the stage the animal was in when it left.",
        ],
    }
    tpl = (cfg.root / "reports" / "templates" / "herd_inventory.html").read_text(encoding="utf-8")
    payload = json.dumps(data).replace("</", "<\\/")
    if "/*__DATA__*/null" not in tpl:
        raise RuntimeError("template has no /*__DATA__*/ placeholder")
    out_dir = cfg.root / "reports"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"herd_inventory_{cfg.account}_{cfg.pull_date.isoformat()}.html"
    out.write_text(tpl.replace("/*__DATA__*/null", payload), encoding="utf-8")
    print("WROTE", out)
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m cattlemax.report")
    ap.add_argument("pull", nargs="?")
    ap.add_argument("--silver")
    a = ap.parse_args(argv)
    try:
        cfg = cm_config(pull=a.pull, silver=a.silver)
    except PullRequired as e:
        print(e, file=sys.stderr)
        return 1
    cm_announce(cfg)
    herd_inventory(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
