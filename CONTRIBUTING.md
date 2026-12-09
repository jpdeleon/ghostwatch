# Contributing

Thanks for your interest in GhostWatch.

## Ground rules

- **No mock or fabricated data.** Every published number must be computed from a
  real source (the DPWH parquet) or a real model run (Sentinel-2 via GEE). Label
  anything provisional.
- **Conservative language.** A satellite read is a prompt for review, not a
  verdict. Never label a real, named project a "ghost" or "fraud" in any
  user-facing surface. Keep disclaimers on analytics output.
- Match the existing code style. Python is 3.11+, `ruff` for lint/format; the
  frontend is TypeScript + Next.js.
- Preserve historical review/pilot evidence and its recorded hashes. In particular,
  do not reformat `data/reviews/**/executed-pilot.py`, rewrite measurements or replace
  frozen packets/labels. Ruff excludes these executed source snapshots. Record new
  runs in new directories instead. Preserve ignored original imagery separately;
  tracked metadata and checksums alone cannot reproduce the original pixels.

## Development setup

```bash
pip install -e ".[dev]"        # Python library + CLI + tests
cd web && npm install          # frontend
```

For the local imagery-review viewer, install `pip install -e '.[review]'` and
ensure `curl` is on PATH. See the [imagery review guide](docs/experiments/imagery-review.md)
for retrieval, exports and credentials. The [current audit batch](data/reviews/2026-12-07/README.md)
is pilot-only: accepted AI proposals do not certify independent inspection, bridge
geometry or a scientific release; unresolved rows must remain visible.

## Before opening a PR

```bash
ruff check . && ruff format --check .
python3 -m pytest -q
cd web && npm test && npm run build  # map selection checks + static export
```

- Add a test for any behavior change in the classifier, indices, or adapters.
- If you change the live data shape, use `scripts/bake_projects.py` with the current
  flood-control classification CSV and verify the frontend still renders. Road/bridge
  releases require the complete active release bundles and a separate preview; follow
  the [reviewed release workflow](docs/experiments/map-integration.md) for validation,
  promotion and rollback. Experiment reports alone cannot enable tiers.

## Reporting issues

Open a GitHub issue with steps to reproduce. For anything security-related, see
[SECURITY.md](SECURITY.md).
