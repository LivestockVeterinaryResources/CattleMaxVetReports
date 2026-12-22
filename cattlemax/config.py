"""Configuration and path resolution (port of R/config.R).

Nothing downstream may hard-code a path, a pull date or a herd name.
Everything comes from here, so a second herd is a different argument rather
than an edit.

    from cattlemax.config import cm_config
    cfg = cm_config("12345")                # a herd's account id -> its newest pull
    cfg = cm_config("<accountid>_<name>_<YYYYMMDDHHMM>")   # one specific pull
    cfg = cm_config()                       # only when data/ holds exactly one herd

MULTIPLE HERDS (LVR 2026-12-22): data/ holds any number of export folders,
one per pull, for any number of herds. Each pull's tables, season approval
and ledger live in their own folder, data/silver-data/<pull>/, so herds never
overwrite each other. With more than one herd in data/ and none named, this
REFUSES and lists them (golden rule 3) rather than guessing.

Override the root with the CATTLEMAX_ROOT environment variable.

The unvalidated biological constants in R/config.R (gestation_days,
wean_fallback_days, ...) are deliberately NOT ported: nothing in the
foundation uses them, and an unapproved constant is an invention with a config
file around it (CLAUDE.md rule 14). Port each one only when a module needs it
and LVR has approved it by name.
"""
from __future__ import annotations

import csv
import datetime as dt
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

PULL_RE = re.compile(r"^[0-9]+_.+_[0-9]{12}$")


def cm_root(start: str | os.PathLike | None = None) -> Path:
    env = os.environ.get("CATTLEMAX_ROOT", "")
    if env:
        p = Path(env)
        if not p.is_dir():
            raise FileNotFoundError(f"CATTLEMAX_ROOT is set but does not exist: {env}")
        return p.resolve()
    p = Path(start or os.getcwd()).resolve()
    for cand in [p, *p.parents]:
        if (cand / "PLAN.md").is_file() and (cand / "cattlemax").is_dir():
            return cand
    raise FileNotFoundError(
        f"Could not find the repo root from '{p}'. Run from inside the repo, or set CATTLEMAX_ROOT.")


def cm_pulls(root: Path) -> list[str]:
    d = root / "data"
    if not d.is_dir():
        raise FileNotFoundError(f"no data/ directory under {root}")
    f = [x.name for x in d.iterdir() if x.is_dir() and PULL_RE.match(x.name)]
    return sorted(f, key=lambda s: s[-12:])          # oldest -> newest


def cm_pull_date(pull: str) -> dt.date:
    """{accountid}_{name}_{YYYYMMDDHHMM} -> the pull's date (UTC, as R does)."""
    return dt.datetime.strptime(pull[-12:], "%Y%m%d%H%M").date()


def cm_pull_account(pull: str) -> str:
    return pull.split("_", 1)[0]


class PullRequired(Exception):
    pass


def resolve_pull(arg: str | None, allp: list[str], root: Path) -> str:
    """A pull folder name, a path to one, or an account id -> one pull."""
    if arg:
        name = Path(arg).name if ("/" in arg or "\\" in arg) else arg
        if name in allp:
            return name
        mine = [p for p in allp if cm_pull_account(p) == name]
        if mine:
            return mine[-1]                               # newest pull of that herd
        raise PullRequired(f"'{arg}' is not a pull folder or account id in data/.\n" + list_pulls(allp, root))
    if len({cm_pull_account(p) for p in allp}) == 1:
        return allp[-1]
    raise PullRequired("More than one herd is in data/ - name one (folder name or account id).\n"
                       + list_pulls(allp, root))


def list_pulls(allp: list[str], root: Path) -> str:
    lines = ["Pulls in data/:"]
    for p in allp:
        lines.append(f"  {p}   ({cm_herd(p, root)['display_name']}, account {cm_pull_account(p)}, "
                     f"pulled {cm_pull_date(p).isoformat()})")
    return "\n".join(lines)


def cm_herd(pull: str, root: Path) -> dict:
    """Herd registry lookup (config/herds.csv); unknown accounts fall back to the folder name."""
    acct = cm_pull_account(pull)
    m = re.match(r"^[0-9]+_(.+)_[0-9]{12}$", pull)
    fallback = {"account_id": acct,
                "display_name": (m.group(1) if m else pull).replace("_", " "),
                "brand_hex": "#3a3634", "brand_deep_hex": "#1d1d1d"}
    f = root / "config" / "herds.csv"
    if not f.is_file():
        return fallback
    with open(f, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):          # all character; an account id is never a number
            if row.get("account_id") == acct:
                return row
    return fallback


@dataclass
class Config:
    root: Path
    pull: str
    pull_dir: Path
    silver: Path
    derived: Path
    pull_date: dt.date
    account: str
    herd: str
    brand: str
    brand_deep: str
    all_pulls: list[str] = field(default_factory=list)


def cm_config(pull: str | None = None, root: str | os.PathLike | None = None,
              pull_date: dt.date | None = None, silver: str | os.PathLike | None = None) -> Config:
    root_p = cm_root() if root is None else Path(root).resolve()
    allp = cm_pulls(root_p)
    if not allp:
        raise FileNotFoundError(f"No CattleMax export folders found in {root_p / 'data'}. "
                                "Expected {accountid}_{name}_{YYYYMMDDHHMM}.")
    pull = resolve_pull(pull, allp, root_p)
    herd = cm_herd(pull, root_p)
    cfg = Config(
        root=root_p, pull=pull, pull_dir=root_p / "data" / pull,
        silver=Path(silver) if silver else root_p / "data" / "silver-data" / pull,
        derived=root_p / "data" / "derived",
        pull_date=pull_date or cm_pull_date(pull),
        account=cm_pull_account(pull), herd=herd["display_name"],
        brand=herd["brand_hex"], brand_deep=herd["brand_deep_hex"], all_pulls=allp)
    cfg.silver.mkdir(parents=True, exist_ok=True)
    cfg.derived.mkdir(parents=True, exist_ok=True)
    return cfg


def cm_announce(cfg: Config) -> None:
    print("herd      :", cfg.herd, f"(account {cfg.account} )")
    print("pull      :", cfg.pull)
    print("pull date :", cfg.pull_date.isoformat())
    print("root      :", cfg.root)
    print("tables    :", cfg.silver)
    print()
