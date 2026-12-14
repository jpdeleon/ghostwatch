# Which other DPWH categories are visible from space

The map checks flood control with Sentinel-2 and shows bridges as context. This note
looks at which other DPWH work types leave a change that free 10m imagery can see,
and suggests an order for adding them.

## What 10m imagery can see

One Sentinel-2 pixel is 10 x 10 m. The classifier compares built-up (NDBI), vegetation
(NDVI) and bare-soil (BSI) indices before and after a project. A change registers only
when it is large and new:

- **Visible:** open land becoming pavement or concrete over a wide strip or block (new
  road alignments, new runways), and water becoming land or the reverse (reclamation,
  causeways, new impounding reservoirs).
- **Not visible:** repairs, rehabilitation, maintenance, retrofit, resurfacing or
  concreting an existing road, underground pipes, and most single buildings (a
  multi-purpose hall covers 2-6 pixels, usually beside existing structures).

## Candidates

The counts below were reproduced on 2026-12-07 from the local bettergov-derived
`data/raw/dpwh/dpwh_projects.parquet` (267,292 total records). Its SHA-256 is
`ccccb656c19aff648e5d3d2b46e80b9ac924c4af2b955cc5cd2e553c9747da39`.
The original download date is not recorded. This identifies the analyzed snapshot;
a later download may produce different totals.

`scripts/category_candidates.py` selects status exactly `completed` after stripping
and case normalization, and numeric, nonzero coordinates within latitude/longitude
bounds. This leaves 188,941 contracts. It matches case-insensitive description regexes
listed in `KEYWORDS`; only the new-road shortlist also requires the component category
to equal `Roads`. Rows overlap, and values are full contract budgets, never sums across
rows. Non-numeric budgets are omitted from the sum.

| Keyword pool | Contracts | Full budgets (₱B) |
|---|---:|---:|
| New-road shortlist | 2,286 | 173.29 |
| Ports / wharves / causeways / breakwaters | 139 | 7.08 |
| Airports / runways | 596 | 31.38 |
| Impounding dams / reservoirs | 52 | 1.15 |
| Evacuation centres | 1,786 | 24.95 |
| Road widening | 7,379 | 353.93 |
| Concreting | 18,476 | 309.02 |
| Multi-purpose halls / school buildings | 53,175 | 411.70 |
| Repair / rehabilitation / maintenance / retrofit | 46,587 | 1,295.99 |
| Pipelines / water systems | 2,237 | 17.65 |

These are keyword pools, not counts of verified new construction or detectable sites.
For example, airport matches include repairs; concreting does not establish whether
the road was gravel; an evacuation-centre match does not establish an empty lot.
The ports/causeways pool (`ports_causeways`) is narrower than a keyword match. A
whole-word `port` alone matches 987 contracts, mostly roads named after or leading
to a port (`... Port Road`, `access road leading to ... seaport`). The selector
requires the structure (port, seaport, fish/feeder/RoRo/cruise port, wharf,
causeway, breakwater, jetty, reclamation) to be the object of `construction of ...`
within the same clause, and drops the clause if it names a road, building, facility,
school, bridge, drainage, revetment, or uses `along`, `leading` or `access`.
It checks through the next comma or semicolon, including words after the matched
structure name (so `port administration building` and `port by-pass road` drop out).
It strips the `Coastal Roads/Causeway for Environmental Protection/Conservation`
program label first, and excludes repair, rehabilitation, maintenance, retrofit,
resurfacing, upgrading and widening. This pool was recomputed on 2026-12-14 from
the same source snapshot. Of the 139 matches, 79 are Flood Control and
Drainage contracts (breakwaters and `shore protection/causeway` seawalls), so the
pool overlaps the flood-control tiers. Named ports can still produce false positives,
such as `construction of seawall at Tabogon Port`; every row needs review before imagery.

The conservative new-road shortlist matches whole-word `bypass` or `diversion`, or
`road` followed by whitespace and whole-word `opening`. It excludes descriptions
containing repair, rehab, maintenance, retrofit, resurfacing, reblocking, concreting,
widening, asphalt, overlay or improvement terms (including suffixes, as defined in
`EXISTING_WORK`). It may miss valid projects, and every candidate still needs human
review to confirm a new alignment on open ground.

Reproduce the table and export the shortlist:

```sh
python scripts/category_candidates.py --new-roads-out tmp/new-road-candidates.csv
```

Export the ports/causeways pool for review with `--ports-out tmp/port-candidates.csv`.

Review the exported descriptions and imagery, remove unsuitable rows, and save the
accepted IDs as `tmp/new-road-reviewed.csv` (retain the `contractId` header). Then run:

```sh
python scripts/calibrate_classifier.py --category Roads \
  --contract-ids tmp/new-road-reviewed.csv --sample 150 --out tmp/new-road-calibration.csv
```

The allowlist is applied before regional sampling; unknown or ineligible IDs and an
empty selection fail before contacting Earth Engine. The sample size is approximate
because allocation is per region. Running with `--category Roads` alone would include
repairs and resurfacing and must not be used for this experiment. Calibration also
requires a numeric `infraYear`, so remove candidates without one before approving
the allowlist. Earth Engine credentials are required to run the imagery step.

## Bridge assessment experiment

[The new-bridge proposal](bridge-assessment-proposal.md) covers a separate experiment
for completed new crossings, with reproducible keyword pools and independent imagery
review. The [executable bridge workflow](experiments/bridges.md) now prepares a
frozen 100-contract sample, validates reviewed crossing/approach polygons, measures
dated cloud-masked NDBI/NDVI/BSI/NDWI evidence and evaluates held-out rows. The
[real imagery review batch](../data/reviews/2026-12-07/README.md) records user acceptance
of 11 image-bound bridge AI proposals; independent inspection is not certified.
Verified geometry, crossing types, applicable widths and bridge measurements remain
pending. Its geometry and width parameters are hypotheses to validate before any
bridge tiers ship. Bridges remain context today.

The [new-road experiment](experiments/new-roads.md) also supplies frozen sampling,
independent labels, project-dated imagery and held-out evaluation. Use that workflow
for release evidence; the calibration allowlist above is an exploratory baseline.
The batch also records 21 accepted road proposals and an expanded live pilot with
0/3 detection on known built held-out roads. It retains 217 unresolved road/bridge
projects and one wrong-city source-point exclusion. This is pilot-only evidence,
not a completed full-sample evaluation or support for a broad road release.
The [reviewed release workflow](experiments/map-integration.md) now connects either
experiment to explicit scientific acceptance, per-project decisions, a coordinated
bake preview, promotion and rollback. Reports alone never activate tiers. No real
approved releases are included; without one, roads and bridges remain unassessed context.

## Suggested order

1. **New roads.** Start with the reviewed shortlist and allowlist command above.
   Compare predictions for about 150 completed contracts with independently reviewed
   before/after imagery before deciding whether to add colored tiers. The script's
   flag distribution alone is not a detection-accuracy measurement. Limit: DPWH
   records each road as one point, not a line, so the check sees only the stretch
   inside the buffer and long roads may read inconclusive.
2. **Ports and causeways, impounding dams, runways.** Small sets, strongest signal.
   Water-to-land changes need a water index (NDWI) next to NDBI. A completed port or dam
   with no change would be a strong lead.
3. **Buildings.** Use the high-resolution Esri Wayback comparison the site already has,
   for human review, not automated Sentinel-2 scoring.
4. **Skip** repairs, maintenance, concreting existing roads and pipelines: they would
   only add inconclusive markers.

As with flood control, a site with no visible change is a prompt to look closer, never
proof a project is missing.
