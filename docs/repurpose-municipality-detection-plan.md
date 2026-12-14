# Repurpose GhostWatch for Municipality-Level Change Detection

**Date**: 2026-07-07  
**Source codebase**: GhostWatch (commit `51dea53`)

---

## Summary

GhostWatch's core satellite infrastructure (GEE, Sentinel-2, spectral indices, batch processing, static deployment) is ~80% reusable for municipality-level change detection. The application layer (project-centric data model, adapter, classifier semantics, frontend rendering) is ~20% reusable and needs significant rewrite.

**Estimated effort**: 1-2 weeks for a solo developer familiar with the codebase.

---

## What Reuses Directly

| Component | File(s) | Reusability | Notes |
|-----------|---------|-------------|-------|
| GEE initialization & auth | `collector.py` | **High** | `ee.Initialize()`, service account handling — geometry-agnostic |
| Sentinel-2 cloud-masked composites | `collector.py` | **High** | `get_sentinel2_composite()` logic, cloud filtering, median reducer — works for any AOI |
| Band math (NDBI, NDVI, BSI) | `indices.py` | **Direct** | Pure scalar math, no changes needed |
| Change metric computation | `indices.py` | **Direct** | `compute_change_metrics()` — delta logic, no changes needed |
| GEE batch `reduceRegions` pattern | `calibrate_classifier.py` | **High** | Scales perfectly to ~1,500 municipality polygons in a handful of calls |
| Static JSON bake/export pattern | `bake_projects.py` | **Moderate** | Bake script structure reuses; output schema changes from GeoJSON points to polygon features |
| API data service structure | `services/data_service.py` | **Moderate** | Service layer pattern reuses; schema and queries change |
| Frontend dashboard layout | `web/src/app/dashboard/` | **Moderate** | Recharts components, stat ledger, filter controls reusable with new data |
| Framer Motion animations, dark theme | `web/src/app/globals.css` | **High** | "Sentinel Instrument" design system transfers directly |
| Static deployment pipeline | `vercel.json`, `next.config.mjs` | **Direct** | No changes needed |
| Docker configuration | `Dockerfile`, `docker-compose.yml` | **Direct** | No changes needed |

---

## What Needs Significant Work

### 1. Data Source — Municipality Boundaries (Low effort)

GADM or PSA municipality boundaries for the Philippines (~1,500 multipolygons). Freely available, one-time fetch.

**New file**: `ghostwatch/adapters/philippines_municipalities.py`

```python
class PhilippinesMunicipalityAdapter(BaseAdapter):
    name = "philippines_municipalities"
    # Fetch GADM boundaries, normalize to standard polygon GeoJSON
    # Columns: municipality_id, name, province, region, geometry
```

### 2. Temporal Strategy (Medium-High effort)

Projects have explicit before/after dates. Municipalities need a defined temporal comparison strategy.

Options:
- **Year-over-year**: Compare consecutive years (2022→2023→2024→2025)
- **Fixed baseline**: Compare all years against a baseline (e.g., 2020)
- **Sliding window**: 3-year rolling comparisons
- **Trend**: Per-polygon linear regression over all available years

**Recommendation**: Start with year-over-year. It's simplest to implement and interpret.

### 3. Change Semantics (Medium effort)

Current classifier is infrastructure-specific (NDBI↑ + NDVI↓ = construction). Municipality monitoring needs broader semantics:

| Change Type | Indices | Use Case |
|-------------|---------|----------|
| Urbanization / built-up increase | NDBI↑, NDVI↓ | New housing, commercial zones |
| Vegetation loss / deforestation | NDVI↓, BSI↑ | Mining, clearing, agriculture expansion |
| Flood risk / water body change | NDWI (new), MNDWI | Coastline erosion, floodplain change |
| Agricultural cycle | NDVI seasonal amplitude | Crop rotation, fallow detection |

**Option A**: Classify per-polygon into a small set of change classes (extends current classifier).  
**Option B**: Export raw index deltas as a multi-band change vector and let analysts interpret.  
**Option C**: Compute a single "change magnitude" score (e.g., Euclidean distance in index space).

**Recommendation**: Option A for the default view, with raw deltas available as detail drill-down.

### 4. GEE Batch Script (Medium effort)

Port `calibrate_classifier.py` to polygon geometry:

```python
# scripts/calibrate_municipalities.py
# ── Instead of point → buffer:
features = [
    ee.Feature(polygon_geom, {"mun_id": row.municipality_id})
    for row in municipalities.itertuples()
]
# ── Time windows: sequential years instead of before/after
for year in range(2018, 2025):
    before = f"{year}-01-01", f"{year}-06-30"
    after  = f"{year + 1}-01-01", f"{year + 1}-06-30"
    # ... same reduceRegions pattern
```

### 5. Backend Data Model (High effort)

Current schema is project-centric. New schema:

```python
# Old (project-centric)
project_id, title, contractor, contract_amount, status,
project_type, region, district, lat, lng,
verification_status, absence_score, change_class, ndbi_d, ndvi_d

# New (municipality-centric)
municipality_id, name, province, region,
geometry (GeoJSON polygon),
population, land_area,  # optional census data
changes: [
    {"from_year": 2023, "to_year": 2024, "ndbi_delta": 0.04, "ndvi_delta": -0.08,
     "bsi_delta": 0.02, "change_class": "urbanization", "confidence": 0.72},
    {"from_year": 2022, "to_year": 2023, ...},
    ...
]
```

### 6. Frontend Map Rendering (High effort)

Current: Point markers (`CircleMarker` per project, tier-colored).

New: Polygon overlay with:
- **Choropleth** — fill color by change magnitude or class
- **Hatch/dot overlay** — avoid obscuring basemap
- **Click drill-down** — single municipality detail with time-series chart
- **Year slider** — scrub through time to see change progression
- **Region/province grouping** — hierarchical navigation

Map layers needed:
- Municipality boundaries (Polygon/MultiPolygon)
- Change heatmap (continuous color scale)
- Toggle between change classes (urbanization, vegetation loss, etc.)
- Optional: satellite basemap overlay for visual inspection

### 7. Frontend Detail View (High effort)

Current: Before/after slider + spectral bars per project.

New per-municipality view:
- **Time-lapse** — animated sequence of index maps across years
- **Time-series chart** — NDBI, NDVI, BSI plotted over 5-10 time points
- **Change breakdown** — area estimates per change class in hectares/km²
- **Snapshot export** — download change report as image or CSV

### 8. Frontend Page Structure (Medium effort)

```diff
 web/src/app/
-  map/page.tsx         # → municipalities/page.tsx (choropleth map)
+  change-map/page.tsx  # New: interactive choropleth with year scrubber
-  verify/page.tsx      # Per-project case studies → per-municipality detail
+  municipality/[id]/page.tsx  # Dynamic route for municipality detail
-  dashboard/page.tsx   # Project analytics → change analytics
+  trends/page.tsx      # New: regional change trends, top movers
  methodology/page.tsx  # Update methodology for polygon-based change detection
```

---

## Suggested Architecture

```
Municipality boundaries (GADM GeoJSON)
  → PhilippinesMunicipalityAdapter.fetch()
    → Normalized polygon DataFrame
      → scripts/calibrate_municipalities.py (GEE batch, reduceRegions per year)
        → per-municipality index time-series CSV
          → scripts/bake_municipalities.py
            → web/public/data/
                municipalities.json  — polygon geometries + metadata
                changes.json        — per-municipality change records
                trends.json         — regional aggregation
                manifest.json       — build provenance
              → Next.js static export → Vercel deploy
```

---

## Implementation Order

| Phase | Tasks | Effort | Milestone |
|-------|-------|--------|-----------|
| **0. Planning** | Define temporal strategy, choose municipality boundary source, decide change classes | 1 day | Decision doc |
| **1. Data pipeline** | `MunicipalityAdapter`, `calibrate_municipalities.py`, `bake_municipalities.py` | 3-4 days | Static JSON generated |
| **2. Backend API** | New data schema, updated data service, polygon endpoints | 1-2 days | API serves municipality data |
| **3. Frontend map** | Choropleth overlay, year scrubber, region drill-down, tile layer switch | 3-4 days | Interactive map works |
| **4. Frontend detail** | Municipality detail page, time-series chart, change summary | 2-3 days | Full drill-down works |
| **5. Polish** | Methodology update, README, demo GIF, deploy | 1 day | Live |

**Total**: ~12-15 days

---

## Decisions Needed Before Starting

1. **Boundary source**: GADM (global, permissive license) vs PSA (Philippine official) vs PhilGIS
2. **Temporal strategy**: Year-over-year? Fixed baseline? Rolling window?
3. **Change classes**: What change types matter? Urbanization only, or vegetation loss, flooding, etc.?
4. **Indices**: NDBI/NDVI/BSI only, or add NDWI (water), NBR (burn), EVI (enhanced vegetation)?
5. **Reducer strategy**: Mean per polygon, or percentile (p50/p85) to reduce outlier sensitivity?
6. **Minimum polygon area**: Some municipalities are tiny (<1 km²) — set a minimum effective area?
7. **Separate project or fork**: New repo, or add as a subdirectory/module in GhostWatch?
