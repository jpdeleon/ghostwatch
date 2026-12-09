"""Measure explicitly accepted roads without certifying an incomplete experiment.

This pilot cannot be consumed as a release artifact. It preserves frozen splits,
uses the existing imagery/classifier method, and never supplies missing reviews.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
from experiment_common import LABELS, classification_metrics, digest
from new_road_experiment import candidates
from prepare_imagery_review import ROOT, samples, write_json


def accepted_roads(decision: dict, packet: dict, rows: list[dict], packet_dir: Path) -> list[dict]:
    if decision.get("kind") != "recorded_user_review_decision":
        raise ValueError("Need an explicit recorded user decision")
    if not str(decision.get("reviewer_name") or "").strip():
        raise ValueError("A named reviewer is required")
    for category in {p["category"] for p in rows}:
        sample = ROOT / "data/experiments" / category / "sample.csv"
        expected = {
            "sample_sha256": digest(sample),
            "manifest_sha256": digest(sample.with_suffix(".manifest.json")),
        }
        if packet.get("frozen_samples", {}).get(category) != expected:
            raise ValueError("Packet frozen sample or manifest checksum differs")
    frozen = {(p["category"], p["contractId"]): p for p in rows}
    imagery = {(p["category"], p["contractId"]): p for p in packet["projects"]}
    if len(imagery) != len(packet["projects"]):
        raise ValueError("Duplicate packet project ID")
    seen, selected = set(), []
    for record in decision["projects"]:
        key = (record["category"], record["contractId"])
        if key in seen or key not in frozen:
            raise ValueError("Duplicate or unfrozen approval ID")
        seen.add(key)
        if key[0] != "new_roads":
            continue
        if record["eligibility_status"] != "approved" or record["label"] not in LABELS:
            raise ValueError("Road approval is incomplete")
        project = imagery.get(key)
        if (
            project is None
            or project.get("sample") != frozen[key]
            or project.get("split") != frozen[key]["split"]
        ):
            raise ValueError("Packet project differs from the frozen sample")
        pair = project["imagery"]
        if not pair["within_windows"]:
            raise ValueError("Accepted road has no verified independent image pair")
        sha = "|".join(pair[name]["image_sha256"] for name in ["before", "after"])
        if sha != record["images_sha"]:
            raise ValueError("Images changed after the user decision")
        for name in ["before", "after"]:
            image = (packet_dir / pair[name]["image"]).resolve()
            if not image.is_relative_to(packet_dir.resolve()):
                raise ValueError("Image is outside the packet")
            if digest(image) != pair[name]["image_sha256"]:
                raise ValueError("Independent image checksum differs")
        selected.append({**frozen[key], "label": record["label"]})
    if not selected:
        raise ValueError("No accepted road proposals")
    return selected


def run(decision_path: Path, packet_path: Path, parquet: Path, out: Path, as_of: date) -> None:
    if as_of > date.today():
        raise ValueError("Future as-of date")
    if out.exists():
        raise ValueError("Refusing to overwrite a pilot directory")
    decision = json.loads(decision_path.read_text())
    packet = json.loads(packet_path.read_text())
    rows = samples()
    approved = accepted_roads(decision, packet, rows, packet_path.parent)
    manifest = ROOT / "data/experiments/new_roads/sample.manifest.json"
    if digest(parquet) != json.loads(manifest.read_text())["parquet_sha256"]:
        raise ValueError("Source differs from the frozen parquet")
    source = candidates(parquet).set_index("contractId")
    ids = [p["contractId"] for p in approved]
    if not set(ids).issubset(source.index):
        raise ValueError("Approval outside the source shortlist")
    paths = {
        "decision": decision_path,
        "packet": packet_path,
        "manifest": manifest,
        "sample": ROOT / "data/experiments/new_roads/sample.csv",
        "parquet": parquet,
    }
    checksums = {name: digest(path) for name, path in paths.items()}
    out.mkdir(parents=True)
    write_json(out / "accepted-labels.json", approved)
    write_json(out / "user-decision.json", decision)
    from calibrate_classifier import init_gee
    from road_imagery import COLLECTION, assess

    from ghostwatch.config import get_settings

    settings = get_settings()
    thresholds = {
        "ndbi": settings.ndbi_change_threshold,
        "ndvi": settings.ndvi_change_threshold,
        "bsi": settings.bsi_change_threshold,
    }
    ee = init_gee()
    ee.data.setDeadline(120_000)
    measured = []
    try:
        for row in source.loc[ids].reset_index().itertuples():
            measured.append(assess(ee, row, as_of, 500, "mean", thresholds))
            pd.DataFrame(measured).to_csv(out / "measurements.partial.csv", index=False)
            print(f"[road pilot] {len(measured)}/{len(ids)} {row.contractId}", flush=True)
        if any(digest(path) != checksums[name] for name, path in paths.items()):
            raise ValueError("Pilot inputs changed during measurement")
    except Exception as error:
        write_json(out / "failure.json", {"error": type(error).__name__, "reason": str(error)})
        raise
    predictions = pd.DataFrame(measured)
    predictions.to_csv(out / "measurements.csv", index=False)
    joined = pd.DataFrame(approved).merge(predictions, on="contractId", validate="1:1")
    held_out = joined.loc[joined["split"].eq("evaluation")]
    code = Path(__file__).parent
    report = {
        "schema_version": 1,
        "kind": "approved_road_pilot",
        "publication_ready": False,
        "release_artifact": False,
        "full_sample_review_complete": False,
        "reviewer": decision["reviewer_name"],
        "label_provenance": "AI proposals explicitly accepted by the user",
        "independent_review_certified": decision.get("independent_review_certified", False),
        "approved_road_count": len(approved),
        "measured_count": len(predictions),
        "class_counts": predictions["change_class"].value_counts().to_dict(),
        "reason_counts": predictions["reason"].value_counts().to_dict(),
        "held_out_descriptive_metrics": classification_metrics(held_out),
        "held_out_label_counts": held_out["label"].value_counts().to_dict(),
        "limitations": [
            "Remaining frozen sample rows have not completed review; "
            "this is not the full experiment.",
            "User-accepted AI labels do not independently certify imagery or contract association.",
            "A cannot_tell held-out label supplies no detection/absence accuracy denominator.",
            "Bridge measurements require separately verified crossing and approach geometry.",
            "Thresholds and parameters are existing defaults, without tuning on these predictions.",
        ],
        "parameters": {
            "as_of": as_of.isoformat(),
            "buffer_m": 500,
            "reducer": "mean",
            "classifier_thresholds": thresholds,
            "collection": COLLECTION,
            "scale_m": 20,
            "window_days": 365,
            "clear_scl_classes": [4, 5, 6],
            "minimum_clear_fraction": 0.25,
        },
        "input_sha256": checksums,
        "measurements_sha256": digest(out / "measurements.csv"),
        "accepted_labels_sha256": digest(out / "accepted-labels.json"),
        "code_sha256": {
            name: digest(code / name)
            for name in [
                "approved_road_pilot.py",
                "road_imagery.py",
                "calibrate_classifier.py",
                "experiment_common.py",
                "../ghostwatch/core/classifier.py",
            ]
        },
        "completed_at_utc": datetime.now(UTC).isoformat(),
    }
    write_json(out / "pilot.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decision", type=Path, required=True)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument(
        "--parquet", type=Path, default=ROOT / "data/raw/dpwh/dpwh_projects.parquet"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args()
    run(args.decision, args.packet, args.parquet, args.out, args.as_of)
