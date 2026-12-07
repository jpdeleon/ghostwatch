# Bridge experiment implementation plan

Status: draft follow-on to the new-road experiment in PR #3. This PR currently adds
an implementation plan; it does not implement a bridge runner or publish results.
The scientific scope and reproducible candidate counts remain in the
[bridge assessment proposal](../bridge-assessment-proposal.md).

## Input and review contract

Reuse the experiment's frozen IDs, independent imagery labels, tuning/evaluation
split and checksum provenance, with a bridge-specific manifest kind. Export the
existing `bridge_groups()` shortlist, including mixed Bridges/Roads records. Do not
use the road runner's pure-Roads filter or silently drop mixed bridge contracts.

Add a reviewed GeoJSON FeatureCollection with one verified crossing per contract ID:

- Crossing corridor geometry and separate approach polygons.
- Reviewer, geometry source/date and independent before/after imagery references.
- Crossing type (`water`, `flyover` or `interchange`) and measured channel width where
  applicable. Missing width is not zero; road crossings have no channel-width gate.
- Construction dates, review status, label and a frozen tuning/evaluation split.

Reject duplicate IDs, invalid/non-finite coordinates, missing geometry provenance,
unknown crossing types and geometry not associated with the reviewed contract.
Automated crossing search may suggest geometry; human verification is required for
this first experiment. Do not infer bridge completion solely from a road approach.

## Implementation tasks

- [ ] Refactor shared review/provenance/evaluation code from the road experiment
      without changing that experiment's behavior or allowing cross-kind artifacts.
- [ ] Freeze a region/crossing-type sample with independently labelled imagery and
      verified crossing/approach geometries; include narrow crossings in evaluation.
- [ ] Add geometry validation and an explicit bridge CLI, accepting mixed components.
- [ ] Reuse dated, cloud-masked composites; add NDWI and separate corridor/approach
      reductions. Compare mean with p85/p90/p95 on tuning examples.
- [ ] Report deck/crossing evidence independently of approach evidence. Missing or
      poor-quality crossing evidence must abstain even when approaches change.
- [ ] Evaluate the proposed ~30 m water-channel gate against labels on both sides;
      report assessability and abstention rates rather than assuming a cutoff works.
- [ ] Evaluate water crossings and road crossings separately; do not inherit a
      river-width rule for flyovers/interchanges.
- [ ] Produce a checksum-linked held-out report with denominators, errors, abstentions
      and uncertainty. Do not approve production tiers from this experimental report.

## Acceptance checks

Test offset or wrong crossings, missing geometry, no usable imagery, partial cloud
coverage, narrow and wide crossings, mixed bridge/road contracts and road crossings.
A built approach with an unresolved deck must not become a completed-bridge finding.
Tampered artifacts, changed splits and missing predictions must fail evaluation.

Before completing the experiment, provide independent labels, a live imagery run,
held-out results and a documented assessment of the width hypothesis. Results remain
experimental until a separate map-integration review accepts a release artifact.
