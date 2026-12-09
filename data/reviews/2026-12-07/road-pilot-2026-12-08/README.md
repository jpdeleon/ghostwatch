# Preliminary live road measurements

Reviewer **jerome** explicitly accepted the 18 image-bound AI proposals before
these predictions were computed. Twelve proposals are roads. This pilot measured
those twelve with the existing 500 m point-buffer method and default thresholds;
it does not certify a complete frozen-sample experiment or an assessment release.
The remaining sample reviews are incomplete, and bridge geometry is unverified.

Eleven roads returned usable Sentinel-2 measurements: seven raw `no_change` signals
and four `partial_construction` signals. One road abstained because its full before
window precedes the collection's availability. A no-change signal over a 500 m
buffer does not establish absent road construction. Production thresholds and
public map data remain unchanged.

The single held-out road has an accepted `cannot_tell` label. There are **zero
known-label held-out examples**, so all detection/absence accuracy denominators are
zero and rates remain null. No measured accuracy or scientific acceptance is claimed.
The eleven other roads are tuning rows; their outcomes cannot substitute for held-out
validation. No parameters were changed using these predictions.

`measurements.csv` contains the actual project-window index deltas, clear-pixel
counts, abstentions and raw classes. `pilot.json` records configuration, input/output
hashes, source code hashes and limitations. `user-decision.json` and
`accepted-labels.json` preserve the decisions and frozen labels used. The latter
retains the original sample's pending review fields; explicit acceptance is in the
separate user decision, rather than an invented completed independent review sheet.
`executed-pilot.py` preserves the exact script version used, including its recorded
hash; subsequent changes to the script in `scripts/` do not change this run.

This bundle intentionally uses `kind: approved_road_pilot`, `release_artifact: false`
and `publication_ready: false`. It cannot pass as the official road experiment run.
The official full-sample run/evaluation remains gated on complete reviews; bridge
measurement also needs verified crossing/approach geometry and applicable widths.
