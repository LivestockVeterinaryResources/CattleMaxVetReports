## ---------------------------------------------------------------
## cow_lactations : ONE ROW PER LACTATION (calving), per cow.
##
## Foundation: animals.parquet (wrangle_animals.R). Also reads breedings.csv
## for ET recipient roles. Every rule here is LVR's, 2026-08-16 — see the
## memory note "lactation-and-et-modeling" and CLAUDE.md rules 7/12/13.
##
##   - A lactation = a calving event, keyed to the COW. The calf is optional and
##     never a gate (a Reference/missing calf never removes the lactation).
##   - Membership: keep a calving where the DAM is in-herd OR the CALF is in-herd.
##     Only both-Reference calvings (pedigree subtrees) are excluded.
##   - Credit the lactation to dam_animal_id (the carrier, per CattleMax's own
##     convention: Dam = the cow shown on cow-calf reports; genetic dam = donor).
##   - Donor's ET-genetic calf (dam == genetic/real dam, conception ET) is NOT
##     the dam's lactation — she didn't carry it. Excluded to the ledger.
##   - Twins: same dam within twin_window_days (=1) collapse to one lactation.
##   - Season: cut points DERIVED from this herd's calving distribution (troughs),
##     never hard-coded months. A calving after the winter trough rolls into the
##     next Spring so a season never splits across the calendar year.
##   - dam_role: "recipient" if an ET breeding on her lines up with this calving,
##     else "natural". Role is per-lactation, not a permanent brand.
##
##   source("R/build_cow_lactations.R")
## ---------------------------------------------------------------

suppressPackageStartupMessages({library(tidyverse); library(lubridate); library(arrow)})
source(file.path("R", "config.R"))
source(file.path(cm_root(), "R", "common.R"))
source(file.path(cm_root(), "R", "exclusions.R"))
cfg <- cm_config(); cm_announce(cfg)

TWIN_WINDOW  <- cfg$twin_window_days          # 1 day (validated)
RECIP_WINDOW <- 20                            # days: ET est-calving vs actual birth
ARTIFACT     <- as.Date("2024-12-01")         # 80 calvings on a placeholder date
SEASON_YEARS <- 2021:2025                     # full recent years used to derive the cuts

## ---- 1. foundation + breedings -------------------------------------------
animals <- as_tibble(cm_read_silver(cfg, "animals")) %>%
  mutate(birth_date = as.Date(birth_date), last_calving_date = as.Date(last_calving_date))
br <- as_tibble(cm_read(cfg, "breedings.csv")) %>%
  mutate(estimated_calving_date = ymd(estimated_calving_date))

attr_of <- function(ids, col) animals[[col]][match(ids, animals$id)]
in_herd <- function(st) st %in% c("Active", "Dead", "Sold")

## ---- 2. every calf-birth linked to a dam = a candidate calving -----------
cand <- animals %>%
  filter(!is.na(dam_animal_id), !is.na(birth_date)) %>%
  transmute(cow_id = dam_animal_id, calf_id = id, calf_sex = sex,
            calf_status = status, calving_date = birth_date, conception_method,
            real_dam = real_dam_animal_id, genetic_dam = genetic_dam_animal_id) %>%
  mutate(dam_status = attr_of(cow_id, "status"),
         dam_ref  = !in_herd(dam_status),          # dam not in active/sold/dead
         calf_ref = calf_status == "Reference")

## ---- 3. remove donor-genetic calvings (not the dam's lactation) ----------
cand <- cand %>%
  mutate(donor_genetic = conception_method %in% "ET" &   # %in%: NA conception -> FALSE, not NA
           ((!is.na(real_dam)    & cow_id == real_dam) |
            (!is.na(genetic_dam) & cow_id == genetic_dam)))
n_donor_genetic <- sum(cand$donor_genetic)
cand <- filter(cand, !donor_genetic)

## ---- 4. membership: dam in-herd OR calf in-herd (drop both-Reference) -----
n_both_ref <- sum(cand$dam_ref & cand$calf_ref)
cand <- filter(cand, !(dam_ref & calf_ref))

## ---- 5. recipient role: an ET breeding on her ~283d before this calving --
et <- br %>% filter(breeding_method == "ET", !is.na(animal_id), !is.na(estimated_calving_date)) %>%
  select(cow_id = animal_id, ecd = estimated_calving_date)
recip <- cand %>% distinct(calf_id, cow_id, calving_date) %>%
  left_join(et, by = "cow_id", relationship = "many-to-many") %>%
  group_by(calf_id) %>%
  summarise(is_recipient = any(abs(as.numeric(calving_date - ecd)) <= RECIP_WINDOW),
            .groups = "drop") %>%
  mutate(is_recipient = replace_na(is_recipient, FALSE))
cand <- left_join(cand, recip, by = "calf_id")

## ---- 6. derive the season cut points from the calving distribution -------
## two troughs in the circular day-of-year density; artifact + partial yrs out.
derive_cuts <- function(dts) {
  doy <- yday(dts[!is.na(dts) & dts != ARTIFACT & year(dts) %in% SEASON_YEARS])
  dens <- tibble(doy = 1:366) %>%
    left_join(count(tibble(doy = doy), doy), by = "doy") %>%
    mutate(n = replace_na(n, 0))
  w <- 10
  dens$smooth <- vapply(dens$doy, function(d)
    sum(dens$n[((d - 1 + (-w:w)) %% 366) + 1]), numeric(1))
  t1  <- dens$doy[which.min(dens$smooth)]                         # deepest (summer)
  far <- filter(dens, pmin(abs(doy - t1), 366 - abs(doy - t1)) >= 120)
  sort(c(t1, far$doy[which.min(far$smooth)]))                     # + winter trough
}
cuts <- derive_cuts(cand$calving_date); lo <- cuts[1]; hi <- cuts[2]
cat(sprintf("derived season cuts (day-of-year): %d (%s) and %d (%s)\n\n",
    lo, format(as.Date(lo - 1, "2024-01-01"), "%b %d"),
    hi, format(as.Date(hi - 1, "2024-01-01"), "%b %d")))
season_of      <- function(d) if_else(yday(d) > lo & yday(d) <= hi, "Fall", "Spring")
season_year_of <- function(d) as.integer(case_when(
  season_of(d) == "Fall"                     ~ year(d),
  season_of(d) == "Spring" & yday(d) > hi     ~ year(d) + 1,   # late-Dec -> next Spring
  TRUE                                        ~ year(d)))

## ---- 7. collapse twins (same dam <= TWIN_WINDOW days) into one lactation --
lact <- cand %>%
  arrange(cow_id, calving_date) %>%
  group_by(cow_id) %>%
  mutate(new_lact = is.na(lag(calving_date)) |
                    as.numeric(calving_date - lag(calving_date)) > TWIN_WINDOW,
         lactation_id = str_c(cow_id, "_", cumsum(new_lact))) %>%
  ungroup()

cows <- lact %>%
  group_by(lactation_id, cow_id) %>%
  summarise(calving_date = min(calving_date),
            n_calves = n(),
            calf_ids = paste(calf_id, collapse = ";"),
            calf_sexes = paste(sort(unique(calf_sex)), collapse = ";"),
            conception_method = {v <- sort(unique(na.omit(conception_method)))
                                 if (length(v)) paste(v, collapse = ";") else NA_character_},
            is_recipient = any(is_recipient),
            all_calf_reference = all(calf_ref),
            .groups = "drop")

## ---- 8. cow attributes, season, role, parity, interval, flags ------------
cows <- cows %>%
  mutate(cow_name    = attr_of(cow_id, "name"),
         cow_ear_tag = attr_of(cow_id, "ear_tag"),
         cow_status  = attr_of(cow_id, "status"),
         cow_sex     = attr_of(cow_id, "sex"),
         season      = season_of(calving_date),
         season_year = season_year_of(calving_date),
         dam_role    = if_else(is_recipient, "recipient", "natural"),
         calving_source = "calf_record",
         flag_dam_reference = !in_herd(cow_status),  # the 547: attributed, not actively raised
         flag_bad_date      = calving_date == ARTIFACT,
         flag_calf_reference_only = all_calf_reference)

## ---- 9. calf-optional reconciliation: a calving from last_calving_date ----
## with no matching calf record at all (honours "a calf need not exist").
## Match last_calving_date against EVERY raw calf birth for that cow (any status,
## pre-filter), within a modest tolerance. Only a last_calving_date that lines up
## with NO calf record at all is a genuine calf-less calving. Matching the raw
## births (not the filtered/deduped lactations) avoids re-adding a calving whose
## calf we excluded, and avoids a 1-day rollup jitter creating a false duplicate.
LCD_TOL <- 14
lcd <- animals %>% filter(in_herd(status), !is.na(last_calving_date)) %>%
  select(cow_id = id, lcd = last_calving_date)
raw_births <- animals %>% filter(!is.na(dam_animal_id), !is.na(birth_date)) %>%
  select(cow_id = dam_animal_id, cbd = birth_date)
missing_calvings <- lcd %>%
  left_join(raw_births, by = "cow_id", relationship = "many-to-many") %>%
  group_by(cow_id, lcd) %>%
  summarise(matched = any(abs(as.numeric(lcd - cbd)) <= LCD_TOL), .groups = "drop") %>%
  filter(!matched | is.na(matched))
cat("calvings from last_calving_date with NO calf record:", nrow(missing_calvings), "\n")
if (nrow(missing_calvings)) {
  add <- missing_calvings %>% transmute(
    lactation_id = str_c(cow_id, "_lcd"), cow_id, calving_date = lcd,
    n_calves = 0L, calf_ids = NA_character_, calf_sexes = NA_character_,
    conception_method = NA_character_, is_recipient = FALSE, all_calf_reference = FALSE,
    cow_name = attr_of(cow_id, "name"), cow_ear_tag = attr_of(cow_id, "ear_tag"),
    cow_status = attr_of(cow_id, "status"), cow_sex = attr_of(cow_id, "sex"),
    season = season_of(lcd), season_year = season_year_of(lcd),
    dam_role = "natural", calving_source = "last_calving_date",
    flag_dam_reference = !in_herd(attr_of(cow_id, "status")),
    flag_bad_date = lcd == ARTIFACT, flag_calf_reference_only = FALSE)
  cows <- bind_rows(cows, add)
}

## ---- 9b. parity, calving interval, and the season-shift flag -------------
## Computed over ALL lactations (incl. any reconciled ones), per cow, in order.
## flag_season_shift = this calving falls in a different season than her previous
## one — the spring-cow-came-up-open-and-moved-to-fall case, i.e. a long interval.
## flag_short_interval = two consecutive lactations closer than a gestation — a cow
## cannot calve again inside ~283 days, so these are the same-dam batch/cluster data
## issues (Pattern C in the review), NOT two real calvings. Twins are already merged.
cows <- cows %>% arrange(cow_id, calving_date) %>% group_by(cow_id) %>%
  mutate(parity = row_number(),
         calving_interval_days = as.numeric(lead(calving_date) - calving_date),
         interval_since_prev = as.numeric(calving_date - lag(calving_date)),
         prev_season = lag(season),
         flag_season_shift  = !is.na(prev_season) & prev_season != season,
         flag_short_interval = !is.na(interval_since_prev) &
                               interval_since_prev < cfg$gestation_days) %>%
  ungroup()

cows <- cows %>% select(lactation_id, cow_id, cow_name, cow_ear_tag, cow_status, cow_sex,
  calving_date, parity, season, season_year, n_calves, calf_ids, calf_sexes,
  conception_method, dam_role, calving_source, calving_interval_days,
  prev_season, flag_season_shift, flag_short_interval,
  flag_dam_reference, flag_bad_date, flag_calf_reference_only)

## ---- 10. write + ledger --------------------------------------------------
cm_write_silver(as.data.frame(cows), cfg, "cow_lactations")
excl_reset()
excl_add("cow_lactations.parquet",
         "donor's ET-genetic calf (dam == genetic dam) — carried by an unrecoverable recipient, not the donor's lactation",
         n_records = n_donor_genetic, n_animals = n_donor_genetic,
         detail = "conception_method == ET and dam_animal_id == real/genetic dam; the recipient that carried it is not linked to the calf",
         recoverable = FALSE)
excl_add("cow_lactations.parquet",
         "both dam and calf are Reference — pedigree subtree, never an in-herd calving",
         n_records = n_both_ref, n_animals = n_both_ref,
         detail = "pedigree back-fill ancestors; neither the cow nor the calf was present on the operation",
         recoverable = FALSE)
excl_write(cfg$silver)

## ---- 11. summary ---------------------------------------------------------
cat("\n=== cow_lactations:", nrow(cows), "lactations,", n_distinct(cows$cow_id), "cows ===\n")
cat("\nby season x season_year (2020+):\n")
cows %>% filter(season_year >= 2020) %>% count(season_year, season) %>%
  pivot_wider(names_from = season, values_from = n, values_fill = 0) %>% as.data.frame() %>% print(row.names = FALSE)
cat("\ndam_role:\n"); print(count(cows, dam_role))
cat("\nflags:\n")
cows %>% summarise(dam_reference = sum(flag_dam_reference),
                   bad_date = sum(flag_bad_date),
                   calf_reference_only = sum(flag_calf_reference_only),
                   season_shift = sum(flag_season_shift),
                   short_interval = sum(flag_short_interval),
                   recipient = sum(dam_role == "recipient"),
                   twins_plus = sum(n_calves > 1)) %>% print()
cat("\nmedian interval (days) leading INTO a lactation, shift vs same-season:\n")
cows %>% group_by(cow_id) %>%
  mutate(interval_since_prev = as.numeric(calving_date - lag(calving_date))) %>%
  ungroup() %>% filter(!is.na(interval_since_prev)) %>%
  group_by(season_shift = flag_season_shift) %>%
  summarise(n = n(), median_interval = median(interval_since_prev), .groups = "drop") %>%
  print()
cat("\nparity distribution:\n"); print(summary(cows$parity))
cat("\ncalving interval (days) among cows with >=2 lactations:\n")
print(summary(cows$calving_interval_days))
