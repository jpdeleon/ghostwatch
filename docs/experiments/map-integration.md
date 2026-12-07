# Map integration implementation plan

Status: draft after the road experiment (PR #3) and bridge experiment (PR #4).
The original unassessed-tab panel fix is preserved here. Experimental road/bridge
tiers, release ingestion and new road markers are not implemented in this draft.

## Existing UI fix

A category containing only unassessed projects shows its mapped count and an
explanation instead of zero-valued tier statistics. It displays all category markers
even when a tier filter was selected on another tab; returning to assessed categories
restores the selected tier. This change does not depend on any experimental result.

## Release contract to implement

An experiment report alone must never activate live tiers. Require a separately
reviewed, versioned release artifact containing:

- Category, method/version, source snapshot checksum and classifier parameters.
- References and checksums for independent labels, run outputs and held-out report.
- Explicit review of evaluation errors, abstentions, sample coverage and uncertainty.
- Per-project ID, eligibility/assessability, descriptive tier and evidence references.
- Human review of each proposed `NOT_VISIBLE` observation before publication.

Do not invent acceptance cutoffs in the integration code. Agree on measurable
category-specific criteria from the experiment results and record the release
reviewer's decision. A missing or rejected release keeps existing behavior.

## Implementation tasks

- [ ] Define and validate the release artifact schema and review criteria. Reject
      wrong categories, duplicate/unknown IDs, stale source snapshots, invalid tiers,
      missing evidence, changed checksums and incomplete release decisions.
- [ ] Add explicit bake-time opt-in for approved releases; preserve today's default
      flood-control tiers and bridge context when no release is supplied.
- [ ] Add only eligible new-road contracts from an accepted release. Keep unrelated
      Roads contracts excluded and unassessable bridges as context.
- [ ] Apply category-specific approved tiers directly; do not reuse flood-control
      absence cutoffs for experimental road/bridge predictions.
- [ ] Update GeoJSON, overview, charts and manifest together from one validated frame;
      record release provenance and keep counts consistent across all map surfaces.
- [ ] Add the road category tab and appropriate explanations only with available data.
      Keep honest unassessed and inconclusive states and working Wayback access.
- [ ] Test mixed categories, empty datasets, release rejection and category/tier
      switching. Verify the static `/ghostwatch` build and deployed data paths.
- [ ] Provide a reproducible preview diff and rollback path before replacing public
      baked data; do not commit fabricated experiment classifications as a demo.

## Completion criteria

Approved experiment evidence and release artifacts exist, ingestion rejects invalid
releases, default output remains compatible, generated counts agree and the map
correctly distinguishes assessed results from context. The included panel fix may
be extracted and merged independently if desired; it enables no experimental tiers.
