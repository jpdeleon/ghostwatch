"""Prepare, review, run and evaluate the experimental bridge crossing method."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
from bridge_geometry import CROSSING_TYPES, ROLES, verified_geometries
from bridge_imagery import DEFAULT_THRESHOLDS
from category_candidates import PARQUET, bridge_groups, completed_geocoded
from experiment_common import (
    CLASSES,
    classification_metrics,
    digest,
    rate,
    read_csv,
    validate_review,
    verify_artifacts,
)

KIND = "bridges"


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def candidates(parquet: Path) -> pd.DataFrame:
    source = completed_geocoded(pd.read_parquet(parquet))
    df = bridge_groups(source)["Remaining new-bridge candidates"].copy()
    df["contractId"] = df["contractId"].astype(str)
    if df["contractId"].duplicated().any() or df["contractId"].str.strip().eq("").any():
        raise ValueError("Bridge source needs unique nonempty contract IDs")
    return df


def split_sample(df: pd.DataFrame, held_out: int, seed: int) -> pd.Series:
    def allocate(sizes: pd.Series, total: int) -> pd.Series:
        quotas = pd.Series(int(total >= len(sizes)), index=sizes.index)
        targets = sizes * total / sizes.sum()
        while quotas.sum() < total:
            available = quotas < sizes
            key = (targets - quotas).loc[available].idxmax()
            quotas.loc[key] += 1
        return quotas

    if not 0 < held_out < len(df):
        raise ValueError("Split needs both tuning and evaluation rows")
    order = df["contractId"].map(
        lambda pid: hashlib.sha256(f"{seed}:split:{pid}".encode()).hexdigest()
    )
    split = pd.Series("tuning", index=df.index, name="split")
    type_counts = df.groupby("crossing_type_hint", sort=True).size()
    for hint, count in allocate(type_counts, held_out).items():
        rows = df.loc[df["crossing_type_hint"].eq(hint)]
        region_counts = rows.groupby("region", sort=True).size()
        for region, quota in allocate(region_counts, count).items():
            indices = rows.index[rows["region"].eq(region)]
            selected = order.loc[indices].sort_values().head(quota).index
            split.loc[selected] = "evaluation"
    return split


def prepare(parquet: Path, out: Path, sample: int = 100, seed: int = 42) -> pd.DataFrame:
    manifest = out.with_suffix(".manifest.json")
    geometry = out.with_suffix(".geometry.geojson")
    if sample < 2 or any(path.exists() for path in [out, manifest, geometry]):
        raise ValueError("Need at least two projects and unused sample/manifest/geometry paths")
    df = candidates(parquet)
    if len(df) < sample:
        raise ValueError("Not enough bridge candidates for the requested sample")
    df["region"] = df["location"].map(
        lambda loc: (loc.get("region") or "Unknown") if isinstance(loc, dict) else "Unknown"
    )
    text = df["description"].fillna("").str.casefold()
    # Hints support sampling, never replace reviewed crossing types or widths.
    df["crossing_type_hint"] = "unverified"
    df.loc[text.str.contains(r"\bflyover\w*\b"), "crossing_type_hint"] = "flyover"
    df.loc[text.str.contains(r"\binterchange\w*\b"), "crossing_type_hint"] = "interchange"
    df["_order"] = df["contractId"].map(
        lambda pid: hashlib.sha256(f"{seed}:{pid}".encode()).hexdigest()
    )
    df = df.sort_values(["region", "crossing_type_hint", "_order"])
    df["_rank"] = df.groupby(["region", "crossing_type_hint"]).cumcount()
    df = df.sort_values(["_rank", "_order"]).head(sample).sort_values("_order").copy()
    held_out = max(1, round(sample * 0.3))
    df["split"] = split_sample(df, held_out, seed)
    for column in [
        "review_status",
        "label",
        "before_source",
        "after_source",
        "reviewer",
        "notes",
        "crossing_type",
        "channel_width_m",
        "channel_width_source",
    ]:
        df[column] = "pending" if column == "review_status" else ""
    columns = [
        "contractId",
        "description",
        "componentCategories",
        "region",
        "latitude",
        "longitude",
        "infraYear",
        "startDate",
        "completionDate",
        "crossing_type_hint",
        "split",
        "review_status",
        "label",
        "before_source",
        "after_source",
        "reviewer",
        "notes",
        "crossing_type",
        "channel_width_m",
        "channel_width_source",
    ]
    out.parent.mkdir(parents=True, exist_ok=True)
    df[columns].to_csv(out, index=False)
    write_json(
        manifest,
        {
            "schema_version": 1,
            "kind": KIND,
            "parquet_sha256": digest(parquet),
            "seed": seed,
            "sampling": "round-robin region and unverified crossing-type hint",
            "splitting": "proportional crossing-type hint then region; minimum one per group "
            "when slots permit; independent seed:split:ID SHA-256 ordering",
            "count": len(df),
            "projects": df[["contractId", "split"]].to_dict("records"),
            "review_sheet_sha256": digest(out),
        },
    )
    write_json(
        geometry,
        {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": None,
                    "properties": {
                        "contractId": pid,
                        "verified_contractId": "",
                        "geometry_review_status": "pending",
                        "geometry_source": "",
                        "geometry_reviewer": "",
                        "geometry_date": "",
                    },
                }
                for pid in df["contractId"]
            ],
        },
    )
    return df[columns]


def reviewed(review: Path, manifest: Path) -> pd.DataFrame:
    approved = validate_review(review, manifest, KIND)
    if not {"crossing_type", "channel_width_m", "channel_width_source"}.issubset(approved.columns):
        raise ValueError(
            "Bridge review needs crossing_type, channel_width_m and channel_width_source"
        )
    if not approved["crossing_type"].isin(CROSSING_TYPES).all():
        raise ValueError("Unknown or unreviewed crossing type")
    water = approved["crossing_type"].eq("water")
    width = pd.to_numeric(approved["channel_width_m"], errors="coerce")
    if any(not math.isfinite(v) or v <= 0 for v in width.loc[water]):
        raise ValueError("Water crossings need independently measured positive channel widths")
    if approved.loc[water, "channel_width_source"].astype(str).str.strip().eq("").any():
        raise ValueError("Water crossing widths need measurement provenance")
    if approved.loc[~water, "channel_width_m"].astype(str).str.strip().ne("").any():
        raise ValueError("Flyovers/interchanges have no channel width; leave it blank")
    approved["width_group"] = "not_applicable"
    approved.loc[water & width.lt(30), "width_group"] = "below_30m"
    approved.loc[water & width.ge(30), "width_group"] = "at_least_30m"
    return approved


def validate_predictions(path: Path, approved: pd.DataFrame) -> pd.DataFrame:
    pred = read_csv(path)
    if set(pred["contractId"]) != set(approved["contractId"]):
        raise ValueError("Predictions must cover exactly the approved bridge sample")
    for role in ROLES:
        if role + "_class" not in pred or not pred[role + "_class"].isin(CLASSES).all():
            raise ValueError("Missing or unknown crossing/approach prediction class")
    return pred


def run(
    parquet: Path,
    review: Path,
    manifest: Path,
    geometry: Path,
    out: Path,
    as_of: date,
    reducer: str = "mean",
    max_offset_m: float = 300,
    minimum_clear_fraction: float = 0.25,
    thresholds: dict | None = None,
) -> None:
    if (
        as_of > date.today()
        or reducer not in {"mean", "p85", "p90", "p95"}
        or not math.isfinite(minimum_clear_fraction)
        or not 0 < minimum_clear_fraction <= 1
    ):
        raise ValueError("Invalid as-of date, reducer or clear-pixel threshold")
    thresholds = dict(DEFAULT_THRESHOLDS if thresholds is None else thresholds)
    if set(thresholds) != set(DEFAULT_THRESHOLDS) or any(
        not math.isfinite(value) or value <= 0 for value in thresholds.values()
    ):
        raise ValueError("Bridge thresholds must be finite and positive for all four indices")
    if out.exists() or out.with_suffix(".run.json").exists():
        raise ValueError("Refusing to overwrite an experiment run")
    approved = reviewed(review, manifest)
    frozen = json.loads(manifest.read_text())
    if digest(parquet) != frozen["parquet_sha256"]:
        raise ValueError("Parquet changed since sample preparation")
    source = candidates(parquet).set_index("contractId")
    if not set(approved["contractId"]).issubset(source.index):
        raise ValueError("Reviewed IDs are outside the bridge shortlist")
    # Always use original coordinates and dates, never reviewer-edited metadata.
    selected = approved.drop(
        columns=["latitude", "longitude", "startDate", "completionDate"], errors="ignore"
    ).merge(
        source[["latitude", "longitude", "startDate", "completionDate"]],
        left_on="contractId",
        right_index=True,
        validate="1:1",
    )
    geometries = verified_geometries(geometry, selected, max_offset_m)
    from bridge_imagery import assess
    from calibrate_classifier import init_gee
    from road_imagery import COLLECTION, SCALE_M

    paths = {
        "review_sha256": review,
        "manifest_sha256": manifest,
        "geometry_sha256": geometry,
        "parquet_sha256": parquet,
    }
    checksums = {key: digest(path) for key, path in paths.items()}
    ee = init_gee()
    records = []
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        for row in selected.itertuples():
            records.append(
                assess(
                    ee,
                    row,
                    geometries[row.contractId],
                    as_of,
                    reducer,
                    thresholds,
                    minimum_clear_fraction,
                )
            )
            print(f"[bridges] {len(records)}/{len(selected)} {row.contractId}", flush=True)
        # Refuse to certify inputs that changed while a service run was in progress.
        if any(digest(path) != checksums[key] for key, path in paths.items()):
            raise ValueError("Experiment input changed during the imagery run")
    except Exception:
        pd.DataFrame(records).to_csv(out.with_suffix(".partial.csv"), index=False)
        raise
    pd.DataFrame(records).to_csv(out, index=False)
    validate_predictions(out, approved)
    code = Path(__file__).resolve().parent
    write_json(
        out.with_suffix(".run.json"),
        {
            "schema_version": 1,
            "kind": KIND,
            **checksums,
            "predictions_sha256": digest(out),
            "method": "dated-bridge-corridors-v1",
            "as_of": as_of.isoformat(),
            "completed_at_utc": datetime.now(UTC).isoformat(),
            "collection": COLLECTION,
            "scale_m": SCALE_M,
            "window_days": 365,
            "clear_scl_classes": [4, 5, 6],
            "reducer": reducer,
            "minimum_clear_fraction": minimum_clear_fraction,
            "max_geometry_offset_m": max_offset_m,
            "max_approach_gap_m": 60,
            "classifier_thresholds": thresholds,
            "water_width_gate_applied": False,
            "code_sha256": {
                name: digest(code / name)
                for name in [
                    "bridge_experiment.py",
                    "bridge_geometry.py",
                    "bridge_imagery.py",
                    "experiment_common.py",
                    "road_imagery.py",
                    "calibrate_classifier.py",
                    "category_candidates.py",
                    "../ghostwatch/core/classifier.py",
                ]
            },
        },
    )


def metrics(rows: pd.DataFrame) -> dict:
    signal = rows.rename(columns={"crossing_class": "change_class"})
    not_visible = rows.loc[rows["label"].eq("not_visible")]
    return {
        **classification_metrics(signal),
        "construction_on_not_visible": rate(
            int(not_visible["crossing_class"].eq("construction_detected").sum()), len(not_visible)
        ),
        "label_counts": {
            label: int(rows["label"].eq(label).sum())
            for label in ["built", "not_visible", "cannot_tell"]
        },
        "crossing_class_counts": {
            label: int(rows["crossing_class"].eq(label).sum()) for label in sorted(CLASSES)
        },
        "assessability": rate(int(rows["crossing_class"].ne("insufficient_data").sum()), len(rows)),
        "abstention": rate(int(rows["crossing_class"].eq("insufficient_data").sum()), len(rows)),
        "approach_change_with_unresolved_crossing": int(
            (
                (
                    rows["approach_a_class"].eq("construction_detected")
                    | rows["approach_b_class"].eq("construction_detected")
                )
                & ~rows["crossing_class"].eq("construction_detected")
            ).sum()
        ),
    }


def evaluate(
    review: Path, manifest: Path, geometry: Path, predictions: Path, run_path: Path
) -> dict:
    approved = reviewed(review, manifest)
    record = json.loads(run_path.read_text())
    verify_artifacts(
        record,
        KIND,
        {
            "review_sha256": review,
            "manifest_sha256": manifest,
            "geometry_sha256": geometry,
            "predictions_sha256": predictions,
        },
    )
    pred = validate_predictions(predictions, approved)
    joined = approved.merge(pred, on="contractId", validate="1:1", suffixes=("", "_prediction"))
    held_out = joined.loc[joined["split"].eq("evaluation")]
    if held_out.empty:
        raise ValueError("No approved held-out bridge projects")
    sample = read_csv(review)
    return {
        "schema_version": 1,
        "kind": KIND,
        "split": "evaluation",
        "publication_ready": False,
        "run_sha256": digest(run_path),
        **{
            key: record[key]
            for key in [
                "review_sha256",
                "manifest_sha256",
                "geometry_sha256",
                "predictions_sha256",
                "parquet_sha256",
            ]
        },
        "sample_count": len(sample),
        "approved_count": len(approved),
        "rejected_count": len(sample) - len(approved),
        "regional_review_counts": sample.groupby(["region", "split", "review_status"])
        .size()
        .rename("count")
        .reset_index()
        .to_dict("records"),
        "overall": metrics(held_out),
        "by_crossing_type": {
            kind: metrics(held_out.loc[held_out["crossing_type"].eq(kind)])
            for kind in sorted(CROSSING_TYPES)
        },
        "water_width_hypothesis": {
            "cutoff_m": 30,
            "gate_applied": False,
            "groups": {
                group: metrics(
                    held_out.loc[
                        held_out["crossing_type"].eq("water") & held_out["width_group"].eq(group)
                    ]
                )
                for group in ["below_30m", "at_least_30m"]
            },
            "note": "Descriptive comparison only; a width cutoff is not validated by this report.",
        },
        "note": "Experimental crossing signals, not completion findings or production tiers. "
        "Wilson intervals ignore spatial correlation and sampling weights.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--parquet", type=Path, default=PARQUET)
    prep.add_argument("--sample", type=int, default=100)
    prep.add_argument("--seed", type=int, default=42)
    prep.add_argument("--out", type=Path, required=True)
    for name in ["run", "evaluate"]:
        cmd = commands.add_parser(name)
        for field in ["review", "manifest", "geometry", "out"]:
            cmd.add_argument("--" + field, type=Path, required=True)
        if name == "run":
            cmd.add_argument("--parquet", type=Path, default=PARQUET)
            cmd.add_argument("--as-of", type=date.fromisoformat, default=date.today())
            cmd.add_argument("--reducer", choices=["mean", "p85", "p90", "p95"], default="mean")
            cmd.add_argument("--max-offset-m", type=float, default=300)
            cmd.add_argument("--minimum-clear-fraction", type=float, default=0.25)
            for band, threshold in DEFAULT_THRESHOLDS.items():
                cmd.add_argument("--" + band + "-threshold", type=float, default=threshold)
        else:
            cmd.add_argument("--predictions", type=Path, required=True)
            cmd.add_argument("--run", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.parquet, args.out, args.sample, args.seed)
    elif args.command == "run":
        run(
            args.parquet,
            args.review,
            args.manifest,
            args.geometry,
            args.out,
            args.as_of,
            args.reducer,
            args.max_offset_m,
            args.minimum_clear_fraction,
            {band: getattr(args, band + "_threshold") for band in DEFAULT_THRESHOLDS},
        )
    else:
        if args.out.exists():
            raise ValueError("Refusing to overwrite an evaluation report")
        write_json(
            args.out,
            evaluate(args.review, args.manifest, args.geometry, args.predictions, args.run),
        )


if __name__ == "__main__":
    main()
