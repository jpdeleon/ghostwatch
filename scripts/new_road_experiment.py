"""Prepare, run and independently evaluate the new-road calibration experiment."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
from category_candidates import PARQUET, completed_geocoded, new_roads
from experiment_common import (
    CLASSES,
    LABELS,
    classification_metrics,
    digest,
    read_csv,
    validate_review,
    verify_artifacts,
)
from experiment_common import (
    rate as rate,
)


def candidates(parquet: Path) -> pd.DataFrame:
    df = new_roads(completed_geocoded(pd.read_parquet(parquet)))
    df["contractId"] = df["contractId"].astype(str)
    if df["contractId"].duplicated().any():
        raise ValueError("Candidate source has duplicate contract IDs")
    return df


def prepare(parquet: Path, out: Path, sample: int, seed: int) -> pd.DataFrame:
    if sample < 2:
        raise ValueError("Sample must contain at least two projects")
    if out.exists() or out.with_suffix(".manifest.json").exists():
        raise ValueError("Refusing to overwrite a review sheet or manifest")
    df = candidates(parquet)
    df["region"] = df["location"].map(
        lambda loc: (loc.get("region") or "Unknown") if isinstance(loc, dict) else "Unknown"
    )
    df["_order"] = df["contractId"].map(
        lambda pid: hashlib.sha256(f"{seed}:{pid}".encode()).hexdigest()
    )
    # Round-robin regional sampling gives small regions representation. This is
    # deliberately balanced, not a prevalence-weighted national accuracy estimate.
    df = df.sort_values(["region", "_order"])
    df["_rank"] = df.groupby("region").cumcount()
    df = df.sort_values(["_rank", "_order"]).head(sample).copy()
    if len(df) < 2:
        raise ValueError("Not enough eligible projects")
    # Freeze the split before labels or predictions exist.
    df = df.sort_values("_order")
    held_out = max(1, round(len(df) * 0.3))
    df["split"] = ["evaluation"] * held_out + ["tuning"] * (len(df) - held_out)
    for col in ["review_status", "label", "before_source", "after_source", "reviewer", "notes"]:
        df[col] = "pending" if col == "review_status" else ""
    columns = [
        "contractId",
        "description",
        "region",
        "latitude",
        "longitude",
        "infraYear",
        "startDate",
        "completionDate",
        "split",
        "review_status",
        "label",
        "before_source",
        "after_source",
        "reviewer",
        "notes",
    ]
    out.parent.mkdir(parents=True, exist_ok=True)
    df[columns].to_csv(out, index=False)
    manifest = {
        "schema_version": 1,
        "kind": "new_roads",
        "parquet_sha256": digest(parquet),
        "seed": seed,
        "sampling": "region-balanced round-robin",
        "count": len(df),
        "projects": df[["contractId", "split"]].to_dict("records"),
        "review_sheet_sha256": digest(out),
    }
    out.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return df


def reviewed(path: Path, manifest_path: Path) -> pd.DataFrame:
    return validate_review(path, manifest_path, "new_roads")


def run(
    parquet: Path, review: Path, manifest: Path, out: Path, buffer: int, reducer: str, as_of: date
):
    if buffer <= 0 or reducer not in {"mean", "p85", "p90", "p95"} or as_of > date.today():
        raise ValueError("Invalid buffer, reducer or future as-of date")
    approved = reviewed(review, manifest)
    frozen = json.loads(manifest.read_text())
    if digest(parquet) != frozen["parquet_sha256"]:
        raise ValueError("Parquet changed since sample preparation")
    source = candidates(parquet)
    eligible = set(source["contractId"])
    if not set(approved["contractId"]).issubset(eligible):
        raise ValueError("Reviewed IDs are outside the new-road shortlist")
    if out.exists() or out.with_suffix(".run.json").exists():
        raise ValueError("Refusing to overwrite an experiment run")
    out.parent.mkdir(parents=True, exist_ok=True)
    from calibrate_classifier import init_gee
    from road_imagery import COLLECTION, assess

    from ghostwatch.config import get_settings

    settings = get_settings()
    thresholds = {
        "ndbi": settings.ndbi_change_threshold,
        "ndvi": settings.ndvi_change_threshold,
        "bsi": settings.bsi_change_threshold,
    }
    if any(not math.isfinite(value) or value <= 0 for value in thresholds.values()):
        raise ValueError("Classifier thresholds must be finite and positive")
    ee = init_gee()
    selected = source.set_index("contractId").loc[approved["contractId"]].reset_index()
    records = []
    try:
        for row in selected.itertuples():
            records.append(assess(ee, row, as_of, buffer, reducer, thresholds))
            print(f"[new-roads] {len(records)}/{len(selected)} {row.contractId}", flush=True)
    except Exception:
        # Keep finished results for inspection; a partial run never gets a .run.json.
        pd.DataFrame(records).to_csv(out.with_suffix(".partial.csv"), index=False)
        raise
    pd.DataFrame(records).to_csv(out, index=False)
    predictions = read_csv(out)
    if set(predictions["contractId"]) != set(approved["contractId"]):
        raise ValueError("Calibration did not return every reviewed ID; run is incomplete")
    record = {
        "schema_version": 1,
        "kind": "new_roads",
        "review_sha256": digest(review),
        "manifest_sha256": digest(manifest),
        "parquet_sha256": digest(parquet),
        "predictions_sha256": digest(out),
        "buffer_m": buffer,
        "reducer": reducer,
        "classifier_thresholds": thresholds,
        "method": "dated-road-point-v1",
        "as_of": as_of.isoformat(),
        "completed_at_utc": datetime.now(UTC).isoformat(),
        "collection": COLLECTION,
        "scale_m": 20,
        "window_days": 365,
        "clear_scl_classes": [4, 5, 6],
        "minimum_clear_fraction": 0.25,
        "code_sha256": {
            "runner": digest(Path(__file__)),
            "common": digest(Path(__file__).with_name("experiment_common.py")),
            "imagery": digest(Path(__file__).with_name("road_imagery.py")),
            "calibration": digest(Path(__file__).with_name("calibrate_classifier.py")),
            "candidate_selection": digest(Path(__file__).with_name("category_candidates.py")),
            "classifier": digest(
                Path(__file__).resolve().parent.parent / "ghostwatch/core/classifier.py"
            ),
        },
    }
    out.with_suffix(".run.json").write_text(json.dumps(record, indent=2) + "\n")


def evaluate(review: Path, manifest: Path, predictions: Path, run_path: Path) -> dict:
    approved = reviewed(review, manifest)
    sample = read_csv(review)
    record = json.loads(run_path.read_text())
    verify_artifacts(
        record,
        "new_roads",
        {
            "review_sha256": review,
            "manifest_sha256": manifest,
            "predictions_sha256": predictions,
        },
    )
    pred = read_csv(predictions)
    if set(pred["contractId"]) != set(approved["contractId"]):
        raise ValueError("Predictions must cover exactly the approved sample")
    if not pred["change_class"].isin(CLASSES).all():
        raise ValueError("Unknown prediction class")
    joined = approved.merge(pred[["contractId", "change_class"]], on="contractId", validate="1:1")
    rows = joined.loc[joined["split"].eq("evaluation")]
    if rows.empty:
        raise ValueError("No approved held-out evaluation projects")
    return {
        "schema_version": 1,
        "kind": "new_roads",
        "split": "evaluation",
        "publication_ready": False,
        "run_sha256": digest(run_path),
        "review_sha256": digest(review),
        "predictions_sha256": digest(predictions),
        "sample_count": len(sample),
        "approved_count": len(approved),
        "rejected_count": len(sample) - len(approved),
        "review_counts_by_split": {
            split: {
                status: int((sample["split"].eq(split) & sample["review_status"].eq(status)).sum())
                for status in ["approved", "rejected"]
            }
            for split in ["tuning", "evaluation"]
        },
        "regional_counts": (
            sample.groupby(["region", "split", "review_status"])
            .size()
            .rename("count")
            .reset_index()
            .to_dict("records")
        ),
        "evaluation_label_counts": {
            label: int(rows["label"].eq(label).sum()) for label in sorted(LABELS)
        },
        "evaluation_class_counts": {
            label: int(rows["change_class"].eq(label).sum()) for label in sorted(CLASSES)
        },
        "tuning_count": int(approved["split"].eq("tuning").sum()),
        "evaluation_count": len(rows),
        **{key: value for key, value in classification_metrics(rows).items() if key != "count"},
        "note": "Raw classifier classes; no production tier thresholds fitted or approved.",
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    commands = ap.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--parquet", type=Path, default=PARQUET)
    prep.add_argument("--out", type=Path, required=True)
    prep.add_argument("--sample", type=int, default=150)
    prep.add_argument("--seed", type=int, default=42)
    for name in ["run", "evaluate"]:
        cmd = commands.add_parser(name)
        cmd.add_argument("--review", type=Path, required=True)
        cmd.add_argument("--manifest", type=Path, required=True)
        cmd.add_argument("--out", type=Path, required=True)
        if name == "run":
            cmd.add_argument("--parquet", type=Path, default=PARQUET)
            cmd.add_argument("--as-of", type=date.fromisoformat, default=date.today())
            cmd.add_argument("--buffer", type=int, default=500)
            cmd.add_argument("--reducer", choices=["mean", "p85", "p90", "p95"], default="mean")
        else:
            cmd.add_argument("--predictions", type=Path, required=True)
            cmd.add_argument("--run", type=Path, required=True)
    args = ap.parse_args()
    if args.command == "prepare":
        prepare(args.parquet, args.out, args.sample, args.seed)
    elif args.command == "run":
        if args.buffer <= 0:
            raise ValueError("Buffer must be positive")
        run(
            args.parquet,
            args.review,
            args.manifest,
            args.out,
            args.buffer,
            args.reducer,
            args.as_of,
        )
    else:
        if args.out.exists():
            raise ValueError("Refusing to overwrite an evaluation report")
        report = evaluate(args.review, args.manifest, args.predictions, args.run)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
