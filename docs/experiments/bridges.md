# Bridge crossing experiment

The bridge experiment now has an executable preparation, review, imagery and held-out
evaluation workflow. It implements the hypotheses in the
[bridge assessment proposal](../bridge-assessment-proposal.md), not production bridge
tiers. The [real imagery review batch](../../data/reviews/2026-12-07/README.md)
records 11 user-accepted image-bound bridge AI proposals, without certifying
independent inspection. Verified crossing/approach geometry, crossing types,
applicable widths, live bridge measurements and held-out results remain pending.
The batch is pilot-only. No bridge classifications or map assets are published.

## Prepare the frozen review sample

Install the project dependencies, including Shapely for polygon validation:

```sh
python -m pip install -e '.[dev,web]'
python scripts/bridge_experiment.py prepare --sample 100 --seed 42 \
  --out tmp/bridges/sample.csv
```

Both `prepare` and `run` accept `--parquet`, defaulting to
`data/raw/dpwh/dpwh_projects.parquet` relative to the repository root. Run these
commands from that root. The parquet used by `run` must match the manifest's SHA-256;
a newer download cannot substitute for the frozen source. For a separate sample,
use its generated manifest and geometry template throughout review, run and evaluation
instead of the committed artifacts in the examples below. Keep each manifest unchanged;
review edits belong in copies of its CSV and geometry template.

The committed `data/experiments/bridges/sample.csv` contains 100 candidates across
17 regions, including six mixed Bridges/Roads contracts. Its manifest freezes 70 tuning
and 30 evaluation IDs and records the source parquet and initial review-sheet SHA-256.
In this immutable input template, all reviews are pending; labels, measured widths
and reviewed crossing types are blank. Later proposal acceptances are recorded
separately in `data/reviews/2026-12-07/`, rather than editing the frozen sample.
The adjacent `.geometry.geojson` contains null geometries and pending verification.
These are review inputs, not measured results.

Preparation uses `bridge_groups()`'s remaining new-bridge shortlist, including mixed
contracts. Selection round-robins regions and description-based crossing-type hints,
with deterministic seed/ID hashes. The sample has 12 flyover hints, 13 interchange
hints and 75 unverified bridge hints. Hints are not verified crossing types. Actual
crossing types and widths cannot be established from the source descriptions alone.
After selection, evaluation slots are allocated proportionally by hint, then by
region within each hint, reserving at least one per group when the available slots
permit. Rows within each stratum use an independent `seed:split:ID` SHA-256 order,
separate from the selection hashes. The committed split preserves the original 100
IDs and holds out four flyover hints, four interchange hints and 22 unverified hints;
tuning contains eight, nine and 53 respectively. All 17 regions have held-out rows.
The manifest records this split policy. Held-out hint coverage does not guarantee
coverage of actual crossing types after independent review and exclusions.
The balanced sample does not estimate national prevalence. Preparation refuses to
overwrite any sample, manifest or geometry template and rejects undersized pools.

## Review eligibility, imagery and crossing geometry

Copy the committed CSV and geometry template into `tmp/bridges/reviewed.csv` and
`tmp/bridges/reviewed.geometry.geojson`. Keep the committed manifest for both commands.
Create `tmp/bridges/` first if needed. Review every row without seeing classifier
predictions; the runner requires at least one approved row and evaluation requires
at least one approved held-out row:

- Keep every CSV ID and its frozen split. Set `review_status` to `approved` only for
  independently verified new crossings; otherwise set `rejected` and explain why in
  `notes`. Do not delete excluded CSV rows. The runner rechecks the source shortlist.
- Approved rows need `built`, `not_visible` or `cannot_tell` labels, dated independent
  `before_source` and `after_source` references, and a `reviewer`. References should
  identify the provider, imagery date and a recoverable image/location. Labels must
  describe the crossing itself during the run's before/after windows. Unsuitable
  independent imagery or uncertain deck visibility warrants `cannot_tell`.
- Set the reviewed `crossing_type` to `water`, `flyover` or `interchange`. For water
  crossings, record a positive measured `channel_width_m` and `channel_width_source`
  describing the dated source, location and measurement method. Missing width is
  never interpreted as zero. Leave channel width blank for flyovers/interchanges.
- Retain narrow water crossings. The 30 m proposal is a comparison boundary, not an
  eligibility filter. Inspect the eventual held-out group sizes; absent or small
  groups cannot validate the width hypothesis. If more sampling is needed, define a
  separate cohort before seeing its predictions rather than editing frozen IDs.

For each approved CSV row, replace its template's null geometry with a WGS84 GeoJSON
`GeometryCollection` of exactly three `Polygon` geometries, in this order:

1. Crossing corridor, covering the verified bridge/deck location.
2. First approach polygon.
3. Second approach polygon.

Use closed longitude/latitude rings. The corridor and approaches must have separate
interiors; do not let approach pavement dominate the crossing measurement. The proposed
60 m corridor width is a geometry-design hypothesis, not an automatic buffer. Review
and trace the corridor and approaches from independent imagery. The geometry checksum
pins the actual polygons used; compare alternative geometries on tuning examples only.

Fill each feature's `properties`:

- `contractId` and `verified_contractId`: the same approved CSV contract ID. This is
  an explicit human assertion that this crossing belongs to that contract.
- `geometry_review_status`: `approved`.
- `geometry_source`: recoverable imagery/geometry reference and tracing method.
- `geometry_reviewer` and `geometry_date`: the reviewer and ISO review date
  (`YYYY-MM-DD`, no later than today).

Remove rejected projects' features from the geometry file, while retaining their CSV
rows. The file must contain exactly one feature for each approved contract. Duplicate
or unrelated IDs, missing provenance, invalid/self-intersecting polygons, non-finite
or out-of-range coordinates and overlapping component interiors fail before Earth
Engine initialization. Both approaches must be within 60 m of the corridor. By default,
the corridor centroid must lie within 300 m of the original source point and all
exterior vertices within 1,200 m. Local distance checks use an equirectangular
projection around that point. They detect obvious offsets but cannot prove association
with the correct nearby crossing; human verification remains necessary.

A longer or offset real crossing can use an explicitly reviewed `--max-offset-m` value,
recorded in the run manifest. This parameter changes the vertex bound to four times
the specified offset. The runner always uses the frozen parquet's coordinates and
construction dates, rather than reviewer-edited copies of those metadata fields.

## Run dated Sentinel-2 measurements

The [independent imagery review packet](imagery-review.md) prepares dated images,
human review exports and a bridge tracing canvas. It also documents local Earth
Engine OAuth; the service-account key below is optional when OAuth is configured.

Freeze geometry, reducer and thresholds using tuning examples before inspecting
held-out predictions. Never choose parameters from the evaluation rows.

```sh
GHOSTWATCH_EE_KEY=/path/to/service-account.json \
  python scripts/bridge_experiment.py run \
  --review tmp/bridges/reviewed.csv \
  --manifest data/experiments/bridges/sample.manifest.json \
  --geometry tmp/bridges/reviewed.geometry.geojson \
  --as-of 2026-12-07 --reducer mean --max-offset-m 300 \
  --minimum-clear-fraction 0.25 \
  --ndbi-threshold 0.10 --ndvi-threshold 0.15 \
  --bsi-threshold 0.10 --ndwi-threshold 0.10 \
  --out tmp/bridges/predictions.csv
```

The example uses the default reducer, association bound, clear fraction and index
thresholds. `--as-of` defaults to today; future dates are rejected. `--max-offset-m`
and all four index thresholds must be finite and positive. `--minimum-clear-fraction` must be finite and in `(0, 1]`.
These experiment options set thresholds directly; `ghostwatch.yaml` and the library's
threshold environment variables do not configure this runner. `GHOSTWATCH_EE_KEY`
points to the service-account JSON used by the shared calibration initializer.

`mean`, `p85`, `p90` and `p95` are supported. The runner shares the road experiment's
365-day windows before construction and beginning the day after completion, exclusive
end dates, collection availability and as-of checks. The before window must start
on or after 2017-03-28, and the full after window must end by `--as-of`. Invalid or
immature windows abstain. It uses `COPERNICUS/S2_SR_HARMONIZED`, retains SCL classes
4/5/6 and reduces at 20 m because NDBI/BSI use B11. NDWI is `(B3 - B8) / (B3 + B8)`;
this is green/NIR NDWI, not MNDWI. Bands are median-composited before computing the four indices.

Each corridor and each approach is reduced separately. A common valid mask across
all four indices defines clear area. Valid pixel area, summed on the index grid,
must cover at least the configured fraction of each polygon in both windows. Missing
imagery, non-finite indices and insufficient clear coverage produce
`insufficient_data`; cloudy crossing evidence cannot be rescued by changing approaches.
The coverage calculation uses Earth Engine's documented
[pixel-area reductions](https://developers.google.com/earth-engine/apidocs/ee-image-pixelarea)
and [region reduction scale/projection rules](https://developers.google.com/earth-engine/guides/reducers_reduce_region).

Index deltas are rounded to four decimal places before classification. The explicit
experimental crossing rule is:

- Water: NDBI must rise beyond its threshold and NDWI fall beyond its threshold for
  `construction_detected`.
- Flyover/interchange: an NDBI rise beyond its threshold is the experimental detection
  signal; no channel-width or water-change gate applies.
- Changes within half the NDBI threshold (and half the NDWI threshold for water)
  produce raw `no_change`; other usable signals are `partial_construction`.

These unvalidated rules are spectral signals, not proof of a completed deck. Each
approach separately uses the existing NDBI/NDVI/BSI classifier. Approaches never change
the crossing class. The width gate is never applied, including below 30 m.

Service/authentication failures fail the run and produce no completed `.run.json`.
Failures during the measurement loop save completed records to `.partial.csv`;
initialization failures occur before partial output is written. Use a new output
prefix for a clean rerun.
Completed runs record input/output hashes, code hashes, the geometry-file checksum,
collection, dates, reducer, scale, masking/coverage policy, association bounds and
effective thresholds. Preserve the reviewed geometry file alongside the run record;
the polygons themselves are not embedded in `.run.json`. Inputs changed during
execution fail certification. No credentials are stored in artifacts. Each prediction
records separate component classes, reasons, index deltas, coverage fractions and the
actual date windows when available.

## Evaluate only the frozen held-out rows

```sh
python scripts/bridge_experiment.py evaluate \
  --review tmp/bridges/reviewed.csv \
  --manifest data/experiments/bridges/sample.manifest.json \
  --geometry tmp/bridges/reviewed.geometry.geojson \
  --predictions tmp/bridges/predictions.csv \
  --run tmp/bridges/predictions.run.json \
  --out tmp/bridges/evaluation.json
```

Run output CSVs, `.run.json` records and evaluation reports refuse overwrites.

Evaluation checks experiment kind/schema (`kind: "bridges"`, `schema_version: 1`),
artifact checksums, exact approved-ID coverage and known classes for all three
components. Road/bridge artifacts cannot be interchanged. Shared review, checksum and descriptive-metric helpers preserve the
road experiment's sample, imagery method and metric definitions.

The report includes exclusions by region/split and only evaluates held-out rows:

- Detection and raw no-change errors on independently labelled built crossings.
- Construction predictions and raw no-change predictions on `not_visible` crossings.
- Cannot-tell labels, class counts, inconclusive results and assessability/abstention.
  Assessability means a crossing class other than `insufficient_data`, including
  `partial_construction`; abstention means `insufficient_data`. Both use all held-out
  labels, while detection/no-change/inconclusive rates exclude `cannot_tell`.
- At least one `construction_detected` approach with a crossing that is not
  `construction_detected`, reported separately as a count (including `cannot_tell`).
- Separate metrics for water, flyover and interchange crossings, and water widths
  below 30 m versus at least 30 m, with no width filtering.
- Numerators, denominators and descriptive Wilson 95% intervals. Empty groups have
  null rates, not zero. Intervals ignore spatial correlation and sampling weights.

Every report sets `publication_ready` to false. A descriptive width comparison cannot
validate a cutoff by itself. Completion of the scientific experiment still requires
independent reviewed labels and geometry, a live imagery run, held-out results and a
written assessment of the width hypothesis. No measured detection rate is claimed by
the pending sample or offline tests. The [reviewed release workflow](map-integration.md)
now defines the separate release contract, scientific acceptance decision, per-crossing
review, coordinated bake preview, promotion and rollback. A report alone cannot publish
tiers; approaches cannot override crossing evidence in a released observation.
