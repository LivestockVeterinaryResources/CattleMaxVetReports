"""Environment check: is EVERYTHING this repo needs installed, before any data
is touched?

The setup-herd skill runs this first so the user gets one install phase, then
data setup, then reports - never a data step that stops halfway for another
install (LVR 2026-12-21).

Uses only the standard library, so it runs before anything else is installed.

    python -m cattlemax.check_install          exit 0 = ready, 1 = something missing
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

MIN_PY = (3, 11)

# (what, needed for, check, how to install on Windows)
PACKAGES = [("numpy", "all builds"), ("pandas", "all builds"), ("pyarrow", "all builds"),
            ("matplotlib", "the setup approval graphic")]


def checks() -> list[tuple[str, str, bool, str]]:
    out = []
    out.append(("uv", "installing Python + packages at pinned versions",
                shutil.which("uv") is not None,
                "winget install --id=astral-sh.uv -e"))
    out.append((f"Python >= {MIN_PY[0]}.{MIN_PY[1]}", "running the engine",
                sys.version_info[:2] >= MIN_PY,
                "uv python install"))
    for pkg, why in PACKAGES:
        out.append((pkg, why, importlib.util.find_spec(pkg) is not None,
                    "uv sync --extra plot"))
    # Quarto is not needed: reports are self-contained HTML written by Python (2026-12-22)
    return out


def data_present(root: Path) -> bool:
    d = root / "data"
    return d.is_dir() and any(p.is_dir() and p.name[-12:].isdigit() and "_" in p.name
                              for p in d.iterdir())


def main() -> int:
    rows = checks()
    w = max(len(r[0]) for r in rows)
    print("CattleMax Explorer - environment check\n")
    for name, why, ok, _ in rows:
        print(f"  {'OK     ' if ok else 'MISSING'}  {name:<{w}}  ({why})")
    missing = [r for r in rows if not r[2]]
    root = Path(__file__).resolve().parent.parent
    has_data = data_present(root)
    print(f"\n  {'OK     ' if has_data else 'MISSING'}  a CattleMax export folder in {root / 'data'}")
    if has_data:
        from .config import cm_pulls, list_pulls       # standard library only
        print("\n" + list_pulls(cm_pulls(root), root))
    zips = sorted(p.name for p in (root / "data").glob("*.zip")) if (root / "data").is_dir() else []
    if zips:
        print("\n  NOTE     zip file(s) in data/ are not read - unzip each into its own folder:",
              ", ".join(zips))
    if missing:
        print("\nInstall, in this order, then re-run this check:")
        seen = []
        for _, _, _, cmd in missing:
            if cmd not in seen:
                seen.append(cmd)
                print("   ", cmd)
        return 1
    if not has_data:
        print("\nSoftware is ready. Drop the CattleMax export folder "
              "({accountid}_{name}_{YYYYMMDDHHMM}) into data/ and re-run.")
        return 1
    print("\nREADY: everything is installed and an export is present.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
