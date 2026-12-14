"""Refresh data/raw/dpwh/dpwh_projects.parquet from bettergov's published DPWH contract list.

bettergov republishes DPWH's full transparency-portal list (2016-2026) with a manifest
and SHA-256 per file. Its columns are snake_case; every bake script here reads the
older camelCase schema, so this maps one onto the other and writes the parquet the
scripts already expect.

Usage:
    python3 scripts/fetch_bettergov.py            # download, verify, convert
    python3 scripts/fetch_bettergov.py --src f.parquet   # convert a local copy
"""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "dpwh" / "dpwh_projects.parquet"
MANIFEST = "https://budget-assets.bettergov.ph/hgab/2027/contractors/downloads/manifest.json"
FILE_KEY = "dpwh-contracts-2016-2026"

RENAME = {
    "contract_id": "contractId",
    "component_categories": "componentCategories",
    "contract_php": "budget",
    "amount_paid_php": "amountPaid",
    "progress_percent": "progress",
    "start_date": "startDate",
    "completion_date": "completionDate",
    "infra_year": "infraYear",
    "program_name": "programName",
    "source_of_funds": "sourceOfFunds",
    "report_count": "reportCount",
    "has_satellite_image": "hasSatelliteImage",
    "is_live": "isLive",
    "livestream_url": "livestreamUrl",
    "livestream_video_id": "livestreamVideoId",
    "livestream_detected_at": "livestreamDetectedAt",
}
# bettergov labels some Region IV-B rows "MIMAROPA Region"; the deploy uses one name.
REGION_ALIASES = {"MIMAROPA Region": "Region IV-B"}


def _region(v: object) -> object:
    return REGION_ALIASES.get(v, v) if isinstance(v, str) else None  # NaN is invalid JSON


def to_local_schema(df: pd.DataFrame) -> pd.DataFrame:
    out = df.rename(columns=RENAME)
    out["location"] = [
        {"province": _region(o), "region": _region(r)}
        for o, r in zip(df["dpwh_office"], df["region"])
    ]
    out["infraYear"] = df["infra_year"].map(lambda y: None if pd.isna(y) else str(int(y)))
    return out.drop(columns=["dpwh_office", "region", "dpwh_url", "gaa_year"], errors="ignore")


def download(dest: Path) -> Path:
    with urllib.request.urlopen(MANIFEST, timeout=60) as r:
        manifest = json.load(r)
    entry = next(f for f in manifest["files"] if f["key"] == FILE_KEY)["parquet"]
    with urllib.request.urlopen(entry["url"], timeout=300) as r:
        blob = r.read()
    digest = hashlib.sha256(blob).hexdigest()
    if digest != entry["sha256"]:
        raise SystemExit(f"SHA-256 mismatch for {entry['file']}: {digest} != {entry['sha256']}")
    dest.write_bytes(blob)
    print(f"Downloaded {entry['file']} ({len(blob) / 1e6:.1f} MB), sha256 ok")
    return dest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="", help="local bettergov parquet (skips download)")
    args = ap.parse_args()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    src = Path(args.src) if args.src else download(OUT.with_name("bettergov-contracts.parquet"))
    df = to_local_schema(pd.read_parquet(src))
    df.to_parquet(OUT, index=False)
    print(f"Wrote {OUT.relative_to(ROOT)}: {len(df):,} contracts")


if __name__ == "__main__":
    main()
