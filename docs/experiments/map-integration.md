# Reviewed assessment releases and map integration

Road and bridge experiments now have an opt-in release-to-map path. An experiment
report cannot activate tiers: it remains `publication_ready: false`. A separate human
release decision must link reproducible held-out evidence, record acceptance criteria,
and approve the individual observations. No accepted real release is included here;
full-sample independent reviews, official runs and scientific release decisions
are still pending. The [real imagery review batch](../../data/reviews/2026-12-07/README.md)
contains 32 user-accepted image-bound AI proposals and preliminary road measurements,
with 217 projects unresolved and one source-location exclusion. These acceptances
certify neither independent inspection nor bridge geometry. Both road pilot reports
use `kind: approved_road_pilot` and `release_artifact: false`, and cannot substitute
for the official experiment artifacts below. The expanded pilot detected 0/3 known
built held-out roads, which does not support a broad release. The batch is pilot-only;
the committed public dataset and production thresholds are unchanged. Additional
source classes are mapped as unassessed context.

Without `--release`, the bake retains the flood-control mapping and shows all other
supported infrastructure classes as unassessed context. The map explains unassessed categories
and preserves a selected tier when moving through a context-only tab. Class tabs appear when the manifest includes their source records. Roads include both
unassessed contracts and any explicitly released assessments. Mixed assessed/context categories
show both counts and support a Not assessed filter. Empty categories show no-data
text. Wayback comparisons remain available, and verify links honor `/ghostwatch`.

## Build a reviewed release bundle

First complete the [road](new-roads.md) or [bridge](bridges.md) experiment: independently
review eligibility and labels, verify bridge geometry, freeze parameters, run imagery
and produce the held-out report. Copy the unchanged files into one bundle directory.
The source parquet is supplied separately; its checksum must match the experiment.

Inspect the executable release schema and validate a completed release:

```sh
mkdir -p tmp
python scripts/assessment_release.py schema > tmp/assessment-release.schema.json
python scripts/assessment_release.py validate tmp/road-release/release.json \
  --parquet data/raw/dpwh/dpwh_projects.parquet
```

The release schema rejects unknown fields, pending/rejected decisions, empty review
fields and invalid tiers. Validation also checks source references in the linked
experiment artifacts. These are the required release fields:

| Field | Requirement |
|---|---|
| `schema_version`, `kind` | `1`, `assessment_release` |
| `release_id` | Unique ID of 1–80 characters; start with a letter or digit, then use letters, digits, dots, underscores or hyphens |
| `category` | `new_roads` or `bridges`; never flood control |
| `source_sha256` | SHA-256 of the exact frozen source parquet |
| `method` | `dated-road-point-v1` or `dated-bridge-corridors-v1`, matching the run |
| `parameters` | Exact effective run configuration listed below |
| `artifacts` | Named files and SHA-256 values listed below |
| `decision` | Explicit reviewer decision, discussion and measurable acceptance criteria |
| `projects` | Individually reviewed observations selected from approved experiment IDs |

Each `artifacts` entry is an object with `path` and `sha256`. Paths must be relative,
resolve inside the bundle and name existing files. Include exactly `review`, `manifest`,
`predictions`, `run`, `evaluation`, plus `geometry` for bridges. These are the reviewed
CSV, frozen sample manifest, predictions CSV, completed `.run.json`, held-out report
and reviewed GeoJSON. Keep copied bytes unchanged so the linked hashes remain valid.
A SHA-256 can be obtained with `shasum -a 256 path/to/file`.

`parameters` must copy these keys exactly from the completed run:

- Both methods: `as_of`, `reducer`, `classifier_thresholds`, `scale_m`, `window_days`,
  `clear_scl_classes`, `minimum_clear_fraction`.
- Roads also require `buffer_m`.
- Bridges also require `max_geometry_offset_m`, `max_approach_gap_m` and
  `water_width_gate_applied`.

The validator checks artifact hashes, category, method, effective parameters, the
presence and format of recorded code hashes, and source consistency. Code hashes
record run provenance; they are not compared with the current checkout. It recomputes
the held-out report from the linked review, manifest, run and predictions and requires
an exact match. It rechecks source
eligibility, including mixed bridge-component contracts, and validates bridge geometry
against the original source coordinates. Duplicate/unknown IDs, edited splits, stale
snapshots and unreviewed or incomplete experiment inputs fail before bake output.

## Record a scientific release decision

`decision` needs `status: approved`, a named `reviewer`, ISO `reviewed_at` date, `notes`,
and substantive `coverage_review`, `errors_review`, `abstentions_review` and
`uncertainty_review` text. Explain the sample's regional/type/width coverage, errors,
unknown labels, abstentions and uncertainty, including limitations of the descriptive
intervals. Review dates cannot be in the future.

`criteria` is a nonempty list. Each criterion specifies:

- `metric`: a dot-separated path to a held-out rate object, such as
  `detection_on_built` for roads, `overall.no_change_on_built` for bridges, or a
  bridge crossing-type/width group's rate.
- `operator`: `>=` or `<=`.
- `threshold`: a numeric rate between zero and one, chosen and justified by the
  release reviewer from the experiment evidence.
- `minimum_denominator`: the reviewer's positive minimum sample count.

Every criterion must pass on the recomputed report. Empty groups, null rates and
insufficient denominators fail; missing/duplicate metrics fail. Integration code
supplies no acceptance cutoffs. Reviewers must choose meaningful category-specific
criteria and discuss relevant error/abstention rates; passing a permissive numeric
criterion alone does not establish scientific validity. The tool verifies consistency,
not reviewer identity or the truth of imagery labels. Bridge width remains a hypothesis
until the evidence supports a decision; flyovers/interchanges do not inherit a channel
width rule.

Each `projects` item requires `contractId`, `tier`, boolean `eligible` and `assessable`,
`reviewer`, `reviewed_at` and `notes`. `eligible` must be true and the ID must be in the
approved experiment and conservative source shortlist. `projects` must be nonempty;
a release can select a subset of approved rows from either frozen split. Acceptance
metrics still use only held-out rows:

| Tier | Required evidence |
|---|---|
| `VERIFIED` | Assessable construction signal and independent `built` label |
| `NOT_VISIBLE` | Assessable raw `no_change`, independent `not_visible` label and a separate `absence_review` object |
| `PARTIAL` | Assessable partial-construction or clearing signal |
| `INCONCLUSIVE` | Assessable evidence with an ambiguous interpretation |
| `UNVERIFIED` | `assessable: false`; mapped as context |

`absence_review` contains `reviewer`, `reviewed_at`, `notes` and records human inspection
of the independent before/after imagery before publishing each proposed absence
observation. For bridges, only the crossing's class can support a tier: approach
changes cannot override an unresolved crossing. `insufficient_data` must remain
`UNVERIFIED`. Assessed observations require finite NDBI/NDVI/BSI deltas, plus NDWI
for bridges; any supplied deltas must be finite even for context observations.
Existing flood-control absence scores and cutoffs are never applied to
released observations; their absence scores remain null. Release hashes and decision
provenance enter the dataset manifest, and project-level imagery sources enter the map
popup. Every observation remains a prompt for review, not proof of project completion
or absence.
Released popups use Wayback for exploration and display the release's independent
before/after references. Existing showcase imagery remains available through a saved
case link, but is not presented as the released observation's imagery pair.

### Static output contract

Released GeoJSON features carry an optional `properties.assessment` object with
`release_id`, `category`, `method`, `as_of`, `before_source`, `after_source` and
`reviewed_at`. Here `category` is `new_roads` or `bridges`; the map's `project_type`
remains `ROAD` or `BRIDGE`. `reviewed_at` is the individual observation's review date.
The baked `absence_score` is null for released observations. Existing features without
a release retain their previous shape. The popup renders a source as a link only
when the entire reference is an HTTP(S) URL; other references appear as text.

The release manifest adds `assessment_releases`, `parquet_sha256` and `assessed_count`.
Each release entry records its ID, category, release/source hashes, method, effective
parameters, decision, artifact hashes and selected project count. `classified_count`
continues to count input flood CSV rows; `assessed_count` counts selected contracts
whose tier is not `UNVERIFIED`, including released observations. The existing
`classified_components`, `context_components` and `absence_cut` describe the default
flood-control path; they are not eligibility rules or cutoffs for released categories.

## Bake a coordinated preview

Run commands from the repository root with the project Python dependencies installed
(see the [bridge setup](bridges.md#prepare-the-frozen-review-sample)). Bake options:

| Option | Default | Purpose |
|---|---|---|
| `--classification` | `data/classification/flood_control.csv` | Current flood-control CSV; missing files abort unless `--allow-unclassified` is explicit |
| `--allow-unclassified` | False | Permit a context-only bake when the classification CSV is missing |
| `--parquet` | `data/raw/dpwh/dpwh_projects.parquet` | Source snapshot, resolved from the repository root by default |
| `--release` | None | Release JSON; repeat once per active category |
| `--preview-against` | `web/public/data` | Baseline for preservation checks and preview hashes |
| `--out` | `web/public/data` | Output directory; must be new and separate from the default public-data directory for release bakes |

Supply the current flood classification CSV and complete active road/bridge releases:

```sh
python scripts/bake_projects.py \
  --classification tmp/flood-control-full.csv \
  --parquet data/raw/dpwh/dpwh_projects.parquet \
  --release tmp/road-release/release.json \
  --release tmp/bridge-release/release.json \
  --preview-against web/public/data \
  --out tmp/map-release-preview
```

Either release may be omitted if that category has no active release. Duplicate
categories, release IDs and project IDs are rejected. No implicit experiment discovery
or ingestion occurs. A release bake requires a new preview directory and cannot write
directly to `web/public/data`. If previously assessed observations outside the supplied
releases would be lost or changed, preparation fails: provide the current flood CSV
and the complete active releases instead of silently erasing earlier assessments.

The bake derives `highlights.json`, `context.json`, per-class context partitions, `overview.json`,
`charts.json`, the contractor/flood summaries, the case gallery and `manifest.json`
from one frame. The browser loads highlights first and context afterward; `manifest.map_files`
indexes the complete coordinated release and preview dataset. Promotion validates and copies all
manifest-listed files together, including both map splits. It records release/source provenance and checks the coordinated counts
and file hashes. Totals describe all selected contracts; mapped counts describe valid
coordinates. Unreleased bridges stay context; unreleased road contracts stay context.
Without releases, the bake defaults to the tracked flood classification CSV.
That mode writes directly to `--out` and does not perform release preservation checks
or create `preview.json`; omitting releases is not a way to rebuild an active release
dataset safely.

`preview.json` records before/after mapped category/tier counts, added/removed IDs,
tier changes, baseline file hashes, new file hashes and release hashes. The bake prints
its SHA-256. Inspect that diff and the source/release decisions. No fabricated release
classifications or demo observations should be committed to public data.

To inspect the new dataset in an isolated checkout before replacing public files:

```sh
git worktree add --detach tmp/map-preview-site HEAD
python scripts/assessment_preview.py promote \
  --preview tmp/map-release-preview \
  --preview-sha256 THE_REVIEWED_PREVIEW_SHA256 \
  --target tmp/map-preview-site/web/public/data \
  --backup tmp/map-preview-backup
cd tmp/map-preview-site/web
npm ci
NEXT_PUBLIC_BASE_PATH=/ghostwatch npm run build
NEXT_PUBLIC_BASE_PATH=/ghostwatch npm run dev
```

Inspect `/ghostwatch/map/`, category/tier switching, context counts, source references,
Wayback and verify links. `npm test` exercises the map-selection state independently.
The preview worktree must start with the same public data as the baseline; otherwise
promotion rejects it as stale. The checks do not claim live deployment validation.

## Promote and roll back

After reviewing the preview, apply the exact same preview hash to the intended local
public-data directory. Promotion is explicit and does not commit, push or deploy:

```sh
python scripts/assessment_preview.py promote \
  --preview tmp/map-release-preview \
  --preview-sha256 THE_REVIEWED_PREVIEW_SHA256 \
  --target web/public/data --backup tmp/map-data-before-release
```

The target must still match the preview's baseline hashes. Promotion rechecks the
preview's checksums, coordinated dataset counts and presence of release provenance.
It does not rerun scientific release validation or recompute the preview's listed
changes; review those during preparation. Preview, target and backup directories
must not overlap, and dataset trees must contain no symlinks.
Promotion stages a copy of the existing data directory, replaces the four managed
files together and keeps cases, tiles and
Wayback assets. It moves the original directory to the unused backup path, then swaps
in the staged directory. A swap failure restores the original. Keep backups outside
public assets and on the same filesystem; do not build/deploy concurrently with the
local directory swap. The sidecar `BACKUP.promotion.json` records exact tree hashes.
Commit and deploy only the reviewed dataset after checking the static build.

Rollback preserves the displaced dataset in a new archive directory:

```sh
python scripts/assessment_preview.py rollback \
  --target web/public/data --backup tmp/map-data-before-release \
  --archive tmp/map-data-displaced
```

Rollback verifies both trees against the promotion receipt and refuses to discard later
changes. It restores the entire original data directory, including ancillary imagery.
Target, backup and archive must not overlap; the archive path must be unused. Keep
the archive on the same filesystem for the directory renames. The receipt remains
alongside the original backup path after rollback.
A new release or changed baseline requires a fresh preview; never edit hashes to reuse
an old approval. Actual accepted releases and public deployment remain pending until
reviewed experiment evidence and scientific decisions are available.
