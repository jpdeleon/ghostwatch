"""Reproduce category keyword counts and export a conservative new-road allowlist."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PARQUET = ROOT / "data/raw/dpwh/dpwh_projects.parquet"
NEW_ROADS = r"\b(?:bypass|diversion)\b|\broad\s+opening\b"
EXISTING_WORK = (
    r"\b(?:repair\w*|rehab\w*|maintenance|retrofit\w*|resurfac\w*|"
    r"reblock\w*|concret\w*|widen\w*|asphalt\w*|overlay\w*|improv\w*)\b"
)
# Except for the conservative road shortlist, these are broad keyword pools.
KEYWORDS = {
    "Airports / runways": r"\b(?:airport\w*|runway\w*)\b",
    "Impounding dams / reservoirs": r"\bimpound\w*\b|\breservoir\w*\b",
    "Evacuation centres": r"\bevacuation\b",
    "Road widening": r"\bwiden\w*\b",
    "Concreting": r"\bconcret\w*\b",
    "Multi-purpose halls / school buildings": r"\bmulti[\s-]*purpose\b|\bschool\s+building\w*\b",
    "Repair / rehabilitation / maintenance / retrofit": (
        r"\b(?:repair\w*|rehab\w*|maintenance|retrofit\w*)\b"
    ),
    "Pipelines / water systems": r"\bpipeline\w*\b|\bwater\s+system\w*\b",
}


def completed_geocoded(df: pd.DataFrame) -> pd.DataFrame:
    lat = pd.to_numeric(df["latitude"], errors="coerce")
    lon = pd.to_numeric(df["longitude"], errors="coerce")
    valid = lat.between(-90, 90) & lon.between(-180, 180) & lat.ne(0) & lon.ne(0)
    completed = df["status"].astype(str).str.strip().str.casefold().eq("completed")
    return df.loc[valid & completed].copy()


def new_roads(df: pd.DataFrame) -> pd.DataFrame:
    """Pure Roads contracts with alignment keywords and no existing-work keywords.

    This shortlist still needs human review to confirm a new footprint on open land.
    """
    text = df["description"].fillna("").str.casefold()
    pure_roads = df["componentCategories"].fillna("").str.strip().str.casefold().eq("roads")
    return df.loc[
        pure_roads & text.str.contains(NEW_ROADS) & ~text.str.contains(EXISTING_WORK)
    ].copy()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parquet", type=Path, default=PARQUET)
    ap.add_argument("--new-roads-out", type=Path, help="CSV allowlist for calibration")
    args = ap.parse_args()
    df = completed_geocoded(pd.read_parquet(args.parquet))
    roads = new_roads(df)
    print(f"Parquet SHA-256: {hashlib.sha256(args.parquet.read_bytes()).hexdigest()}")
    print(f"Completed, geocoded contracts: {len(df):,}")
    print("\n| Keyword pool | Contracts | Full budgets (₱B) |")
    print("|---|---:|---:|")
    pools = {"New-road shortlist": roads}
    text = df["description"].fillna("").str.casefold()
    pools.update({name: df.loc[text.str.contains(pattern)] for name, pattern in KEYWORDS.items()})
    for name, pool in pools.items():
        budget = pd.to_numeric(pool["budget"], errors="coerce").sum() / 1e9
        print(f"| {name} | {len(pool):,} | {budget:,.2f} |")
    if args.new_roads_out:
        args.new_roads_out.parent.mkdir(parents=True, exist_ok=True)
        roads[["contractId", "description"]].to_csv(args.new_roads_out, index=False)


if __name__ == "__main__":
    main()
