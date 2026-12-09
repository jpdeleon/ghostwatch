# Proposal: satellite-checking newly built bridges

Bridges are currently mapped as context and are not satellite-checked. This proposal
explores whether completed new bridges can be assessed with Sentinel-2 using crossing
and approach geometry. The executable workflow and pending review sample are described
in the [bridge experiment](experiments/bridges.md). The
[reviewed release workflow](experiments/map-integration.md) implements the separate approval, map preview, promotion and rollback path; no measured bridge
results or approved real releases are available yet. The
[real imagery review batch](../data/reviews/2026-12-07/README.md) records 11 user-accepted
image-bound bridge AI proposals. Their acceptance does not certify independent
inspection, crossing/approach geometry, crossing types or applicable widths; bridge
measurements remain blocked on those inputs. The batch is pilot-only.

## Why a separate experiment is needed

The current flood-control calibration reduces built-up (NDBI), vegetation (NDVI) and
bare-soil (BSI) indices over a 500 m buffer. A narrow deck may contribute little to
that statistic. Repairs, retrofits and replacements also do not establish a new
crossing footprint. Those projects are outside this new-construction experiment.

## Reproducible scope

Counts reproduced on 2026-12-07 use the same bettergov-derived local parquet snapshot
and completed/geocoded selection as [category expansion](category-expansion.md):
267,292 total records, with SHA-256
`ccccb656c19aff648e5d3d2b46e80b9ac924c4af2b955cc5cd2e553c9747da39`.
The download date was not recorded. Reproduce the table and export candidates with:

```sh
python scripts/category_candidates.py --bridges \
  --bridge-candidates-out tmp/bridge-candidates.csv
```

`bridge_groups()` splits comma-separated `componentCategories`, strips whitespace,
and requires an exact case-insensitive `Bridges` token (including mixed contracts).
The `BRIDGE_*` regexes match case-insensitive descriptions in this order:

1. Set aside repair, rehabilitation, retrofit, widening and maintenance matches.
2. From the remainder, set aside replacement and reconstruction matches.
3. From the remainder, require `construction of` or `new bridge`/`new flyover`/
   `new interchange`, plus a bridge/flyover/interchange term.
4. From that new-construction pool, set aside hanging, footbridge and pedestrian
   matches. Export the remaining candidates for manual review.

| Bridge keyword pool | Contracts | Full budgets (₱B) |
|---|---:|---:|
| All completed, geocoded bridge-component contracts | 11,323 | 372.66 |
| Repair / rehabilitation / retrofit / widening / maintenance | 7,564 | 158.93 |
| Replacement / reconstruction (after excluding the row above) | 608 | 27.24 |
| New-construction keyword pool (after both exclusions) | 1,621 | 76.07 |
| Of that pool: hanging / footbridges / pedestrian | 136 | 0.68 |
| Remaining new-bridge candidates | 1,485 | 75.39 |
| Of those candidates: also a Roads component | 107 | 12.15 |
| Other / unmatched descriptions | 1,530 | 110.42 |

Subset rows overlap their parents; do not sum the table. Budgets cover whole contracts,
including bundled work. A Roads component is a record label, not proof that new
approaches were built. These counts identify keyword pools, not verified new vehicular
bridges. Descriptions can omit work types or describe construction of an approach to
an existing bridge. Review descriptions and independent imagery before admitting IDs
to a calibration set; audit unmatched descriptions for false exclusions too.

## Proposed method: hypotheses to test

Use optical Sentinel-2 for this experiment. None of the geometry parameters below is
a validated assessability rule or a production threshold.

1. **Find and verify the crossing.** Test a search radius of about 300 m around the
   DPWH point using a water mask such as NDWI or JRC Global Surface Water. Verify the
   selected crossing by eye; the nearest channel may be unrelated to the contract.
   Flyovers and interchanges need a separate road-crossing locator and evaluation.
2. **Test assessability.** Treat a channel width of about 30 m as an initial hypothesis
   to evaluate, not evidence that narrower crossings are invisible or wider ones are
   assessable. Width alone does not establish deck detectability. Label examples on
   both sides of the proposed cutoff, and account for deck width, pixel alignment,
   shadows, imagery quality and geolocation. Derive any gate from validation results;
   ambiguous sites stay context.
3. **Test corridor and approach sampling.** Compare a corridor around 60 m wide plus
   separate approach boxes with the existing 500 m buffer. Compare mean and p85-p95
   reducers. The bridge runner now supports reviewed crossing/approach polygons and
   mean, p85, p90 and p95 reducers. `calibrate_classifier.py --reducer pNN` remains the
   circular-buffer baseline; it does not implement crossing geometry or a bridge check.
4. **Test signals and dates.** Evaluate whether a deck-over-water change is supported
   by NDWI and NDBI, and assess earthwork/pavement signals on the approaches separately.
   The bridge runner implements green/NIR NDWI, SCL pixel masking and 365-day windows
   before `startDate` and beginning the day after `completionDate`. Dry-season-only
   comparisons remain a hypothesis; the runner uses full-year windows. The separate
   `calibrate_classifier.py` baseline still uses `infraYear` before windows and a fixed
   2024-2025 after window, without NDWI or explicit per-pixel cloud masking.
5. **Validate tiers before publication.** Fit bridge-specific rules using independent
   labels. A visible approach does not prove a deck exists; require crossing evidence.
   Review every proposed "no construction visible" result in high-resolution imagery
   before publication. Unassessable or ambiguous sites remain context.

## Calibration before anything ships

- Review the candidate CSV and label about 100 new crossings from dated Wayback
  imagery, stratified by region, crossing type and measured channel width. Include
  narrow crossings when testing the width hypothesis. Labels: built / not visible /
  cannot tell. Missing suitable before/after imagery means cannot tell.
- Separate tuning and held-out evaluation examples. Report detection on labelled-built
  crossings, false "no construction visible" results, and abstentions, with sample
  counts and uncertainty. A flag distribution alone does not measure accuracy.
- Publish the method, validation and chosen parameters before considering colored
  bridge tiers. No visible change is a prompt to investigate, never proof a bridge
  is missing. The runner includes experimental signal thresholds for tuning, but
  ships no measured bridge classifications or validated production thresholds.

## Known limits

- Narrow decks, tree canopy, shadows, geolocation errors and changing water levels may
  confound the experiment; a width gate cannot resolve all of these.
- Bundled road work can dominate a spectral change while the deck remains unresolved.
- Flyovers/interchanges cannot inherit a river-width gate and need separate validation.
- Radar is outside this optical experiment and would require its own validation.

## Tasks

- [ ] Audit candidate and unmatched keyword pools against a manual sample
- [ ] Build and verify crossing geometry; test the assessability hypotheses
- [x] Implement corridor/approach reducers, NDWI and date/cloud handling (live run pending)
- [ ] Collect independent labels and report held-out calibration results
- [ ] Decide which bridges, if any, can receive tiers; keep the rest as context
