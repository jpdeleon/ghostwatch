"""Reproduce category keyword counts and export road, port or bridge candidate shortlists."""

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


# Ports / causeways: the structure must be the object of "construction of ...",
# so road names ("... port road"), access roads, and buildings at ports drop out.
COASTAL_PROGRAM = (
    r"coastal\s+roads?\s*/\s*causeway\s+for\s+environmental\s+protection\s*/\s*conservation"
)
PORT_STRUCTURE = (
    r"(?:sea\s*|fish\s*|feeder\s+|ro-?ro\s+|cruise\s+)?ports?|seaports?|wharf|wharves|"
    r"causeways?|reclamation|breakwaters?|jett(?:y|ies)"
)
PORT_OBJECT = (
    r"\bconst\w*\.?(?:\s*[/-]\s*\w+)?(?:\s*\((?:completion|continuation)\))?\s+of\s+"
    rf"([^,;]{{0,80}}?\b(?:{PORT_STRUCTURE})\b(?!\s+(?:road|rd|barton|junction)\b)[^,;]*)"
)
PORT_NOT_STRUCTURE = (
    r"\b(?:roads?|rd|building|builidng|facilit\w*|sidewalk|car\s*port|multi[\s-]*purpose|"
    r"school|classrooms?|bridges?|drainage|by-?pass\w*|along|leading|access|revetment)\b"
)
PORT_EXISTING = r"\b(?:repair\w*|rehab\w*|maintenance|retrofit\w*|resurfac\w*|upgrad\w*|widen\w*)\b"


def ports_causeways(df: pd.DataFrame) -> pd.DataFrame:
    """Contracts whose construction object is a port, wharf, causeway, breakwater,
    jetty or reclamation. Any component; still needs human review.
    """
    text = df["description"].fillna("").str.casefold().str.replace(COASTAL_PROGRAM, " ", regex=True)
    # Include the rest of the clause: "port administration building" is not a port.
    obj = text.str.extract(PORT_OBJECT)[0]
    keep = obj.notna() & ~obj.fillna("").str.contains(PORT_NOT_STRUCTURE)
    return df.loc[keep & ~text.str.contains(PORT_EXISTING)].copy()


BRIDGE_EXISTING = r"\b(?:repair\w*|rehab\w*|retrofit\w*|widen\w*|maintenance)\b"
BRIDGE_REPLACEMENT = r"\b(?:replac\w*|reconstruct\w*)\b"
BRIDGE_NEW = r"\bconstruction\s+of\b|\bnew\s+(?:bridge\w*|flyover\w*|interchange\w*)\b"
BRIDGE_STRUCTURE = r"\b(?:bridge\w*|flyover\w*|interchange\w*)\b"
BRIDGE_PEDESTRIAN = r"\b(?:hanging|foot[\s-]*bridge\w*|pedestrian)\b"


def bridge_groups(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Description-based pools; candidates still require independent imagery review."""
    components = df["componentCategories"].fillna("").str.casefold().str.split(",")
    bridge = df.loc[components.map(lambda parts: "bridges" in {p.strip() for p in parts})]
    text = bridge["description"].fillna("").str.casefold()
    existing = text.str.contains(BRIDGE_EXISTING)
    replacement = ~existing & text.str.contains(BRIDGE_REPLACEMENT)
    new = (
        ~existing
        & ~replacement
        & text.str.contains(BRIDGE_NEW)
        & text.str.contains(BRIDGE_STRUCTURE)
    )
    pedestrian = new & text.str.contains(BRIDGE_PEDESTRIAN)
    candidates = bridge.loc[new & ~pedestrian]
    road_component = (
        candidates["componentCategories"]
        .str.casefold()
        .str.split(",")
        .map(lambda parts: "roads" in {p.strip() for p in parts})
    )
    return {
        "All completed, geocoded bridge-component contracts": bridge,
        "Repair / rehabilitation / retrofit / widening / maintenance": bridge.loc[existing],
        "Replacement / reconstruction (after excluding the row above)": bridge.loc[replacement],
        "New-construction keyword pool (after both exclusions)": bridge.loc[new],
        "Of that pool: hanging / footbridges / pedestrian": bridge.loc[pedestrian],
        "Remaining new-bridge candidates": candidates,
        "Of those candidates: also a Roads component": candidates.loc[road_component],
        "Other / unmatched descriptions": bridge.loc[~existing & ~replacement & ~new],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parquet", type=Path, default=PARQUET)
    ap.add_argument("--new-roads-out", type=Path, help="Shortlist CSV to review before calibration")
    ap.add_argument("--ports-out", type=Path, help="Ports/causeways CSV for manual review")
    ap.add_argument("--bridges", action="store_true", help="Report bridge keyword pools")
    ap.add_argument("--bridge-candidates-out", type=Path, help="CSV for manual bridge review")
    args = ap.parse_args()
    df = completed_geocoded(pd.read_parquet(args.parquet))
    roads = new_roads(df)
    print(f"Parquet SHA-256: {hashlib.sha256(args.parquet.read_bytes()).hexdigest()}")
    print(f"Completed, geocoded contracts: {len(df):,}")
    print("\n| Keyword pool | Contracts | Full budgets (₱B) |")
    print("|---|---:|---:|")
    ports = ports_causeways(df)
    pools = {"New-road shortlist": roads, "Ports / wharves / causeways / breakwaters": ports}
    text = df["description"].fillna("").str.casefold()
    pools.update({name: df.loc[text.str.contains(pattern)] for name, pattern in KEYWORDS.items()})
    for name, pool in pools.items():
        budget = pd.to_numeric(pool["budget"], errors="coerce").sum() / 1e9
        print(f"| {name} | {len(pool):,} | {budget:,.2f} |")
    if args.bridges or args.bridge_candidates_out:
        groups = bridge_groups(df)
        print("\n| Bridge keyword pool | Contracts | Full budgets (₱B) |")
        print("|---|---:|---:|")
        for name, pool in groups.items():
            budget = pd.to_numeric(pool["budget"], errors="coerce").sum() / 1e9
            print(f"| {name} | {len(pool):,} | {budget:,.2f} |")
        if args.bridge_candidates_out:
            args.bridge_candidates_out.parent.mkdir(parents=True, exist_ok=True)
            groups["Remaining new-bridge candidates"][["contractId", "description"]].to_csv(
                args.bridge_candidates_out, index=False
            )
    if args.ports_out:
        args.ports_out.parent.mkdir(parents=True, exist_ok=True)
        ports[["contractId", "description"]].to_csv(args.ports_out, index=False)
    if args.new_roads_out:
        args.new_roads_out.parent.mkdir(parents=True, exist_ok=True)
        roads[["contractId", "description"]].to_csv(args.new_roads_out, index=False)


if __name__ == "__main__":
    main()
