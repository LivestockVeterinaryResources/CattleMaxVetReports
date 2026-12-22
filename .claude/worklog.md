# Worklog

Newest first. Absolute dates. The *why* matters more than the *what* — the reasoning
is the expensive part to reconstruct.

---

## 2026-12-22 — One stage model replaces phases and age/sex classes

**Why.** Two parallel groupings (age/sex classes in the report, Calf/Growing/Cow/Breeding phases)
disagreed — steers 12 mo+ were "Other" in one and "Growing" in the other, and missing weaning dates
kept yearlings in Calf until a 2-year cap. LVR: "lets simplify. there are natural cut points:
birth, weaning, 1 yr of age, 1st breeding."

**Done**
- Stages: nursing, weaned, growing, bred heifer, cow, breeding bull (+ unknown for purchased with no
  birth date). 1 year is always a cut, so the 2-year cap is gone. Bred heifer is its own stage, which
  settles the "bred heifers growing or cow?" question — reports can group either way.
- The report shows stages (classes and Baby calves removed); sold/died by stage at exit.
- Approved picture saved as `reference/stage_timeline.svg`; CLAUDE.md says to show it.

**Note** Every nursing calf on a pull date has no weaning date in both herds checked — for young
calves that can mean "not weaned yet" as well as "not recorded".

---

## 2026-12-22 — herd_presence, animal_phases, first standard report

**Why.** LVR wants a first standard report to iterate on (head counts by class over time, sold,
died; chart with hover + table each) and phases countable on any date with events reportable by
day of phase.

**Done**
- `herd_presence`: entry = purchase or birth date; exit = sale date / sale-ticket date / death
  date. Recorded dates only (the R build's last-activity and created_at estimates were never
  approved). Unplaceable animals kept with `placed = false` and ledgered. 5 purchases dated before
  birth: counted from birth, `flag_purchase_before_birth`, purchase date kept.
- `animal_phases` + `metrics/phases.py`: briefly nursing / weaned / adult, then back to the
  PLAN.md names Calf / Growing / Cow / Breeding (LVR: "the names were more intuitive"). A bred
  heifer stays Growing until she calves - flagged to revisit; `bred_heifers="cow"` gives the
  other reading. Uses the 2026-08-16 calf-phase rule; the 2-year cap is labelled as such,
  never presented as a weaning date. Phase totals == presence totals on all 84 month-ends.
- `metrics/inventory.py` + `python -m cattlemax.report` → self-contained HTML (no Quarto, so no
  extra install for users).

**Open**
- Schema guard stops on exports missing columns in files we don't read (3 of 5 local herds) —
  blocks handing the tool to another tester.
- Animals born and died the same day have no phase day (77, ledgered); they are in died-per-month.

---

## 2026-12-21 — Calving seasons stored once; approval enforced

**Why.** LVR, reviewing the data-flow diagram: "Where are the calving seasons stored?" They
weren't. `calves` and `cow_lactations` each recomputed them in memory, and the setup runner's
approval file was never read, so a table could be built on seasons nobody approved.

**Done**
- New pipeline step `build_calving_seasons` (after `wrangle_animals`) → `calving_seasons` silver
  table: one row per season window (`window_start_excl`, `window_end_incl`, season, off-season
  flag, first/last birth, n, fold order, horizon, pull date, approval stamp).
- It **stops** unless `calving_seasons_approval_meta.csv` says APPROVED for this pull and the
  recomputed seasons equal the approved ones. `--allow-unapproved-seasons` (dev only) builds it
  stamped `approved = false`.
- `calves` and `cow_lactations` read the stored windows (`load_windows`) instead of recomputing.
- Setup runner outputs renamed `calving_seasons_approval*` (the bare name is now the silver
  table); new `python -m cattlemax.calving_seasons approve <out_dir> --by <name>`.
- Checked: all tables and the ledger identical to the previous commit on h1–h4; refuses with no
  approval and with altered seasons.

---

## 2026-12-21 — Python port of the foundation; setup skill installs up front

**Done**

- `cattlemax/` package mirrors the clean-restart R scripts one-to-one: `config`, `io`,
  `exclusions`, `check_data`, `wrangle_animals`, `birth_cohorts`, `build_calves`,
  `build_heifers_sale_bulls`, `build_reference_animals`, `calving_seasons`, `pipeline`.
  `pyproject.toml` declares the dependencies (matplotlib as the `plot` extra).
- `tools/parity_check.py`: cell-for-cell R-vs-Python gate (columns, order, Arrow types,
  missing positions, bit-equal floats, ledger content).
- **Parity on five local herds:** all tables identical on every herd that builds; the season
  runner identical on all five; the schema guard and spec gate refuse the same exports in both.
- Retired `R/build_calves.R`, `R/build_heifers_sale_bulls.R`, `R/build_reference_animals.R`,
  `R/calving_seasons.R`, `R/birth_cohorts.R`.
- `cattlemax/check_install.py` + setup skill restructured: **install → data setup → reports**.

**Why**

Python was already the locked engine language (PLAN.md, 2026-08-13); porting before more is built
on R is cheaper than after. Clients then install only `uv`, which fetches Python and pinned
packages. LVR wants setup to be one install phase, then data, then reports — never a data step
that stops for an install.

**Gotchas (each checked against R, case by case)**

- pandas' CSV defaults break golden rule 5 in five ways (now in CLAUDE.md rule 5). Never
  `pd.read_csv` export data; use `cattlemax.io.read_export_csv`.
- readr trims spaces/tabs around every field; every herd has such fields (32–486).
- `float()` accepts `"1_000"`; R's `as.numeric` doesn't — use `cattlemax.io.to_number`.
- The cohort smoother must add the 5 weeks in R's exact order (`stats::filter`), or a tie in
  the deepest-week choice can move a cut.
- **Accepted difference:** readr strips a leading `\r` from a field; Python keeps the source
  bytes (LVR 2026-12-21: keep Python's). 4 free-text comment cells across 3 herds. The parity
  tool accepts exactly that, narrowly, and prints it.
- Other accounts' exports differ in shape (missing EPD/genomic/management-code columns; one
  older pull lacks 5 `animals.csv` columns) — both languages stop; handling is undecided.
- `R/wrangle_animals.R` sourced the same pipeline functions, and `R/build_cow_lactations.R`
  sources it — keep until the Cows table is redesigned.

---

## 2026-12-21 — `setup-herd` skill + standalone calving-season runner

**Done**

- **New skill `.claude/skills/setup-herd/`** — the first-run process for a NEW herd:
  identify pull → schema check → build the typed mirror → **detect & approve calving
  seasons** → reference/purchased split → exclusions review. Each judgment step stops for
  the user.
- **`R/calving_seasons.R`** — the deterministic runner behind the season step. Wraps
  `cm_birth_cohorts` (unchanged detection), decides home-raised eligibility, and writes the
  **approval artifact**: `calving_seasons.csv` (+ `_meta.csv`), `calving_seasons.png`
  (weekly births with onset lines), and `calving_seasons_flags.csv`. Marked
  `approved = PENDING` until the user signs off.
- **Future-dated births handled** (`R/birth_cohorts.R`): `birth_date > pull_date` → new
  status `future_dated`, held out of detection, NA cohort, surfaced in the flags file.
  Never corrected or imputed.
- **Small-season review**: cohorts with `n < review_min_n` (default 40) are flagged
  `flag_small` and listed for the user. **Not** a filter and **not** a detection threshold.
- Tested across five local herds of different size and shape (one single-season, several
  two-season; smallest ~670 home-raised calves, largest ~11k). No manufactured cuts; a
  single-season herd correctly got no second season.

**Why**

Season definition is the foundation every rate stands on, and the cut points are a per-herd
judgment — the method is distribution-driven with **no absolute count** (an absolute
per-week threshold fails on a small herd, and a herd's own weekly peaks grow ~10× over the
years). So it cannot be baked in silently; it must be shown and approved on every new farm.
A skill is the right home for the *validation* (conversational, judgment-based); a script is
the right home for the *arithmetic* (deterministic, testable) — the two-layer split is
golden rule 2.

**No hard minimum** to count as a season (would discard real small seasons and bake in a
made-up parameter — golden rules 11/14). 40 is a *review* number the user named: surface,
ask, never auto-drop. Likewise future dates: a birth after the pull cannot have happened,
so it is held out, but the real value is a data-entry slip the user must adjudicate — a
plausible correct date may sit in a neighbouring column, but imputing it is forbidden
(golden rule 13). One herd's export carried a calf whose birth date was ~36 years in the
future; the runner flags the animal rather than guessing.

**Public-repo discipline (this repo is going public).** The repo ships the **method**; the
**answer** never. The approved season definition and its graphic are derived from real
calving dates and counts, so they are **generated, gitignored artifacts**
(`data/silver-data/`), not committed. Herd-agnostic config only in tracked files — no
counts, no dates, no farm names. Watch for real-herd files landing in tracked paths:
`reports/calf_birth_dates.html` is currently loose and unignored and must be moved out or
ignored before the repo is published.

**Gotchas**

- `review_min_n = 40` is a **review** constant (LVR, 2026-12-21), documented at its
  definition in `calving_seasons.R`. It is not a biological parameter and does not belong in
  `config.R`'s NOT-YET-VALIDATED constants.
- Rscript teardown can segfault on exit under some stderr redirections; write results to a
  file rather than relying on piped stdout when it matters.

---

## 2026-08-15 — Stop the pipeline inventing data; collapse the guards into one check

**Done**

- **Golden rule 13, never invent a value** (CLAUDE.md). Enforced by `R/check_data.R`, which
  classifies every silver column as *sourced / derived / invented* against
  `reference/columns.csv` and fails the build on anything unclassified or unapproved.
  389 columns classified: 73 sourced, 314 derived, 2 invented, 0 unresolved.
- **`R/check_data.R` replaced three scripts and two config files** — `check_schema.R`,
  `test_no_invention.R`, `audit_columns.R`, `approved_inventions.csv`,
  `column_classification.csv`. They were three reports asking one question.
  It runs twice: step 1 (schema only, before anything is built) and last (full check).
- **Counts stripped from the reference configs.** They are configuration and must be true
  for any herd; one herd's row counts would be wrong for the next client and stale for
  this one. Counts are computed and printed live by the check instead.
- **Every CSV read as character, via readr.** `cm_read` now uses
  `cols(.default = col_character())` and treats **only `""`** as missing.
- **Schema baseline** (`reference/cattlemax_schema.json`) — file and column names only,
  59 files / 1,252 columns. A lost column only fails the build if the code reads it,
  detected by scraping `$column` references out of `R/*.R`.
- **`cows.parquet` → `cow_lactations.parquet`** — the name now says what a row is.
- **Source map** (`R/export_source_map.R` + `reports/templates/source_map.html`) — all 59
  export files, 47 joins confirmed by matching values, every column's fill rate.
- **Data-flow doc rebuilt** — 12 stages, 22 decisions, generated layout.
- **Cow scorecard** — calf survival to transition (sold / calved / used as a sire).

**Why**

LVR caught the pipeline inventing weaning dates for 665 animals, including calves that
died on their birth date recorded as weaned seven months later:
*"you are not allowed to make things up like this. We don't ever make up data unless we
have discussed it and I specifically approved it."*

A fabricated value is worse than a missing one — missing is visible, invented is
indistinguishable from real once downstream and silently becomes a denominator. This is a
veterinary decision tool; a made-up date can become a cull call.

Two hand-audits missed things, which is why the check is code and not a convention:
- a keyword scan (EST/ASSUMED) missed `first_calving-283d`, which manufactures a
  cow-season start by subtracting gestation and carries no marker word;
- a provenance-column scan missed **`inactivated_date`** — a column with no CattleMax
  equivalent at all, built from `last_activity` and named like a fact. LVR caught that too.

On the reader: LVR asked for all-character reads and was right that values were being
lost. `na.strings` included the text `"NA"`, so a sale ticket whose invoice is literally
`NA` was read as missing. Type inference would have destroyed 38 identifier values in
`animals.csv` alone.

**Gotchas**

- **`R/check_data.R` currently FAILS the build**, by design: `inactivated_date` (animals
  308, bulls 88) is invented and unapproved. That is the correct state — it must be
  removed or approved, not silenced.
- **2,220 manufactured values** remain inside otherwise-real columns, all declared by a
  provenance column: weaning_date (783), entry_date (373), exit_date (372),
  season_start (434). LVR approved the *fix* for the two weaning rules (no date; end the
  phase honestly with NA) — **not yet implemented**.
- **R parses a bare `else` on a new line at top level as an error.** This has bitten the
  repo three times. Always brace multi-line `if/else`.
- `run_pipeline.R` *sources* each step, so it cannot pass command-line arguments — the
  first `check_data.R` pass gets its mode from a `CHECK_MODE` global, and the file guards
  its post-build half rather than calling `quit()`, which would end the whole pipeline.
- Reading a parquet with arrow memory-maps it, and Windows then refuses to overwrite the
  file — the exclusions ledger accumulates via its CSV twin for this reason.

**Verified, not assumed**

- readr vs the old reader: identical rows and columns on all 59 files, one cell rescued.
- `arrow::read_csv_arrow` independently agrees on the row count for every file, so the
  embedded newlines in `pregnancy_checks` (861 lines more than records), `events` (255)
  and `animal_notes` (186) are genuinely handled.
- Both `check_data.R` modes run; the full pipeline reached step 12 before the rewrite.

**Decided with LVR, not yet built**

- **Four phase tables from animals**: `calves` (birth→weaning), `growing` (weaning→sold/
  calved/sire), `cow_lactations` (one row per lactation), `herd_bulls` (one row per
  breeding season). `phase_risk` becomes a derived union; `calf_fates` is folded into
  `calves`. AI and outside sires stay a pedigree reference, not Herd Bulls (only 37 of 102
  sires are owned animals).
- **Season start** = previous calving, else exposure to a sire. Checked: of the 434 seasons
  currently on `first_calving-283d`, 427 cows have a breeding record but **none before that
  calving**, so all 434 become NA.
- **Exit**: CattleMax gives `status = Sold/Dead` and no date for those 308 — `sale_date` 0,
  `death_date` 0, none in `sale_tickets`. The honest answer is exit_date NA.
- **Weaning weight ranking** (not started): BIF 205-day, contemporary group =
  year × season × sex, missing birth weight → group mean (flagged), "light calf" = >3 SD
  below the group mean, "under-performing" = bottom 25%, both tunable at the top of the
  document, rolled to the dam as a milk signal. CattleMax's own `adjusted_weight` was
  reverse-engineered and **is** BIF with age-of-dam adjustment (+60/+54 at dam age 2,
  +40/+36 at 3, +20/+18 at 4, 0 at 5–10); our independent calculation agrees within 1 lb
  on 96% of 517 mature-dam rows.

**Next:** see `## Next session` at the top of this file.

---

## Next session

Rebuild `animals.parquet` from a clean all-character read, standardising types by a
declared spec. Agreed with LVR:

- Type spec lives in **`reference/animals_column_types.csv`** — one row per column
  (name, type, note), editable without touching code; the build fails if an export column
  is missing from the spec.
- A value that fails to convert **keeps its raw text in a companion column and is flagged**
  (`birth_date`, `birth_date_raw`, `flag_birth_date_unparsed`). Nothing is lost.
- Sentinels are **flagged, never fixed**: 955 birth dates on Jan 1, 6,464 zero yearling
  weights, 1,371 zero weaning weights, 904 zero birth weights, 39 birth dates before 1950,
  1 death date after the pull. Keep the value, add the flag, let each metric decide.
- Stop there. No presence logic, no phases, no weaning rules — those are a separate layer.

Profiled from the raw character read of `animals.csv` (17,052 × 103): all 19 date and
timestamp columns parse 100% clean via `substr(1,10)` — never timezone-shift, it could move
a calving across midnight. The only numeric parse failures are `reg_num`, `electronic_id`
and `other_id`, which are **identifiers** and must stay character.
