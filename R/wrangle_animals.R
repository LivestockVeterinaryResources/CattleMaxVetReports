## ---------------------------------------------------------------
## animals.csv -> animals.parquet
##
## ONE JOB: turn the all-character read into declared types. Nothing else.
## No presence logic, no phases, no weaning rules, no joins to other files.
## Those are a separate layer, and mixing them in here is how the pipeline
## started inventing dates.
##
## The rules, all LVR's (2026-08-15):
##   - Every row is carried, including the 12,182 Reference animals.
##     Filtering is a downstream decision, not a property of the mirror.
##   - Every column is carried, including the 19 that are empty in this pull.
##   - Types convert; VALUES DO NOT CHANGE. CattleMax's 1900-01-01 birth-date
##     placeholder stays 1900-01-01. A zero weight stays zero. We do not
##     second-guess what the source holds - we wrangle downstream, where the
##     decision can be seen.
##   - An id is never a number. 32 columns stay character for this reason:
##     reg_num is 99.9% numeric, but the remainder are real values ("COMM",
##     "pending") and type inference would delete them.
##
## The type spec is reference/animals_column_types.csv - editable without
## touching this code. The build fails if the export and the spec disagree in
## either direction, so a CattleMax schema change cannot pass silently.
##
##   source("R/wrangle_animals.R")
## ---------------------------------------------------------------

suppressPackageStartupMessages({
  library(readr); library(dplyr); library(tibble)
})

## Run from the repo root, as run_pipeline.R does. config.R defines cm_root(),
## so it has to be found by a plain relative path before anything else works.
source(file.path("R", "config.R"))
.here <- function(...) file.path(cm_root(), ...)
source(.here("R", "common.R"))
source(.here("R", "exclusions.R"))

cfg <- cm_config()
cm_announce(cfg)

## ---- 1. the type spec ------------------------------------------------
spec <- read_csv(.here("reference", "animals_column_types.csv"),
                 col_types = cols(.default = col_character()),
                 na = c(""), progress = FALSE, show_col_types = FALSE)

valid <- c("id", "text", "code", "date", "datetime",
           "number", "integer", "boolean", "exclude")
bad <- setdiff(spec$type, valid)
if (length(bad))
  stop("unknown type(s) in animals_column_types.csv: ", paste(bad, collapse = ", "),
       "\nvalid: ", paste(valid, collapse = ", "))

## ---- 2. the raw read, every column character -------------------------
raw <- cm_read(cfg, "animals.csv")
cat("read animals.csv:", nrow(raw), "rows x", ncol(raw), "cols (all character)\n\n")

## ---- 3. the export and the spec must agree, both ways ----------------
missing_from_spec   <- setdiff(names(raw), spec$name)
missing_from_export <- setdiff(spec$name, names(raw))
if (length(missing_from_spec) || length(missing_from_export)) {
  stop("animals.csv and reference/animals_column_types.csv disagree.\n",
       if (length(missing_from_spec))
         paste0("  in the export, not in the spec: ",
                paste(missing_from_spec, collapse = ", "), "\n"),
       if (length(missing_from_export))
         paste0("  in the spec, not in the export: ",
                paste(missing_from_export, collapse = ", "), "\n"),
       "Add or remove the row in the spec - do not edit this script.")
}

## ---- 4. convert, one column at a time --------------------------------
## A value that was present as text but is NA after conversion is a FAILURE,
## not a missing value. We keep its raw text in <col>_raw and flag it, so a
## parse we did not anticipate can never masquerade as an empty field. The
## companion columns are created only where something actually failed -
## 103 empty _raw columns would be noise, not provenance.

## as.numeric is deliberately strict: "1,234" and "12 lb" become NA and get
## flagged. readr::parse_number would strip the junk and return a number,
## which is a silent fix.
.to_number <- function(x) suppressWarnings(as.numeric(x))

.to_integer <- function(x) {
  v <- suppressWarnings(as.numeric(x))
  v[!is.na(v) & v != floor(v)] <- NA_real_        # 2.5 is not an integer: fail it
  suppressWarnings(as.integer(v))
}

## "true"/"false" only. Anything else fails rather than guessing.
.to_boolean <- function(x) {
  out <- rep(NA, length(x))
  out[x == "true"]  <- TRUE
  out[x == "false"] <- FALSE
  out
}

out    <- tibble(.rows = nrow(raw))
report <- list()

for (i in seq_len(nrow(spec))) {
  nm <- spec$name[i]; ty <- spec$type[i]
  x  <- raw[[nm]]
  n_in <- sum(!is.na(x))

  if (ty == "exclude") {
    report[[nm]] <- tibble(column = nm, type = ty, filled = n_in,
                           converted = NA_integer_, unparsed = NA_integer_)
    next
  }

  v <- switch(ty,
    id       = x, text = x, code = x,
    ## every date column in this export is a bare YYYY-MM-DD. Parsing with an
    ## exact format means a value carrying a time fails loudly instead of
    ## being silently truncated - and a truncation could move a calving date.
    date     = suppressWarnings(parse_date(x, format = "%Y-%m-%d")),
    ## created_at / updated_at only. Local time with a DST-varying offset
    ## (-0500 summer, -0600 winter, US Central). %z is honoured, the instant
    ## is stored as UTC (LVR 2026-08-15).
    datetime = suppressWarnings(parse_datetime(x, format = "%Y-%m-%d %H:%M:%S %z")),
    number   = .to_number(x),
    integer  = .to_integer(x),
    boolean  = .to_boolean(x))

  lost <- !is.na(x) & is.na(v)                  # was text, is now nothing
  out[[nm]] <- v
  if (any(lost)) {
    out[[paste0(nm, "_raw")]]             <- ifelse(lost, x, NA_character_)
    out[[paste0("flag_", nm, "_unparsed")]] <- lost
  }

  report[[nm]] <- tibble(column = nm, type = ty, filled = n_in,
                         converted = sum(!is.na(v)), unparsed = sum(lost))
}

## ---- 5. what happened ------------------------------------------------
rep <- bind_rows(report)
cat("=== conversion report ===\n")
rep %>%
  group_by(type) %>%
  summarise(columns = n(), values_filled = sum(filled),
            unparsed = sum(unparsed, na.rm = TRUE), .groups = "drop") %>%
  as.data.frame() %>% print(row.names = FALSE)

fails <- rep %>% filter(!is.na(unparsed), unparsed > 0)
if (nrow(fails)) {
  cat("\ncolumns with values that would not convert (raw kept + flagged):\n")
  as.data.frame(fails) %>% print(row.names = FALSE)
} else {
  cat("\nno conversion failures: every non-empty value converted cleanly.\n")
}

## ---- 6. the excluded columns go in the ledger, not into silence ------
excl_reset()
dropped <- spec %>% filter(type == "exclude")
for (i in seq_len(nrow(dropped))) {
  nm <- dropped$name[i]
  excl_add("animals.parquet",
           reason      = paste0("column not carried: ", nm),
           n_records   = sum(!is.na(raw[[nm]])),
           n_animals   = sum(!is.na(raw[[nm]])),
           detail      = dropped$note[i],
           recoverable = TRUE)     # a one-line spec edit brings the column back
}

## ---- 7. write --------------------------------------------------------
stopifnot(nrow(out) == nrow(raw))
cm_write_silver(as.data.frame(out), cfg, "animals")
excl_write(cfg$silver)


