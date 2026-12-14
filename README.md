# GhostWatch

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Next.js 14](https://img.shields.io/badge/Next.js-14-black.svg)](https://nextjs.org/)

Satellite verification of public infrastructure: see whether it was built, from space.

### About this fork

This fork of [xmpuspus/ghostwatch](https://github.com/xmpuspus/ghostwatch) includes
new DPWH data published by [BetterGov.ph](https://bettergov.ph): the local snapshot
contains **267,292 contracts**. Refresh it with `python scripts/fetch_bettergov.py`;
the downloader verifies BetterGov's published SHA-256 before converting its schema.
The existing snapshot's original download date is not recorded; its checksum is in
[the category analysis](docs/category-expansion.md).

Infrastructure classification uses BetterGov's `componentCategories`, including
combined work types, rather than treating budget-program labels as infrastructure.
The fork's `/map` includes flood control, bridges, roads, buildings and facilities,
water provision and storage, and septage/sewerage plants. Additional classes load
on selection and show project locations, contract details and historical imagery
as **not assessed**. Flood-control satellite tiers remain separate; road and bridge
tiers require [reviewed evidence releases](docs/experiments/map-integration.md).
Source categories do not imply satellite verification.

On mobile, open the site menu and choose **Add to Home Screen**. Supporting browsers
offer an install prompt; Safari users get Share → Add to Home Screen instructions.
The Home Screen icon uses the existing favicon artwork, and the site opens in a
standalone window. Map data and imagery still require an internet connection.

The live-site description and screenshots below describe upstream Tulay Pinoy;
this fork's generated dataset and category coverage differ.

GhostWatch is an open-source tool. Point it at a government's infrastructure records and it cross-references each project against free Sentinel-2 satellite imagery, computing before/after spectral change to look for visible construction. It ships as a Python pipeline, a FastAPI backend, and a Next.js dashboard you can clone and run locally against the full 248,220-project Philippine DPWH dataset (PHP 6.38 trillion in contracts, 214,747 geolocated sites).

**Live: [tulaypinoy.ph](https://tulaypinoy.ph)** is a fully static build of this tool, deployed on Vercel with no backend, that maps where construction is visible from space and where it is not. It leads with flood control: the category at the centre of the Philippines' 2025 infrastructure-spending review, and the footprint 10m imagery can actually resolve. Every completed flood-control project is run through Sentinel-2 change detection. Where a finished project shows no construction signal it is marked no construction visible (480 sites, PHP 20.2 billion), shown in red next to the projects where construction is confirmed from space (549) and the wider DPWH record (46,034 projects mapped). Bridges are mapped alongside as context. A site with no visible construction is a prompt to look, never an accusation. The Python pipeline bakes the real record into static JSON the site reads off the edge.

<p align="center">
  <img src="docs/demo/tour.gif" alt="Tulay Pinoy live tour" width="800">
</p>

<p align="center"><em><a href="https://tulaypinoy.ph">tulaypinoy.ph</a>: completed DPWH flood-control projects checked from space, the ones with no construction visible marked in red, with on-demand historical imagery for every project.</em></p>

### What the satellite actually shows

At 10-meter resolution, free optical satellite picks up construction on large footprints (cleared ground, new built-up) but cannot resolve thin or small structures. As a plain built-or-not test it reads absent far too often: run as a binary check on completed flood-control projects, it returns no signal on two-thirds to four-fifths of them, because most flood-control work (concrete on an already-bare riverbank) barely moves the built-up index. So the map does not use that raw call. Every assessed flood-control project gets a continuous absence score, and only the strongest tail (completed projects where the built-up index actually held flat or fell) is shown in red as no construction visible: 480 of 21,356 assessed flood-control projects, about 2 percent, a deliberately conservative cut. The opposite tail, 549 projects showing clear new clearing and built-up, is marked construction visible; the rest is partial or inconclusive. No construction visible is a prompt to look, not a verdict: many of these sites were genuinely built but sit below what 10m can resolve, which is why every project also opens an on-demand historical before/after from the Esri World Imagery Wayback archive (2014 to today) to inspect by eye.

One more limit, and we measured it. The case gallery re-measures every site it shows. A second code path reads the same archive at the same 10m scale, over the same 500m circle and the same windows. On 42 completed flood-control sites the two passes picked the same tier 13 times. They agreed on the coarser question, whether any construction signal appeared at all, 24 times. The median gap between their built-up index deltas was 0.12, which covers three quarters of the 0.16 band the whole absence score spans.

So on a single site the tier is not a measurement but a reading, and a second careful pass can move it. Every case shows its own before and after image. The map states no verdict. A gallery card prints both tiers whenever they disagree. Read the aggregate as the finding, and any one marker as a place to go and look.

### Screenshots

| Interactive Map | Analytics Dashboard |
|:---:|:---:|
| ![Map view](docs/screenshots/map.png) | ![Dashboard](docs/screenshots/dashboard.png) |

| Satellite Case Studies | Methodology |
|:---:|:---:|
| ![Verify](docs/screenshots/verify.png) | ![Methodology](docs/screenshots/methodology.png) |

| The Nine Revoked Firms | The August 2026 Flood Districts |
|:---:|:---:|
| ![Contractors](docs/screenshots/contractors.png) | ![Floods](docs/screenshots/floods.png) |

<p align="center"><em>A remote-sensing instrument console: completed DPWH projects on a satellite basemap with no-construction-visible sites in red, presence and budget analytics, before/after spectral comparison, the full methodology, and the two accountability surfaces.</em></p>

---

## The Problem

Public contracts reported as complete without independent confirmation of construction represent a documented accountability gap across infrastructure programs. Manual field audits cost thousands of dollars per site and realistically cover less than 1% of active contracts. With PHP 6.38 trillion spread across 248,220 DPWH projects and only 11,161 contractors on record, the gap between reported and verifiable completion cannot be closed by inspection alone.

Sentinel-2 satellite imagery revisits every point on Earth every five days at 10-meter resolution, free of charge. GhostWatch automates what a field auditor does, comparing before and after, at the scale of a national infrastructure program.

> **Disclaimer:** Verification results are based on automated satellite analysis and may contain errors. A project shown with no visible construction is a statistical indicator that warrants further investigation; it is not a finding of fraud or irregularity. Construction of small structures, underground works, or projects completed outside the satellite acquisition window may not be detectable at 10-meter resolution. All source data is public record. Conclusions about individual projects must not be drawn without independent manual verification.

---

## How It Works

```mermaid
flowchart LR
    A[DPWH / CSV Source] --> B[Country Adapter]
    B --> C[248K Project Records]
    C --> D[Sentinel-2 Collector\nGoogle Earth Engine]
    D --> E[Spectral Indices\nNDBI · NDVI · BSI]
    E --> F[Change Classifier\n5 classes]
    F --> G{Completed +\nNo Change?}
    G -- Yes --> H[Flagged for Review]
    G -- No --> I[Construction Evidence]
    H --> J[Dashboard / API / CLI]
    I --> J
```

1. Load project records via a country adapter (Philippines, CSV generic, or custom)
2. Collect Sentinel-2 composites for the before and after periods via Google Earth Engine (scene-level cloud filter + per-pixel SCL cloud/shadow mask, median composite)
3. Compute NDBI, NDVI, and BSI from Sentinel-2 band reflectances
4. Calculate change metrics: `after_index − before_index` for each band
5. Classify the site: CONSTRUCTION_DETECTED, VEGETATION_CLEARED, PARTIAL_CONSTRUCTION, NO_CHANGE, or INSUFFICIENT_DATA
6. Flag for review: projects with `status=completed` + `NO_CHANGE` + confidence ≥ 0.70

---

## Contractors: the nine PCAB-revoked firms (`/contractors`)

On 1 September 2025, under Resolution 075 s. 2025, the Philippine Contractors Accreditation Board revoked the contractor licences of nine firms named at a Senate blue ribbon hearing. Those firms are still in the DPWH transparency record, holding 4,253 contracts worth PHP 199.4 billion. The `/contractors` surface puts the portfolio next to the satellite read at every completed flood-control site those firms built.

The join runs on the PCAB registration number inside the DPWH contractor string. It never uses the firm name, and never the record's own `[REVOKED]` marker. Two reasons. A registration number survives a rename and credits both partners in a joint venture. And the marker is a **current** registry status, stamped backward onto historical rows. DPWH applies it unevenly. Elite (49128) and YPR (45002) carry no marker, although PCAB revoked both.

The page leads not with the count but with the comparison. Across their assessed flood-control sites these nine firms show no construction at 1.65 percent, against 2.25 percent for every assessed site in the country. Construction is visible at 3.31 percent of theirs against 2.57 percent nationally. On this measure the satellite record for these firms is no worse than the national picture, and the counts are not evidence against them. Publishing the count without that sentence would be the accusation this project exists to avoid.

A revoked licence is an administrative act about a firm. It is not a finding about any project on the page, and the page says so in its own words before it lists anything.

## Floods: what was built where the water went (`/floods`)

PAGASA put the southwest monsoon over Ilocos, Cagayan Valley, Abra, Benguet and Zambales from 6 to 13 August 2026. PhilSA mapped the flood extent from Sentinel-1 radar. The `/floods` surface lists the 25 DPWH engineering districts inside that area. For each one it shows what the satellite sees at every completed flood-control site. A district only appears when a cited source names its province, so provinces that merely share a region with Abra stay off the page.

The overlap is geographic, and the page refuses the stronger reading out loud. Engineers build flood control to a return-period standard. A 200 mm day beats most of it by design, and a dike moves water downstream on purpose. So a flood near a completed project proves nothing about that project. These reads answer whether construction is visible, never whether it worked.

---

## Installation

```bash
git clone https://github.com/xmpuspus/ghostwatch
cd ghostwatch

# Python library + CLI
pip install -e .

# With web API (FastAPI + uvicorn)
pip install -e ".[web,dev]"

# Frontend (requires Node 20+)
cd web && npm install
```

Google Earth Engine satellite features require authentication:

```bash
earthengine authenticate
# Then set GHOSTWATCH_GEE_PROJECT in your .env
```

---

## Quick Start

```bash
# 1. Download 248K Philippine DPWH projects (pinned dataset revision, checksum-verified)
ghostwatch fetch --adapter philippines

# Downloading DPWH dataset from HuggingFace...
# Downloaded 23.2 MB to data/raw/dpwh/dpwh_projects.parquet
# Checksum verified (5b411cf3f112…)

# 2. Verify a single project location
ghostwatch verify 14.5995 120.9842 \
  --before 2022-01-01,2022-06-30 \
  --after 2023-01-01,2023-06-30 \
  --status completed

# {
#   "lat": 14.5995,
#   "lon": 120.9842,
#   "classification": "no_change",
#   "confidence": 0.847,
#   "flagged_for_review": true,
#   "flag_reason": "completed_no_satellite_change",
#   "metrics": {
#     "ndbi_change": 0.012,
#     "ndvi_change": -0.008,
#     "bsi_change": 0.003
#   },
#   "before_indices": {"ndbi": -0.143, "ndvi": 0.312, "bsi": -0.201},
#   "after_indices":  {"ndbi": -0.131, "ndvi": 0.304, "bsi": -0.198}
# }

# 3. Launch the web dashboard
ghostwatch serve           # API on :8000
cd web && npm run dev      # UI on :3000
```

---

## Live deployment: tulaypinoy.ph

[tulaypinoy.ph](https://tulaypinoy.ph) is a separate outcome from the local tool above: a **fully static** snapshot served by Vercel with no backend. The Python pipeline runs once at build time and bakes the real DPWH record plus satellite change-detection into static files the Next.js app reads directly. It leads with **flood control**, the category at the centre of the 2025 infrastructure-spending review and the one whose footprints 10m imagery can resolve; bridges are mapped alongside as context.

```bash
# 1. Classify completed projects against Sentinel-2 (Google Earth Engine).
#    Batched, per-project before/after windows; writes the change deltas + class.
GHOSTWATCH_EE_KEY=/path/to/ee-key.json python3 scripts/calibrate_classifier.py \
    --category "flood control and drainage" --out data/classified/flood_control.csv

# 2. Bake the static dataset (real DPWH parquet + classification -> static JSON).
#    The committed classification lives at data/classification/flood_control.csv
#    (the default), so a plain run reproduces the live site's data.
python3 scripts/bake_projects.py
#   -> web/public/data/{highlights,context,overview,charts}.json  (+ manifest)

# 3. Validate the bake (same gate CI runs before any deploy).
python3 scripts/validate_data.py

# 4. Build the static export and deploy.
cd web && npm run build    # output: 'export' -> web/out/
vercel deploy --prod       # or push to main (git auto-deploy, rootDir=web)
```

The frontend ([`web/`](web/)) is the same dashboard as the local tool, switched to `output: 'export'` and reading `/data/*` instead of the API. `web/vercel.json` adds the security headers and edge caching. No mock data is used anywhere: every published number is recomputed from the DPWH parquet, and every marker comes from real Sentinel-2 change-detection. A site with no visible construction is a prompt to look, never an accusation. See [`scripts/calibrate_classifier.py`](scripts/calibrate_classifier.py) and [`scripts/bake_projects.py`](scripts/bake_projects.py).

The baked files are public and documented: [`docs/DATA.md`](docs/DATA.md) is the data dictionary, with `curl` commands to pull every dataset the site renders and a per-file sha256 manifest to verify downloads. Any project deep-links as `https://tulaypinoy.ph/map?id=<contractId>`.

---

## Experimental category workflows

The [bridge crossing experiment](docs/experiments/bridges.md) provides sample
preparation, independent label and polygon review, dated Sentinel-2 measurements
with NDWI, and held-out evaluation. The [new-road experiment](docs/experiments/new-roads.md)
uses the same review and artifact-validation contracts. The frozen samples remain
unchanged. The [real imagery review and pilot](data/reviews/2026-12-07/README.md)
records 32 user-accepted AI proposals (21 roads, 11 bridges), one source-location
exclusion and 217 unresolved projects. The expanded live road pilot detected none
of three known built held-out roads; it does not support a broad release. These
acceptances do not certify independent inspection or bridge geometry. Full-sample
runs and scientific release decisions remain pending; production map data and
thresholds are unchanged. See [category expansion](docs/category-expansion.md) for scope.

Use the [imagery review guide](docs/experiments/imagery-review.md) for the optional
`pip install -e '.[review]'` dependencies, local Wayback viewer, exact-point date
searches and Earth Engine OAuth setup. Wayback retrieval also requires `curl` on PATH
and does not require Google credentials.

The [reviewed release workflow](docs/experiments/map-integration.md) links accepted
experiment evidence to explicit release decisions, coordinated bake previews and
rollback. Without a release, the bake uses the existing flood-control mapping and bridge
context. Real approved road/bridge releases remain pending; the presence of the
integration code enables no tiers. Release bakes require the current flood CSV and
complete active releases to preserve existing assessments.

---

## Real-World Examples

### Verify a single project location

```bash
ghostwatch verify 10.3157 123.8854 \
  --before 2021-06-01,2021-12-31 \
  --after  2022-06-01,2022-12-31 \
  --status completed \
  --output result.json
```

```json
{
  "lat": 10.3157,
  "lon": 123.8854,
  "classification": "construction_detected",
  "confidence": 0.783,
  "flagged_for_review": false,
  "flag_reason": "construction_detected",
  "metrics": {
    "ndbi_change": 0.187,
    "ndvi_change": -0.241,
    "bsi_change": 0.134
  }
}
```

### Fetch Philippine DPWH data (248K projects)

```bash
ghostwatch fetch --adapter philippines --output data/raw

# Downloading DPWH dataset from HuggingFace...
# Downloaded 47.3 MB to data/raw/dpwh_projects.parquet
# Raw dataset: 248,220 rows, 24 columns
# Mapped columns: {project_id: contractId, title: description, ...}
# Parsed 248,220 records, skipped 18
```

### Launch the full web dashboard

```bash
# Terminal 1: API
ghostwatch serve --host 0.0.0.0 --port 8000

# Terminal 2: Frontend
cd web && npm run dev
# Open http://localhost:3000
```

Or with Docker:

```bash
docker-compose up
# API: http://localhost:8000
# UI:  http://localhost:3000
```

### Regional analysis via Python API

```python
from pathlib import Path
from ghostwatch.adapters.philippines import PhilippinesAdapter

adapter = PhilippinesAdapter()
df = adapter.parse(Path("data/raw/dpwh/dpwh_projects.parquet"))

# Completed projects grouped by region (satellite flags come from the
# verification pipeline, not the raw record, see scripts/calibrate_classifier.py)
completed = df[df["status"] == "completed"]

by_region = (
    completed.groupby("region")
    .agg(
        completed_count=("project_id", "count"),
        completed_budget=("contract_amount", "sum"),
    )
    .sort_values("completed_count", ascending=False)
)
print(by_region.head(5))
```

---

## Web UI

GhostWatch ships a Next.js 14 frontend with five views, all dark-themed.

| Page | Path | Description |
|------|------|-------------|
| **Hero** | `/` | Landing page with animated project counters, satellite background, and call to action |
| **Map** | `/map` | Interactive map with category and tier filters, context counts and historical imagery; New roads appears only when released road records exist |
| **Verify** | `/verify` | Before/after Sentinel-2 slider, spectral index bars, classification and confidence scoring |
| **Dashboard** | `/dashboard` | Regional breakdown: no-construction-visible counts, total budget, and not-visible rate by region and project type |
| **Methodology** | `/methodology` | Spectral index formulas, classification thresholds, and confidence scoring |

---

## Satellite Methodology

GhostWatch uses Sentinel-2 Level-2A (surface reflectance) composites via Google Earth Engine. Each composite is the median of acquisitions within a 90-day window, filtered to scenes with less than 20% cloud cover, with per-pixel cloud-shadow/cloud/cirrus masking from the Scene Classification Layer applied on top (`GHOSTWATCH_SATELLITE_SCL_MASK`, on by default; the currently-published tulaypinoy.ph dataset was computed with scene-level filtering and the median composite). A 500-meter buffer is the library default applied around each project coordinate before computing band statistics; the live tulaypinoy.ph deploy uses a tighter 100-meter buffer.

### Spectral indices

| Index | Formula | What it measures |
|-------|---------|-----------------|
| **NDBI** | `(SWIR − NIR) / (SWIR + NIR)` | Impervious surfaces: concrete, asphalt, roofing. Increases when built-up area expands. |
| **NDVI** | `(NIR − Red) / (NIR + Red)` | Vegetation density. Decreases when land is cleared or paved. |
| **BSI** | `((SWIR + Red) − (NIR + Blue)) / ((SWIR + Red) + (NIR + Blue))` | Exposed bare earth. Elevated during site clearing and excavation. |

### Change classification

Change is computed as `after_index − before_index`. Default thresholds (configurable via `ghostwatch.yaml`):

| Class | Trigger | Confidence |
|-------|---------|------------|
| `construction_detected` | NDBI delta > 0.10 AND NDVI delta < −0.15 | Average of scaled NDBI + NDVI magnitudes; +0.15 if BSI also elevated |
| `vegetation_cleared` | NDVI delta < −0.15 AND NDBI delta ≤ 0.10 | Scaled NDVI magnitude × 0.70 |
| `partial_construction` | NDBI delta > 0.10 OR sub-threshold signals present | Scaled magnitude × 0.50 |
| `no_change` | All deltas below thresholds | 1.0 − max(abs(NDBI delta), abs(NDVI delta)) |
| `insufficient_data` | NDBI or NDVI is null/NaN | 0.0 |

### Flag-for-review logic

A project is flagged for review when all three conditions hold:

1. Reported `status` is `"completed"`
2. Classification is `no_change` (or `vegetation_cleared`, or `partial_construction` with confidence < 0.30)
3. Satellite data is available (not `insufficient_data`)

The confidence threshold for `no_change` flags defaults to 0.70. This intentionally excludes borderline cases where cloud cover or acquisition timing limits data quality.

---

## How It Compares

| Capability | GhostWatch | Manual audit | OpenStreetMap | EODAG / GEE community |
|---|---|---|---|---|
| Scale | 248K projects automated | < 1% by hand | Community-mapped, incomplete | Generic data access, no analysis |
| Cost per site | Near-zero (GEE free tier) | $500 to $5,000 | Volunteer hours | API cost only |
| Satellite analysis | Built-in (NDBI, NDVI, BSI) | Field inspection | None | Bring your own |
| Before/after comparison | Automated 90-day composites | Manual photography | None | Manual |
| Philippines DPWH (248K) | Pre-built adapter | Spreadsheet import | Partial | None |
| Construction classification | 5-class + confidence score | Expert judgment | None | None |
| Flag-for-review logic | Threshold-based, configurable | Human judgment | None | None |
| Open source | MIT | N/A | ODbL | MIT / Apache |

---

## CLI Reference

### `ghostwatch verify LAT LON`

Verify a single coordinate via satellite analysis.

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `LAT` | float | required | Latitude of project site |
| `LON` | float | required | Longitude of project site |
| `--before` | `START,END` | required | Before period (`YYYY-MM-DD,YYYY-MM-DD`) |
| `--after` | `START,END` | required | After period (`YYYY-MM-DD,YYYY-MM-DD`) |
| `--status` | str | `""` | Reported project status (drives flag logic) |
| `--config` | path | None | Path to `ghostwatch.yaml` override |
| `--output` | path | None | Write JSON result to file (default: stdout) |

### `ghostwatch fetch`

Download project data using a country adapter.

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `--adapter` | str | `philippines` | Data adapter (`philippines`; bring-your-own CSV via the Python `CSVAdapter`, see below) |
| `--output` | path | `data/raw` | Directory to write downloaded data |

### `ghostwatch serve`

Start the FastAPI web API.

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `--host` | str | `0.0.0.0` | Bind host |
| `--port` | int | `8000` | Bind port |
| `--reload` | flag | false | Enable uvicorn auto-reload |

---

## Python API

```python
from ghostwatch import (
    SatelliteCollector,
    classify_change,
    is_ghost_project,
    ChangeClass,
    compute_ndbi,
    compute_ndvi,
    compute_bsi,
    compute_change_metrics,
)
from ghostwatch.config import get_settings

settings = get_settings()

# Collect satellite composites for a project location
collector = SatelliteCollector(settings)
result = collector.verify_project(
    lat=14.5995,
    lon=120.9842,
    before_start="2022-01-01",
    before_end="2022-06-30",
    after_start="2023-01-01",
    after_end="2023-06-30",
)

# Compute index deltas
metrics = compute_change_metrics(result["before_indices"], result["after_indices"])

# Classify the site
classification, confidence = classify_change(
    ndbi_change=metrics["ndbi_change"],
    ndvi_change=metrics["ndvi_change"],
    bsi_change=metrics["bsi_change"],
)

# Check flag status
flagged, reason = is_ghost_project(
    status="completed",
    classification=classification,
    confidence=confidence,
)

print(classification.value, confidence, flagged, reason)
# no_change 0.847 True completed_no_satellite_change
```

### Compute indices directly

```python
from ghostwatch import compute_ndbi, compute_ndvi, compute_bsi

# Sentinel-2 band reflectances (0–1 scale)
ndbi = compute_ndbi(swir=0.28, nir=0.21)                        # 0.143
ndvi = compute_ndvi(nir=0.21, red=0.08)                         # 0.451
bsi  = compute_bsi(swir=0.28, red=0.08, nir=0.21, blue=0.04)   # 0.087
```

### Parse and analyze DPWH data

```python
from pathlib import Path
from ghostwatch.adapters.philippines import PhilippinesAdapter

adapter = PhilippinesAdapter()
df = adapter.parse(Path("data/raw/dpwh_projects.parquet"))

# Schema: project_id, title, contractor, contract_amount, fund_source,
#         district, region, latitude, longitude, status, start_date,
#         target_completion, project_type, program_name, infra_year,
#         progress, has_satellite_image, source

print(f"{len(df):,} projects")
print(f"{df['latitude'].notna().sum():,} with coordinates")
print(f"{df['contractor'].nunique():,} unique contractors")
print(f"PHP {df['contract_amount'].sum():,.0f} total budget")
# 248,220 projects
# 214,747 with coordinates
# 11,161 unique contractors
# PHP 6,380,000,000,000 total budget
```

---

## Adapters

GhostWatch normalizes project records from any source into a common schema via adapters.

### Philippines (DPWH)

Downloads `bettergovph/dpwh-transparency-data` from HuggingFace and normalizes 248,220 DPWH project records. Handles column name variants across dataset versions, region/province extraction from structured location fields, status normalization, and project-type classification from title keywords.

```bash
ghostwatch fetch --adapter philippines --output data/raw
```

```python
from ghostwatch.adapters.philippines import PhilippinesAdapter
import asyncio
from pathlib import Path

adapter = PhilippinesAdapter()
path = asyncio.run(adapter.fetch(Path("data/raw")))
df = adapter.parse(path)
```

### CSV Generic

For any country: provide a CSV or Parquet file with a column mapping.

```python
from ghostwatch.adapters.csv_generic import CSVAdapter

adapter = CSVAdapter(column_map={
    "project_id":      ["id", "contract_no"],
    "latitude":        ["lat", "y"],
    "longitude":       ["lng", "lon"],
    "status":          ["status", "project_status"],
    "contract_amount": ["budget", "amount"],
})
df = adapter.parse(Path("my_projects.csv"))
```

### Custom adapter

Subclass `BaseAdapter` and implement `fetch()` and `parse()`:

```python
from ghostwatch.adapters.base import BaseAdapter
import pandas as pd
from pathlib import Path

class MyCountryAdapter(BaseAdapter):
    name = "mycountry"

    async def fetch(self, output_dir: Path) -> Path | None:
        # Download raw data, return local path
        ...

    def parse(self, filepath: Path) -> pd.DataFrame:
        # Return DataFrame with standard schema columns
        ...
```

---

## Configuration

Settings load from environment variables (`GHOSTWATCH_` prefix), `.env`, or a `ghostwatch.yaml` overlay. All values are validated by Pydantic Settings at startup.

### ghostwatch.yaml

```yaml
# Spectral thresholds
ndbi_change_threshold: 0.10
ndvi_change_threshold: 0.15
bsi_change_threshold: 0.10
ghost_confidence_threshold: 0.70

# Google Earth Engine
gee_project: "your-gee-project-id"
satellite_buffer_meters: 500
satellite_cloud_threshold: 20
satellite_date_buffer_days: 90

# Directories
data_dir: "data"
```

Pass a config override to any CLI command:

```bash
ghostwatch verify 14.5995 120.9842 \
  --before 2022-01-01,2022-06-30 \
  --after  2023-01-01,2023-06-30 \
  --config ghostwatch.yaml
```

### Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `GHOSTWATCH_GEE_PROJECT` | `""` | Google Earth Engine project ID; overrides the key/quota project in the shared experiment initializer |
| `GHOSTWATCH_EE_KEY` | unset | Service-account JSON path for calibration, road/bridge experiments and the approved-road pilot; process environment only |
| `GHOSTWATCH_NDBI_CHANGE_THRESHOLD` | `0.10` | Minimum NDBI delta for built-up detection |
| `GHOSTWATCH_NDVI_CHANGE_THRESHOLD` | `0.15` | Minimum NDVI delta for vegetation change |
| `GHOSTWATCH_BSI_CHANGE_THRESHOLD` | `0.10` | Minimum BSI delta for bare-soil signal |
| `GHOSTWATCH_GHOST_CONFIDENCE_THRESHOLD` | `0.70` | Confidence floor for the no-change review flag |
| `GHOSTWATCH_SATELLITE_BUFFER_METERS` | `500` | Buffer radius around project coordinate |
| `GHOSTWATCH_SATELLITE_CLOUD_THRESHOLD` | `20` | Maximum scene cloud cover percentage |
| `GHOSTWATCH_DATA_DIR` | `data` | Root data directory |

The shared calibration/experiment initializer uses `GHOSTWATCH_EE_KEY` when set,
otherwise `~/Desktop/leaves-ph/.ee-key.json` if present, then saved Earth Engine OAuth
credentials. It requires an enabled project from `GHOSTWATCH_GEE_PROJECT`, the key's
`project_id` or OAuth's quota project, in that order; the placeholder
`your-gee-project-id` is ignored. Credential and service failures propagate without
switching identities. See the [authentication details](docs/experiments/imagery-review.md#earth-engine-for-the-subsequent-experiment-run).

---

## Repository Structure

```
ghostwatch/
├── ghostwatch/                  # Python library (pip-installable)
│   ├── __init__.py              # Public API exports
│   ├── cli.py                   # CLI: verify, fetch, serve
│   ├── config.py                # Pydantic Settings (GhostWatchSettings)
│   ├── core/
│   │   ├── classifier.py        # ChangeClass, classify_change(), is_ghost_project()
│   │   ├── collector.py         # SatelliteCollector: GEE integration
│   │   ├── indices.py           # compute_ndbi(), compute_ndvi(), compute_bsi()
│   │   └── exporter.py          # GEE thumbnail URLs + image downloads
│   └── adapters/
│       ├── base.py              # BaseAdapter abstract class
│       ├── philippines.py       # DPWH 248K project adapter
│       └── csv_generic.py       # Generic CSV/Parquet adapter
├── api/                         # FastAPI backend
│   ├── main.py                  # App factory, CORS, startup
│   ├── config.py                # API settings
│   └── routers/                 # Route handlers (projects, verify, analytics)
├── web/                         # Next.js 14 frontend
│   └── src/
│       ├── app/                 # App Router pages
│       ├── components/          # Map, before/after slider, charts
│       ├── lib/                 # API client, utilities
│       └── types/               # TypeScript types
├── data/
│   ├── raw/                     # Downloaded source data (Parquet)
│   ├── processed/               # Normalized, enriched Parquet
│   └── demo/                    # Generated satellite tiles + verifications
├── tests/                       # pytest test suite
├── scripts/                     # Data pipeline scripts
├── docs/screenshots/            # README screenshots
├── ghostwatch.yaml              # Default configuration
├── pyproject.toml               # Build config, dependencies, ruff
└── docker-compose.yml           # API + frontend containers
```

---

## Data Sources

| Source | Description | Access |
|--------|-------------|--------|
| **DPWH Transparency Data** | 248,220 Philippine DPWH infrastructure contracts with coordinates, contractors, amounts, and dates | [bettergovph/dpwh-transparency-data](https://huggingface.co/datasets/bettergovph/dpwh-transparency-data) on HuggingFace |
| **Sentinel-2 Level-2A** | ESA multispectral imagery, 10-meter resolution, ~5-day revisit, surface reflectance | Google Earth Engine (`COPERNICUS/S2_SR_HARMONIZED`) |
| **Google Earth Engine** | Cloud-based geospatial analysis, composite generation, band math, export | [earthengine.google.com](https://earthengine.google.com) (free for research) |

All data used by GhostWatch is publicly available. No proprietary or restricted datasets are required.

---

## Disclaimer

Verification results produced by GhostWatch are based on automated analysis of publicly available satellite imagery. Results may contain errors due to cloud cover, satellite acquisition timing, project scale relative to 10-meter resolution, or mismatched coordinate data. A project shown with no visible construction is a statistical indicator that warrants further investigation; it is not a finding of fraud or irregularity. Conclusions about individual projects or contractors must not be drawn without independent manual verification. All source data (DPWH records, Sentinel-2 imagery) is public record.

---

## Development

```bash
# Install with dev dependencies
pip install -e ".[web,dev]"

# Run tests
pytest tests/ -v

# Lint + format
ruff check --fix .
ruff format .

# Frontend
cd web
npm install
npm run dev       # Development server on port 3000
npm run build     # Production build
npm run lint      # ESLint
npm test          # Map category/tier selection checks

# Full stack (Docker)
docker-compose up --build
```

### Running tests

```bash
pytest                              # All tests
pytest tests/test_classifier.py -v  # Change classification logic
pytest tests/test_indices.py -v     # Spectral index computation
pytest tests/test_assessment_release.py -v  # Release validation, bake, promotion and rollback
pytest --cov=ghostwatch tests/      # With coverage
```

---

## License

MIT. See [LICENSE](LICENSE).

---

*GhostWatch is a research and transparency tool. It does not make legal or criminal determinations. Statistical indicators derived from satellite imagery may have legitimate explanations and require ground verification before conclusions can be drawn.*
