# New-road experiment

This is an executable experiment, not a release of road classifications. It compares
the existing spectral classifier with independently reviewed road imagery. No road
markers, production thresholds or public data change in this PR.

## Frozen sample and independent labels

`data/experiments/new_roads/sample.csv` contains 150 region-balanced candidates from
the conservative new-road shortlist, selected with seed 42. Its adjacent manifest
records the source parquet checksum, IDs and a frozen 70/30 tuning/evaluation split.
Every label in this immutable input template is blank and every review status is
pending. Subsequent acceptances are recorded separately in the
[real imagery review batch](../../data/reviews/2026-12-07/README.md). Its expanded
21-road pilot detected none of three known built held-out roads. These are preliminary
measurements on user-accepted AI proposals, not certified independent inspection or
a completed full-sample evaluation. The batch remains pilot-only.

Recreate a separate sample from the recorded local parquet snapshot:

```sh
python scripts/new_road_experiment.py prepare --sample 150 --seed 42 \
  --out tmp/new-roads/sample.csv
```

Preparation refuses to overwrite an existing sample. Round-robin sampling balances
regional representation rather than estimating national prevalence. Some projects
lack usable dates or imagery; keep those cases visible in the experiment.

Copy the committed sample to `tmp/new-roads/reviewed.csv`. Review every description
and independent dated before/after imagery without seeing classifier predictions:

- Set `review_status` to `approved` for a new alignment on open ground, otherwise
  `rejected`. Keep rejected rows and explain the exclusion in `notes`.
- Approved rows need a label: `built`, `not_visible` or `cannot_tell`. An unsuitable
  imagery pair, uncertain location or ambiguous footprint warrants `cannot_tell`.
- Record `before_source` and `after_source` with imagery provider/release/date and a
  recoverable location or link; record `reviewer`. Labels must correspond to the
  experiment's date windows, not merely the latest available image.
- Keep IDs and splits unchanged. Do not inspect held-out predictions to choose
  parameters; use tuning examples only. Freeze parameters before the evaluation run.

The runner requires every row to be reviewed and all approved rows to have independent
sources and a reviewer; whitespace-only entries are rejected. Rejected rows need
an exclusion reason in `notes` and are retained for exclusion counts. Automated
validation cannot establish the truth or independence of a human label.

## Imagery run

Use the [independent imagery review packet](imagery-review.md) to prepare actual
dated imagery and review exports. It also documents local Earth Engine OAuth;
the service-account key in the example below is optional when OAuth is configured.

```sh
GHOSTWATCH_EE_KEY=/path/to/service-account.json \
  python scripts/new_road_experiment.py run \
  --review tmp/new-roads/reviewed.csv \
  --manifest data/experiments/new_roads/sample.manifest.json \
  --as-of 2026-12-07 --buffer 500 --reducer mean \
  --out tmp/new-roads/predictions.csv
```

The runner checks the parquet against the frozen manifest and revalidates eligible
IDs before Earth Engine initialization. Each project uses 365 days before `startDate`
and 365 days beginning the day after `completionDate`; interval ends are exclusive.
Invalid dates, windows before collection availability, incomplete after windows,
empty imagery (reason `no_imagery`) and inadequate clear-pixel coverage produce
`insufficient_data`. Earth Engine/authentication failures fail the run; they are not
counted as absence. Results finished before a failure are saved to `.partial.csv` for
inspection; rerun with a new output prefix to produce a complete run.

The experiment retains SCL classes 4/5/6 (vegetation, bare ground and water) before
forming median composites. NDBI uses B11, so reductions use 20 m sampling; resampling
would not create native 10 m SWIR detail. These choices follow the dataset's
[band and SCL definitions](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED).
At least 25% of the approximate circular buffer area must have valid NDBI pixels in
each composite, and all three index reductions must be available. This coverage
threshold is experimental and can itself cause abstention. Non-finite index values
or pixel counts also abstain rather than producing a no-change result.

The default is the existing 500 m point-buffer baseline, not road-line sampling.
`--reducer p85`, `p90` and `p95` are alternatives for tuning. `--as-of` pins the latest
permitted window end; future as-of dates are rejected. A `.run.json` file records
parameters, collection, completion timestamp, windows/mask policy, source and
artifact checksums and code checksums (including shared index/reducer and candidate
selection code, plus the shared `experiment_common.py` review/metric helpers).
Non-finite or nonpositive classifier thresholds fail before Earth Engine initialization.
Use a new output prefix for each run. A failed run produces no completed run manifest.

## Held-out evaluation

```sh
python scripts/new_road_experiment.py evaluate \
  --review tmp/new-roads/reviewed.csv \
  --manifest data/experiments/new_roads/sample.manifest.json \
  --predictions tmp/new-roads/predictions.csv \
  --run tmp/new-roads/predictions.run.json \
  --out tmp/new-roads/evaluation.json
```

Review manifests and completed run records must have `schema_version: 1` and
`kind: "new_roads"`; bridge artifacts and unknown schemas are rejected. Frozen splits
must be `tuning` or `evaluation`. Evaluation verifies artifact hashes, exact prediction
coverage and known class names. It reports approved/rejected counts and only computes
accuracy-related metrics on the frozen held-out split:

- Construction detection among independently labelled built roads.
- Raw `no_change` predictions among built roads and among `not_visible` roads.
- Inconclusive predictions among known labels, plus `cannot_tell` label counts.
- Review/exclusion counts by split and region, plus held-out label and class counts.
- Numerators, denominators and descriptive Wilson 95% intervals; rates with no
  eligible examples are null, never zero.

These are raw classifier classes, not the flood-control map's ranked tiers.
`no_change_on_built` is a false-absence proxy, not a validated production error rate.
The intervals do not account for spatial correlation or sampling weights. Report the
regional mix and exclusions alongside results; do not interpret a balanced sample
as a national detection estimate. Reports always set `publication_ready` to false.

## Completion and next decision

The code and frozen unlabelled sample are provided. The
[expanded road pilot](../../data/reviews/2026-12-07/road-pilot-2026-12-09/README.md)
measured 21 accepted roads: 14 raw `no_change`, six `partial_construction` and one
abstention. Of five held-out roads, three are labelled `built` and two `cannot_tell`;
none of the built roads produced `construction_detected`. No accepted `not_visible`
examples exist, so absence accuracy is unmeasured. These results do not support a
broad road release or turn raw `no_change` into evidence of absent construction.
Full-sample independent reviews, the official imagery run/evaluation and a scientific
release decision remain pending. Across roads and bridges, 217 projects remain
unresolved; missing imagery has not been adopted as a blanket exclusion. Publish
the completed held-out report and assess its uncertainty before proposing a release.
Do not enable colored road tiers based on this workflow's existence or a raw flag
rate. The [reviewed release workflow](map-integration.md) now defines the separate
release contract, scientific acceptance decision, per-project review, coordinated
bake preview, promotion and rollback. A report alone cannot publish tiers.
