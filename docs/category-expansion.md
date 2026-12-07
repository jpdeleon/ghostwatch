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

Completed contracts with coordinates in the DPWH list (bettergov copy, downloaded
2026-11-03), grouped by `componentCategories` and keywords in the description. Keyword
groups overlap and are estimates.

| Work type | Visible? | Completed | Value |
|---|---|---:|---:|
| New roads on open land (bypass, diversion, road opening) | Yes | ~14,000 | ~₱530B |
| Ports, wharves, causeways, reclamation | Yes | to count | |
| Airports and runways (new or extensions) | Yes, not resurfacing | 463 | ₱23B |
| Small water-impounding dams and reservoirs | Yes | ~180 | small |
| Large buildings on empty lots (hospitals, evacuation centres) | Sometimes | ~1,800 evacuation centres | ₱25B |
| Road widening | Weak | ~4,900 | ₱271B |
| Concreting an existing gravel road | Barely | ~16,900 | ₱274B |
| Multi-purpose halls and school buildings | Mostly no | ~54,000 | ~₱440B |
| Repair, rehabilitation, maintenance, retrofit | No | ~40,000 | ~₱1T |
| Water pipelines and water systems | No | ~2,700 | ₱24B |

Values are full contract budgets and are not added across rows.

The port count is left open on purpose: a plain match on "port" also hits words like
"support" and "transport", so it needs a word-boundary match and a manual sample.

## Suggested order

1. **New roads.** Largest pool with a real signal. Run
   `scripts/calibrate_classifier.py` on about 150 completed new-road contracts first, the
   same test that set the flood-control cut, and add the category only if the detection
   rate holds up. Limit: DPWH records each road as one point, not a line, so the check
   sees only the stretch inside the buffer and long roads may read inconclusive.
2. **Ports and causeways, impounding dams, runways.** Small sets, strongest signal.
   Water-to-land changes need a water index (NDWI) next to NDBI. A completed port or dam
   with no change would be a strong lead.
3. **Buildings.** Use the high-resolution Esri Wayback comparison the site already has,
   for human review, not automated Sentinel-2 scoring.
4. **Skip** repairs, maintenance, concreting existing roads and pipelines: they would
   only add inconclusive markers.

As with flood control, a site with no visible change is a prompt to look closer, never
proof a project is missing.
