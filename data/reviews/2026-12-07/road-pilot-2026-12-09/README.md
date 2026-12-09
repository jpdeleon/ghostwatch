# Expanded live road pilot: method not ready for broad release

Reviewer **jerome** explicitly accepted the 14 additional image-bound proposals
before this run, expanding the accepted cohort to 21 roads and 11 bridges. This
pilot used the existing 500 m buffer, mean reducer and unchanged production
thresholds. No bridge geometry or scientific release approval is inferred.

Twenty roads yielded usable Sentinel-2 measurements: 14 raw `no_change` and six
`partial_construction` signals. One road abstained because its full before window
starts before collection availability. These spectral signals are not findings of
absent construction. All 21 measured IDs, dates, deltas and pixel counts are in
`measurements.csv`; configuration and checksums are in `pilot.json`.

Five roads belong to the frozen held-out split. Three have accepted `built` labels
and two have `cannot_tell` labels. **None of the three known built roads produced
`construction_detected`**: two produced `no_change`, one `partial_construction`.
Detection on built is 0/3, with a descriptive Wilson 95% interval of 0–0.562.
The small denominator, shared-corridor dependence and source-limited cohort prevent
a national accuracy claim. There are no accepted `not_visible` examples, so absence
accuracy remains unmeasured.

This is evidence against broadly releasing the current road-point classifier.
Parameters were frozen at existing defaults, not adjusted to rescue these held-out
outcomes. Future method development should use tuning examples and a separately
protected evaluation plan. The raw `no_change` results on built roads must never be
promoted as evidence of missing construction.

The bundle remains `kind: approved_road_pilot`, `release_artifact: false` and
`publication_ready: false`. It does not certify the full experiment while frozen
rows remain unresolved. `source-packet.json` and `executed-pilot.py` preserve the
exact packet and script corresponding to recorded hashes. `user-decision.json`
records the named user's acceptance of AI proposals; it does not fabricate an
independent-inspection certificate.
