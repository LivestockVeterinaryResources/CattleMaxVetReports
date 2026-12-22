"""Build the foundation silver tables for one herd, in dependency order.

    python -m cattlemax.pipeline <account id>         # that herd's newest pull
    python -m cattlemax.pipeline <pull-folder-name>   # a specific pull
    python -m cattlemax.pipeline                      # only if data/ holds one herd
    python -m cattlemax.pipeline --silver <dir>       # write somewhere else (parity runs)

Nothing here knows a path, a herd name or a pull date: they come from
cattlemax.config, so a second herd is an argument rather than an edit.

Covers the clean-restart foundation only. The rest of R/run_pipeline.R
(cows, bulls, treatments, ...) is not yet ported.
"""
from __future__ import annotations

import argparse
import sys
import time

from . import (build_calves, build_calving_seasons, build_cow_lactations,
               build_animal_phases, build_heifers_sale_bulls, build_herd_presence, build_reference_animals,
               wrangle_animals)
from .build_calving_seasons import SeasonsNotApproved
from .check_data import SchemaChanged, check
from .config import PullRequired, cm_announce, cm_config

STEPS = [
    ("check_data", lambda cfg: check(cfg, "check")),       # has the export changed shape?
    ("wrangle_animals", wrangle_animals.build),            # typed mirror; everything reads it
    ("build_herd_presence", build_herd_presence.build),    # when each animal was in the herd
    ("build_animal_phases", build_animal_phases.build),    # nursing / weaned / adult intervals
    ("build_calving_seasons", None),                       # the APPROVED seasons, stored once
    ("build_calves", build_calves.build),                  # one row per herd animal
    ("build_heifers_sale_bulls", build_heifers_sale_bulls.build),  # one row per animal reaching weaning
    ("build_reference_animals", build_reference_animals.build),    # pedigree ancestors
    ("build_cow_lactations", build_cow_lactations.build),          # one row per calving
]


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m cattlemax.pipeline")
    ap.add_argument("pull", nargs="?")
    ap.add_argument("--silver")
    ap.add_argument("--allow-unapproved-seasons", action="store_true",
                    help="development only: build with seasons stamped approved = false")
    a = ap.parse_args(argv)
    try:
        cfg = cm_config(pull=a.pull, silver=a.silver)
    except PullRequired as e:
        print(e, file=sys.stderr)
        return 1

    print("=" * 78 + "\nCattleMax Explorer pipeline (Python foundation)\n" + "=" * 78)
    cm_announce(cfg)
    t0 = time.time()
    for i, (name, fn) in enumerate(STEPS, 1):
        print("\n" + "-" * 78 + f"\nSTEP {i}/{len(STEPS)}: {name}\n" + "-" * 78)
        t1 = time.time()
        try:
            if name == "build_calving_seasons":
                build_calving_seasons.build(cfg, allow_unapproved=a.allow_unapproved_seasons)
            else:
                fn(cfg)
        except SchemaChanged as e:
            print(e, file=sys.stderr)
            return 1
        except SeasonsNotApproved as e:
            print("\nSTOP:", e, file=sys.stderr)
            return 1
        print(f"\n[{name} finished in {time.time() - t1:.1f} s]")
    print("\n" + "=" * 78 + f"\npipeline complete in {time.time() - t0:.1f} s")
    print(f"silver tables in {cfg.silver}:")
    for f in sorted(cfg.silver.glob("*.parquet")):
        print(f"  {f.name:<28} {f.stat().st_size / 1024:6.0f} KB")
    print(f"\nExclusions ledger: {cfg.silver / 'exclusions.parquet'}\nNothing is dropped without a row in it.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
