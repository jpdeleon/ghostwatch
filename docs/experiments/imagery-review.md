# Independent imagery review packet

`scripts/prepare_imagery_review.py` prepares actual Esri World Imagery Wayback
images for the frozen 150-road and 100-bridge samples. It produces a local review
viewer, acquisition metadata, original downloaded tiles, checksummed mosaics and an
availability CSV. It does not produce classifier predictions, human approvals or
assessment releases. Missing imagery never establishes absence.

Install the optional review dependencies from the repository root. Retrieval also
requires `curl` on PATH; the collector invokes it for bounded network requests:

```sh
python -m pip install -e '.[review]'
python scripts/prepare_imagery_review.py \
  --out tmp/imagery-review --annual --pairs-only --workers 4
```

The annual pass queries the latest archive publication in each year, at zooms 18
and 17. Omit `--annual` for a broader archive search. Neither mode establishes
exhaustive imagery availability: acquisitions can be absent from the archive,
metadata can be invalid and network requests can fail. Failures are recorded in
the packet. Successful metadata requests and tiles are cached. `--metadata-only`
stops before image downloads; `--cached-only` indexes cached metadata, including
successful chunks of incomplete requests, without fetching additional metadata.
Use `--retry-incomplete` to retry failed metadata chunks while preserving completed
cached requests. Without this flag partial cached requests remain partial on reuse.
Use a separate output directory for a fresh search. `--reuse-index --pairs-only` fetches complete candidate pairs
from the saved index without repeating the archive search. `--reuse-index` requires
an existing `metadata-index.json`; `--render-only` requires an existing `packet.json`
and its downloaded images. `--retry-incomplete` cannot be combined with
`--cached-only`, `--reuse-index` or `--render-only`. `--metadata-only` produces no
packet/viewer, so collect a packet before using the point-search helper.

Zoom defaults to 18 and 17; repeat `--zoom` to select levels 15–19. A pair uses the
same zoom for both phases, preferring a complete pair over a higher-zoom single
image. `--workers` accepts 1–8 workers (default 4).

`--compact` uses generalized footprint polygons for candidate discovery and retains
the existing detailed-search observations. Compact footprints are expanded by a
small geographic tolerance to include possible boundary matches. They cannot
establish an acquisition date at a project point. The subsequent exact-point query
supplies the authoritative capture date, which must still lie in the requested
before/after window; an out-of-window date fails. The original tiles and mosaics
are never generalized. This mode uses ArcGIS's documented
[query geometry and generalization parameters](https://developers.arcgis.com/rest/services-reference/enterprise/query-map-service-layer/).

Previously approved pairs are reused only when their sample metadata and image
hashes still match the recorded user decision and downloaded pixels. Keep
`user-decisions.json` alongside `packet.json` in the output directory to enable
this preservation; a decision stored only in the tracked audit directory is not
automatically discovered. A broader
search therefore preserves the evidence underlying existing approvals. New pairs
remain separate review proposals.

When footprint geometry is unreliable, `scripts/search_imagery_points.py --out
tmp/imagery-review --workers 6` queries the exact coordinates of projects without
a complete pair near each phase's window end. It requires `packet.json`,
`waybackconfig.json` and `metadata-index.json` from that output directory, queries
zoom 18, and accepts 1–8 workers (default 6). It checks the nearest prior and subsequent archive publications,
caches acquisition metadata and adds real capture dates to the index. It does not
claim exhaustive historical availability. Run the image collector again with
`--reuse-index --pairs-only` afterward. Actual point acquisitions take precedence
over unverified footprint candidates; selected dates must remain within the same
required windows.

Publication dates are not capture dates. The collector selects acquisitions in
the 365 days before construction and the 365 days beginning the day after
completion, with exclusive interval ends. It checks the selected capture date
again using an exact point metadata query before downloading images. These dates
apply at the DPWH point; the surrounding mosaic can cross acquisition seams.
Road mosaics use four by four tiles; bridge mosaics use two by two. All source
tile URLs and SHA-256 values, mosaic bounds, pixel origins and source-point
coordinates are retained. Original mosaics have no annotations. Contact sheets
and the bridge tracing canvas mark the unverified source point in red.

Open the output directory's `index.html` in a browser. The viewer initially shows
downloaded dated pairs when any are available. All frozen rows remain accessible
through the filter, including unfilled windows and failed requests. A capture
candidate that was not downloaded is distinguished from a window with no matching
candidate in the partial search. Review imagery quality,
location and association with the named contract. A point near a road or bridge
does not establish that it belongs to that contract. Search and filter without
dropping frozen sample rows. A human reviewer enters their own name, eligibility,
label, sources and notes. Bridge approval also needs a verified crossing type,
crossing and two approach polygons, and a measured width/source for water
crossings. Trace vertices on the AFTER canvas and explicitly verify contract
association. Geometry validity and association-distance checks run later in the
bridge experiment; a successful browser export alone does not certify geometry.

AI visual proposals, when present, live separately in `ai-findings.json`, keyed
by `category/contractId`. Each proposal records `images_sha` as the before and
after image SHA-256 values joined by `|`, plus `reviewed_at`, `proposed_label`,
`proposed_eligibility` and `notes`. Only proposals matching the current images
appear in the viewer. Accepting proposed text keeps human review pending.
The header's **Use all proposed labels and notes** action copies all proposals
matching the displayed image hashes into draft answers. It leaves reviewer identity
unchanged and sets eligibility and geometry verification to pending. Projects
without a matching proposal remain untouched.
An explicit user approval can be recorded separately in `user-decisions.json`,
with the exact image hashes, accepted labels and proposal text. The local one-time
approval action applies only matching records. It does not supply a missing reviewer
name, certify independent inspection, verify geometry or approve a scientific release.
After rendering, open `index.html#apply-ai-proposals-ACTION_ID` to apply matching
proposals once, choosing a unique action ID. For recorded approvals, use
`index.html#approve-recorded-DECISION_ID`, with the exact `decision_id` from
`user-decisions.json`. The approval action requires both a matching AI proposal
(label and exact notes) and matching image hashes. An optional `action_scope` list
limits it to the listed category/contract IDs. Each action is applied once per
browser storage state and URL hash, then the hash is removed. Reopening the same
action URL preserves subsequent edits. Record explicit authorization before using
an approval action; ordinary proposal prefill leaves eligibility pending.

Optional `proposed_pixel_geometry` contains canvas vertices for `crossing`,
`approach_a` and `approach_b`; loading it never verifies the geometry.
Regenerate the viewer after adding proposals:

```sh
python scripts/prepare_imagery_review.py --out tmp/imagery-review --render-only
```

Review answers are saved in this browser's local storage. Back up answers before
moving browsers or clearing storage. The CSV export requires a decision and notes
for every row in that category and preserves all IDs and frozen splits. Rejected
rows remain in the sheet. Human review exports are inputs to the existing
[road](new-roads.md) and [bridge](bridges.md) experiments. They do not replace
held-out evaluation or the separate [scientific release decision](map-integration.md).
Keep downloaded evidence alongside exported reviews. The output directory is
ignored by Git; preserve it separately if the evidence is to be shared or archived.

## Earth Engine for the subsequent experiment run

Independent Wayback retrieval does not require Google credentials. The subsequent
Sentinel-2 experiment does. Register an enabled Cloud project through
[Earth Engine configuration](https://console.cloud.google.com/earth-engine/configuration),
then authenticate locally:

```sh
python -c "import ee; ee.Authenticate(force=True, auth_mode='localhost')"
earthengine set_project YOUR_PROJECT_ID
python -c "import ee; ee.Initialize(project='YOUR_PROJECT_ID'); print(ee.Number(1).getInfo())"
```

The test should print `1`. Set `GHOSTWATCH_GEE_PROJECT=YOUR_PROJECT_ID` in `.env`
or the process environment to select the project in GhostWatch. The shared
initializer in `calibrate_classifier.py`, shared by the road/bridge experiment
runners and the approved-road pilot, uses an explicit `GHOSTWATCH_EE_KEY`
service-account key if supplied in the process environment (not merely `.env`).
Otherwise it uses `~/Desktop/leaves-ph/.ee-key.json` if present, then the saved
Earth Engine OAuth credentials. A non-placeholder `GHOSTWATCH_GEE_PROJECT` takes
precedence over the key's `project_id` or OAuth credentials' `quota_project_id`.
The placeholder `your-gee-project-id` is ignored; a missing project raises an error.
An invalid explicit or legacy key, or a service failure, does not silently switch
identities. No API key is needed for local OAuth. See Google's
[authentication guide](https://developers.google.com/earth-engine/guides/auth).

## Preliminary measurements while the full sample is incomplete

`scripts/approved_road_pilot.py` can measure roads whose exact images and proposed
labels were explicitly accepted by a named user. It validates frozen IDs, source
checksums and approval-to-image bindings before calling the existing Sentinel-2
road method with a fixed 500 m buffer and mean reducer. Thresholds come from
GhostWatch settings (`GHOSTWATCH_NDBI_CHANGE_THRESHOLD`,
`GHOSTWATCH_NDVI_CHANGE_THRESHOLD`, `GHOSTWATCH_BSI_CHANGE_THRESHOLD`); the committed
pilots used unchanged defaults. It preserves the tuning/evaluation split and
checkpoints finished measurements to `measurements.partial.csv`. Measurement-loop
failures also write `failure.json`; initialization failures occur before those
files are written. A failed output directory cannot be resumed or overwritten;
use a new directory for a fresh run.

```sh
python scripts/approved_road_pilot.py \
  --decision data/reviews/2026-12-07/user-decisions.json \
  --packet tmp/imagery-review-2026-12-07/packet.json \
  --as-of 2026-12-09 --out tmp/approved-road-pilot
```

The output directory must be unused. The report is `pilot.json`, with kind
`approved_road_pilot`, `release_artifact: false` and `publication_ready: false`.
It is not an official full-sample run and cannot be supplied to the release
validator. It does not fabricate reviews of pending rows or verified bridge
geometry. Held-out descriptive rates remain null where known-label denominators
are zero. Preserve accepted labels before predictions, keep future review proposals
blind to classifier output, and do not use held-out predictions to choose parameters.

`--parquet` defaults to `data/raw/dpwh/dpwh_projects.parquet` under the repository
root and must match the frozen manifest. `--as-of` defaults to today and rejects
future dates. The packet must have matching frozen sample/manifest hashes and
accepted image bytes under its own directory; metadata alone is insufficient.
The pilot writes `accepted-labels.json` and `user-decision.json` before imagery
initialization, and `measurements.csv` plus `pilot.json` on success. The report
records parameters, input/output hashes and code hashes. The script does not copy
the source packet or executed script into the output: retain those exact inputs
separately to preserve the run's provenance.

## Committed pilot-only evidence

The [2026-12-07 review batch](../../data/reviews/2026-12-07/README.md) retains 33 dated
pairs and 32 user-accepted AI proposals (21 roads and 11 bridges), with one wrong-city
source-point exclusion and 217 unresolved projects. Reference-gap exclusions remain
unadopted. Acceptance does not certify independent inspection or bridge geometry.
The [initial 12-road pilot](../../data/reviews/2026-12-07/road-pilot-2026-12-08/README.md)
has no known-label held-out examples. The
[expanded 21-road pilot](../../data/reviews/2026-12-07/road-pilot-2026-12-09/README.md)
detected 0/3 known built held-out roads and provides no absence-accuracy estimate.
Neither supports a broad release; production map data and thresholds are unchanged.

Historical `measurements.csv`, labels, decisions, `source-packet.json` and
`executed-pilot.py` are immutable hash-pinned evidence. Do not reformat the executed
source or rewrite a measured bundle to match current scripts; create a new bundle
for a new run. Ruff excludes the archived executed scripts. Original pixels, raw
queries and tiles remain in ignored `tmp/imagery-review-2026-12-07/`, while compact
metadata, URLs and hashes are tracked. Preserve that ignored directory separately;
rerunning retrieval is not a substitute for retaining the exact approved pixels.
