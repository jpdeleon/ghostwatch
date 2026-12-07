"""Bake the classifier-driven, multi-category static dataset for tulaypinoy.ph.

The deploy maps the PRESENCE or ABSENCE of visible construction at completed DPWH
project sites, starting with flood control. The labels are descriptive of what the
satellite can see, never a claim about any project: a site reads as "construction
visible", "no construction visible", "partial", or "inconclusive".

Calibration finding (tmp/ghostmap-overhaul-*/run-notes.md): the library's binary
detector over-flags (67-83% on flood control, because most flood-control work is
spectrally weak). So flood-control markers come from a continuous absence_score (how
flat/negative the built-up change is), not the raw flag. Only the strongest tail is
shown in red. Reviewed road/bridge releases supply explicit tiers with null scores;
they never inherit the flood-control cutoffs.

Default flood-control tiers (descriptive observations, not accusations):
    VERIFIED       construction_detected     construction visible (green)
    NOT_VISIBLE    completed + flat/neg NDBI  no construction visible (red)
    PARTIAL        partial_construction       partial signal (amber)
    INCONCLUSIVE   assessed, ambiguous/weak   (steel)
    UNVERIFIED     not assessable / context   (grey dots, on-demand Wayback)

Absence of a visible signal has many innocent causes (small or narrow structures,
projects finished outside the imagery window, cloud cover), so a red marker is a
prompt to look, never proof a project is missing.

No mock data. Default flood-control tiers come from real Sentinel-2 deltas computed
by scripts/calibrate_classifier.py (-> classification CSV). Without --release,
bridges and mixed contracts remain context and Roads-only contracts are excluded.
Repeat --release for complete active reviewed road/bridge bundles, using the current
flood CSV. Release bakes require a new --out preview directory; --preview-against
selects the baseline (default web/public/data). --parquet overrides the source.
See docs/experiments/map-integration.md for validation, promotion and rollback.

Usage:
    python3 scripts/bake_projects.py --classification tmp/.../flood_control_full.csv
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
from assessment_release import ValidatedRelease, load_releases

ROOT = Path(__file__).resolve().parent.parent
PARQUET = ROOT / "data" / "raw" / "dpwh" / "dpwh_projects.parquet"
SHOWCASE = ROOT / "data" / "showcase" / "verifications.json"
OUT = ROOT / "web" / "public" / "data"

# Work type comes from componentCategories: DPWH's `category` is often a budget
# label ("GAA 2025 OO-2") or a combined one, which hid thousands of real flood-control
# and bridge contracts. Only pure flood-control contracts get colored tiers (footprints
# Sentinel-2 can resolve); bridges and mixed contracts stay context unless a
# separately reviewed release supplies tiers. Roads need an explicit release.
FLOOD = "flood control and drainage"
BRIDGES = "bridges"
CLASSIFIED_COMPONENTS = {FLOOD}
CONTEXT_COMPONENTS = {BRIDGES, f"{FLOOD} + other", f"{BRIDGES} + other"}

# Absence-score model (see run-notes.md). Higher score = built-up did NOT appear
# where a completed project should have produced it. Centered so the flagship
# flood-control NDBI-delta distribution puts the most-negative tail near score 1.
ABSENCE_CENTER = 0.06  # NDBI delta at which score crosses zero
ABSENCE_SPAN = 0.16  # delta range mapped to [0,1]
ABSENCE_CUT = 0.62  # score >= cut AND no_change => red "no construction visible"

DISCLAIMER = (
    "Markers describe what automated change-detection on free 10m Sentinel-2 imagery "
    "can see, and can be wrong. A site with no visible construction is a prompt to look "
    "closer, never proof a project is missing; many genuinely-built projects are below "
    "clean optical detection. Every read needs ground-truth investigation. Figures from "
    "the public DPWH record."
)

_STATUS_MAP = {
    "completed": "COMPLETED",
    "on-going": "ONGOING",
    "ongoing": "ONGOING",
    "for procurement": "FOR_PROCUREMENT",
    "terminated": "TERMINATED",
    "not yet started": "NOT_YET_STARTED",
    "not_yet_started": "NOT_YET_STARTED",
}
_STATUS_COLORS = {
    "COMPLETED": "#3fb950",
    "ONGOING": "#2dd4bf",
    "FOR_PROCUREMENT": "#8b94f0",
    "TERMINATED": "#f0533f",
    "NOT_YET_STARTED": "#768d87",
}
_STATUS_LABELS = {
    "COMPLETED": "Completed",
    "ONGOING": "On-going",
    "FOR_PROCUREMENT": "For procurement",
    "TERMINATED": "Terminated",
    "NOT_YET_STARTED": "Not yet started",
}
_TIER_LABELS = {
    "VERIFIED": "Construction visible",
    "NOT_VISIBLE": "No construction visible",
    "PARTIAL": "Partial signal",
    "INCONCLUSIVE": "Inconclusive",
    "UNVERIFIED": "Not assessed",
}
_TIER_COLORS = {
    "VERIFIED": "#3fb950",
    "NOT_VISIBLE": "#f0533f",
    "PARTIAL": "#e3b341",
    "INCONCLUSIVE": "#7aa6c9",
    "UNVERIFIED": "#5a6663",
}


def norm_status(raw: object) -> str:
    return _STATUS_MAP.get(str(raw).strip().lower(), "ONGOING")


def date_str(val: object) -> str | None:
    if isinstance(val, (date, datetime)):
        return val.isoformat()[:10]
    if pd.isna(val):
        return None
    return str(val).strip() or None


def region_of(loc: object) -> str:
    return loc.get("region", "") if isinstance(loc, dict) else ""


def province_of(loc: object) -> str:
    return loc.get("province", "") if isinstance(loc, dict) else ""


def work_type(components: object) -> tuple[str | None, bool]:
    """(project_type, classified) from DPWH componentCategories ("Bridges, Roads")."""
    parts = {p.strip().lower() for p in str(components or "").split(",") if p.strip()}
    if parts == {FLOOD}:
        return "FLOOD_CONTROL", True
    if BRIDGES in parts:
        return "BRIDGE", False
    if FLOOD in parts:
        return "FLOOD_CONTROL", False
    return None, False


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def num_or_none(v: object) -> float | None:
    """pandas coerces None -> NaN in float columns; NaN is invalid JSON and breaks
    JSON.parse in the browser. Return a clean float or None."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    return float(v)


def absence_score(ndbi_d: float | None) -> float:
    if ndbi_d is None:
        return 0.0
    return round(clamp((ABSENCE_CENTER - ndbi_d) / ABSENCE_SPAN), 3)


def tier_for(
    status: str, change_class: str | None, ndbi_d: float | None
) -> tuple[str, float | None]:
    """Map a project to a marker tier + absence_score.

    Only completed, assessable projects can read as "no construction visible".
    construction_detected is always green (visible); no_change with a high absence
    score is the red "not visible"; partial is amber; the rest inconclusive/context.
    """
    if change_class is None or change_class == "insufficient_data":
        return "UNVERIFIED", None
    if change_class == "construction_detected":
        return "VERIFIED", 0.0
    score = absence_score(ndbi_d)
    if status != "COMPLETED":
        return "INCONCLUSIVE", score  # only completed projects read as not-visible
    if change_class == "partial_construction":
        return "PARTIAL", score
    # no_change / vegetation_cleared
    if score >= ABSENCE_CUT:
        return "NOT_VISIBLE", score
    return "INCONCLUSIVE", score


def load_classification(path: Path | None) -> dict[str, dict]:
    if not path or not path.exists():
        return {}
    df = pd.read_csv(path, dtype={"contractId": str})
    out: dict[str, dict] = {}
    for r in df.itertuples():
        out[str(r.contractId)] = {
            "change_class": r.change_class,
            "confidence": float(r.confidence) if pd.notna(r.confidence) else None,
            "ndbi_d": float(r.ndbi_d) if pd.notna(r.ndbi_d) else None,
            "ndvi_d": float(r.ndvi_d) if pd.notna(r.ndvi_d) else None,
            "bsi_d": float(r.bsi_d) if pd.notna(r.bsi_d) else None,
        }
    return out


def load_showcase() -> dict[str, dict]:
    if not SHOWCASE.exists():
        return {}
    return {str(r["project_id"]): r for r in json.loads(SHOWCASE.read_text())}


def build_frame(
    classification: dict[str, dict],
    releases: list[ValidatedRelease] | None = None,
    parquet: Path | None = None,
) -> pd.DataFrame:
    df = pd.read_parquet(parquet or PARQUET)
    kinds = df["componentCategories"].map(work_type)
    df = df.assign(project_type=kinds.str[0], classified=kinds.str[1])
    observations = {
        pid: row for release in releases or [] for pid, row in release.observations.items()
    }
    road_ids = {
        pid
        for release in releases or []
        if release.category == "new_roads"
        for pid in release.observations
    }
    df.loc[df["contractId"].astype(str).isin(road_ids), "project_type"] = "ROAD"
    sub = df[df["project_type"].notna()].copy()

    sub["id"] = sub["contractId"].astype(str)
    sub["title"] = sub["description"].astype(str).str.strip()
    sub["contractor"] = sub["contractor"].astype(str).str.strip()
    sub["contract_amount"] = pd.to_numeric(sub["budget"], errors="coerce")
    sub["region"] = sub["location"].map(region_of)
    sub["district"] = sub["location"].map(province_of)
    sub["lat"] = pd.to_numeric(sub["latitude"], errors="coerce")
    sub["lng"] = pd.to_numeric(sub["longitude"], errors="coerce")
    sub["status"] = sub["status"].map(norm_status)
    sub["target_completion"] = sub["completionDate"].map(date_str)
    sub["infra_year"] = pd.to_numeric(sub["infraYear"], errors="coerce")

    tiers, scores, classes, ndbis, ndvis = [], [], [], [], []
    for r in sub.itertuples():
        released = observations.get(str(r.id))
        if released:
            tiers.append(released["tier"])
            scores.append(None)
            classes.append(released["change_class"])
            ndbis.append(released["ndbi_d"])
            ndvis.append(released["ndvi_d"])
            continue
        c = classification.get(str(r.id)) if r.classified else None
        cc = c["change_class"] if c else None
        nd = c["ndbi_d"] if c else None
        tier, score = tier_for(r.status, cc, nd)
        tiers.append(tier)
        scores.append(score)
        classes.append(cc)
        ndbis.append(nd)
        ndvis.append(c["ndvi_d"] if c else None)
    sub["verification_status"] = tiers
    sub["absence_score"] = scores
    sub["change_class"] = classes
    sub["ndbi_d"] = ndbis
    sub["ndvi_d"] = ndvis
    if releases:
        sub["assessment"] = sub["id"].map(
            lambda pid: observations[pid]["assessment"] if pid in observations else None
        )
    return sub


def envelope(data, meta=None, disclaimer=True) -> dict:
    out = {"data": data, "meta": meta or {"query_time_ms": 0}}
    if disclaimer:
        out["disclaimer"] = DISCLAIMER
    return out


def build_geojson(df: pd.DataFrame) -> dict:
    geo = df.dropna(subset=["lat", "lng"])
    geo = geo[(geo["lat"] != 0) & (geo["lng"] != 0)]
    features = []
    for row in geo.itertuples():
        amt = row.contract_amount
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(float(row.lng), 5), round(float(row.lat), 5)],
                },
                "properties": {
                    "id": row.id,
                    "title": row.title,
                    "status": row.status,
                    "project_type": row.project_type,
                    "verification_status": row.verification_status,
                    "absence_score": num_or_none(row.absence_score),
                    "change_class": row.change_class if isinstance(row.change_class, str) else None,
                    "ndbi_d": num_or_none(row.ndbi_d),
                    "ndvi_d": num_or_none(row.ndvi_d),
                    "contract_amount": float(amt) if pd.notna(amt) else None,
                    "contractor": row.contractor,
                    "region": row.region,
                    "district": row.district,
                    "target_completion": (
                        row.target_completion if isinstance(row.target_completion, str) else None
                    ),
                    **(
                        {"assessment": row.assessment}
                        if isinstance(getattr(row, "assessment", None), dict)
                        else {}
                    ),
                },
            }
        )
    return envelope(
        {"type": "FeatureCollection", "features": features},
        meta={"query_time_ms": 0, "feature_count": len(features), "total_matching": len(features)},
        disclaimer=False,
    )


def build_overview(df: pd.DataFrame, classification: dict) -> dict:
    classified = df[
        df["verification_status"].isin(["VERIFIED", "NOT_VISIBLE", "PARTIAL", "INCONCLUSIVE"])
    ]
    not_visible = df[df["verification_status"] == "NOT_VISIBLE"]
    verified = df[df["verification_status"] == "VERIFIED"]
    total = len(df)
    total_value = float(df["contract_amount"].fillna(0).sum())
    completed = int((df["status"] == "COMPLETED").sum())
    not_visible_value = float(not_visible["contract_amount"].fillna(0).sum())

    stats = {
        "total_projects": total,
        "total_value": total_value,
        "completed_projects": completed,
        "completion_rate": round(completed / total * 100, 1) if total else 0.0,
        "not_visible_count": int(len(not_visible)),
        "not_visible_rate": round(len(not_visible) / len(classified) * 100, 1)
        if len(classified)
        else 0.0,
        "not_visible_value": not_visible_value,
        "verified_count": int(len(verified)),
        "assessed_count": int(len(classified)),
        "total_contractors": int(df["contractor"].nunique()),
        "avg_contract_value": round(total_value / total, 2) if total else 0.0,
        # Count geographic regions only. "Central Office" is a DPWH HQ bucket, not
        # one of the 17 Philippine administrative regions, so it is excluded.
        "regions_covered": int(
            df["region"].replace("", pd.NA).replace("Central Office", pd.NA).nunique()
        ),
        "with_coordinates": int(df[["lat", "lng"]].notna().all(axis=1).sum()),
        "data_available": True,
        "satellite": {
            "total_verified": int(len(classified)),
            "construction_detected": int(len(verified)),
            "not_visible": int(len(not_visible)),
            "partial": int((df["verification_status"] == "PARTIAL").sum()),
            "inconclusive": int((df["verification_status"] == "INCONCLUSIVE").sum()),
            "data_available": bool(classification) or ("assessment" in df and len(classified) > 0),
        },
    }
    return envelope(stats)


def build_charts(df: pd.DataFrame) -> dict:
    status_dist = []
    sc = df["status"].value_counts()
    for st in ["COMPLETED", "ONGOING", "FOR_PROCUREMENT", "TERMINATED", "NOT_YET_STARTED"]:
        if st in sc.index:
            status_dist.append(
                {
                    "name": _STATUS_LABELS[st],
                    "status": st,
                    "value": int(sc[st]),
                    "color": _STATUS_COLORS[st],
                }
            )

    # Count + value of "no construction visible" by region.
    nv = df[df["verification_status"] == "NOT_VISIBLE"]
    rg = (
        nv[nv["region"] != ""]
        .groupby("region")
        .agg(count=("id", "count"), value=("contract_amount", "sum"))
        .reset_index()
        .sort_values("count", ascending=False)
    )
    not_visible_by_region = [
        {"region": r["region"], "count": int(r["count"]), "value": float(r["value"] or 0)}
        for _, r in rg.iterrows()
    ]

    # Tier distribution among assessed projects — the observation breakdown.
    tier_dist = []
    for t in ["VERIFIED", "PARTIAL", "INCONCLUSIVE", "NOT_VISIBLE"]:
        n = int((df["verification_status"] == t).sum())
        if n:
            tier_dist.append(
                {"name": _TIER_LABELS[t], "tier": t, "value": n, "color": _TIER_COLORS[t]}
            )

    # Value with no visible construction, by funding year.
    yr = df.dropna(subset=["infra_year"]).copy()
    yr["infra_year"] = yr["infra_year"].astype(int)
    yearly = []
    for year in sorted(yr["infra_year"].unique()):
        s = yr[yr["infra_year"] == year]
        nv_s = s[s["verification_status"] == "NOT_VISIBLE"]
        yearly.append(
            {
                "year": str(year),
                "value": round(float(s["contract_amount"].fillna(0).sum()) / 1e9, 3),
                "not_visible": round(float(nv_s["contract_amount"].fillna(0).sum()) / 1e9, 3),
                "count": int(len(s)),
                "not_visible_count": int(len(nv_s)),
            }
        )

    return envelope(
        {
            "status_dist": status_dist,
            "not_visible_by_region": not_visible_by_region,
            "tier_dist": tier_dist,
            "yearly": yearly,
        }
    )


def write_json(path: Path, obj: dict) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--classification", default="", help="CSV from calibrate_classifier.py")
    ap.add_argument("--parquet", type=Path, default=PARQUET)
    ap.add_argument(
        "--release",
        action="append",
        type=Path,
        default=[],
        help="Reviewed release bundle JSON; repeat for roads and bridges",
    )
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--preview-against", type=Path, default=OUT)
    args = ap.parse_args()
    if not args.parquet.exists():
        raise SystemExit(f"Parquet not found: {args.parquet}")
    if args.release and (args.out.resolve() == OUT.resolve() or args.out.exists()):
        raise ValueError("Release bakes require a new preview directory via --out")

    classification = load_classification(Path(args.classification) if args.classification else None)
    releases = load_releases(args.release, args.parquet)
    df = build_frame(classification, releases, args.parquet)
    if releases:
        from assessment_preview import mapped

        if df["id"].duplicated().any():
            raise ValueError("Release bakes require unique source project IDs")
        current = df.set_index("id")
        replaced = {pid for release in releases for pid in release.observations}
        for pid, project in mapped(args.preview_against).items():
            if (
                pid not in replaced
                and project["verification_status"] != "UNVERIFIED"
                and (
                    pid not in current.index
                    or current.loc[pid, "verification_status"] != project["verification_status"]
                )
            ):
                raise ValueError(
                    "Existing assessments would be lost or changed; supply the current flood "
                    "classification CSV and complete active road/bridge releases"
                )

    tc = df["verification_status"].value_counts().to_dict()
    print(f"Projects: {len(df)}  classified rows: {len(classification)}")
    print("Tier counts:", {k: int(v) for k, v in tc.items()})
    nv = df[df["verification_status"] == "NOT_VISIBLE"]
    print(
        f"No construction visible: {len(nv)}  "
        f"value: ₱{nv['contract_amount'].fillna(0).sum() / 1e9:.1f}B"
    )

    output = args.out
    output.mkdir(parents=True, exist_ok=True)
    hashes = {}
    projects, overview = build_geojson(df), build_overview(df, classification)
    if releases:
        overview["data"]["with_coordinates"] = projects["meta"]["feature_count"]
    hashes["projects.json"] = write_json(output / "projects.json", projects)
    hashes["overview.json"] = write_json(output / "overview.json", overview)
    hashes["charts.json"] = write_json(output / "charts.json", build_charts(df))
    manifest = {
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "DPWH transparency-portal contract list via bettergov "
        "(budget-assets.bettergov.ph)",
        "classified_components": sorted(CLASSIFIED_COMPONENTS),
        "context_components": sorted(CONTEXT_COMPONENTS),
        "total_projects": len(df),
        "with_coordinates": int(df[["lat", "lng"]].notna().all(axis=1).sum()),
        "classified_count": len(classification),
        "not_visible_count": int(len(nv)),
        "absence_cut": ABSENCE_CUT,
        "sha256": hashes,
    }
    if releases:
        manifest["assessment_releases"] = [release.provenance for release in releases]
        manifest["parquet_sha256"] = releases[0].provenance["source_sha256"]
        manifest["assessed_count"] = int(df["verification_status"].ne("UNVERIFIED").sum())
        manifest["with_coordinates"] = projects["meta"]["feature_count"]
    write_json(output / "manifest.json", manifest)
    if releases:
        from assessment_preview import make_preview

        preview = make_preview(output, args.preview_against)
        checksum = write_json(output / "preview.json", preview)
        print(f"Review {output / 'preview.json'}; preview SHA-256: {checksum}")
    for name, h in hashes.items():
        size = (output / name).stat().st_size
        print(f"  {name:16} {size / 1024:8.1f} KB  {h[:12]}")


if __name__ == "__main__":
    main()
