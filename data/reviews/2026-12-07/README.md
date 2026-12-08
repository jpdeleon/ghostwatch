# Real imagery review and live road pilot

This batch is **pilot-only**, as requested by reviewer **jerome**. No assessment
release or production map change is approved.

The frozen sample retains all 150 roads and 100 bridges. Searches of the 199
releases in the cached Esri Wayback catalog, followed by exact-point date searches
for 218 unresolved locations, produced **33 verified before/after image pairs**.
Eight pairs belong to the frozen evaluation split. All 33 have clearly identified
AI visual findings; no classifier output for newly reviewed IDs was used to label
those images. The original 18 approved pairs were preserved byte-for-byte during
search expansion.

Jerome explicitly accepted 32 image-bound proposals in two chat instructions:
21 roads and 11 bridges. The remaining paired project, **18O00014**, is excluded
from the coordinate-based study on source-location grounds: its point resolves to
Port Area, City of Manila, while its contract names Las Piñas. This is not a
finding of missing construction. The lookup and exclusion rationale are retained.

**217 projects remain unresolved**, per the instruction “Keep unresolved; pilot
only.” Their reference-gap exclusion proposals were not adopted. Missing imagery
has not been converted into an absence label or a blanket validation exclusion.
The survey is source-limited: some bulk geometry queries were incomplete or
invalid, and exact-point searches checked the nearest archive publications around
the required windows rather than every possible imagery source.

## Actual Sentinel-2 results

The [expanded road pilot](road-pilot-2026-12-09/README.md) measured the 21 accepted
roads with the existing 500 m buffer, mean reducer and unchanged thresholds. Twenty
had usable measurements: 14 raw `no_change` and six `partial_construction`; one
abstained because its full before window starts before collection availability.

Five accepted roads are held out: three `built`, two `cannot_tell`. **None of the
three known built roads produced `construction_detected`**; two returned `no_change`
and one `partial_construction`. This small, source-limited result does not support
a broad road-classifier release. No parameters were adjusted using these held-out
outcomes. A raw no-change signal is not evidence of absent road construction.
There are no accepted `not_visible` examples, so absence accuracy is unmeasured.

Bridge measurements are not certified: verified crossing/approach geometry,
crossing types and applicable widths have not been supplied. The full frozen-sample
experiment also remains incomplete because 217 reviews are unresolved. A separate
scientific release decision remains pending.

## Review and audit files

- `ai-findings.json`: AI proposals bound to current image hashes.
- `user-decisions.json`: named user approvals, exact accepted text and pilot-only scope.
- `evidence.json`: recoverable source URLs, capture metadata, image bounds and hashes.
- `imagery-availability.csv`: imagery status for all 250 frozen IDs and splits.
- `source-location-exclusions.json` and `18O00014-location-check.json`: location audit.
- `reference-gap-exclusions.proposed.json`: 217 unadopted proposals and observed dates.
- `assessment-readiness.csv` and `release-readiness.json`: complete inventory and gates.
- `review-drafts/`: approved rows, the documented location exclusion and pending rows.
- `road-pilot-2026-12-08/` and `road-pilot-2026-12-09/`: measured outputs and frozen inputs.

The local viewer is `tmp/imagery-review-2026-12-07/index.html`. Original pixels,
tiles and raw queries remain in that ignored directory; retain it with this compact
tracked evidence. Capture dates apply at the source point; mosaics may cross
acquisition seams. See the [review workflow](../../../docs/experiments/imagery-review.md)
for reproduction. Public data, frozen samples and production thresholds are unchanged.
