"""Shared frozen-review, artifact and descriptive metric contracts for experiments."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pandas as pd

LABELS = {"built", "not_visible", "cannot_tell"}
CLASSES = {
    "construction_detected",
    "no_change",
    "partial_construction",
    "vegetation_cleared",
    "insufficient_data",
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"contractId": str}, keep_default_na=False)
    if (
        "contractId" not in df
        or df["contractId"].eq("").any()
        or df["contractId"].duplicated().any()
    ):
        raise ValueError("CSV needs nonempty, unique contractId values")
    return df


def validate_review(path: Path, manifest_path: Path, kind: str) -> pd.DataFrame:
    df = read_csv(path)
    required = {
        "region",
        "split",
        "review_status",
        "label",
        "before_source",
        "after_source",
        "reviewer",
    }
    if not required.issubset(df.columns):
        raise ValueError("Review sheet is missing required review columns")
    manifest = json.loads(manifest_path.read_text())
    if manifest.get("kind") != kind or manifest.get("schema_version") != 1:
        raise ValueError("Wrong experiment kind or manifest schema")
    if any(p["split"] not in {"tuning", "evaluation"} for p in manifest["projects"]):
        raise ValueError("Unknown frozen split")
    expected = {p["contractId"]: p["split"] for p in manifest["projects"]}
    if len(expected) != len(manifest["projects"]) or set(df["contractId"]) != set(expected):
        raise ValueError(
            "Review IDs must match the frozen sample; mark rejected rows instead of deleting"
        )
    if not df["split"].eq(df["contractId"].map(expected)).all():
        raise ValueError("Review split differs from the frozen sample")
    if not df["review_status"].isin(["approved", "rejected"]).all():
        raise ValueError("Finish reviewing every sample row (approved or rejected)")
    approved = df.loc[df["review_status"].eq("approved")].copy()
    if approved.empty or not approved["label"].isin(LABELS).all():
        raise ValueError("Approved rows need built, not_visible or cannot_tell labels")
    if any(
        approved[column].astype(str).str.strip().eq("").any()
        for column in ["before_source", "after_source", "reviewer"]
    ):
        raise ValueError("Approved rows need independent before/after sources and a reviewer")
    rejected = df.loc[df["review_status"].eq("rejected")]
    if not rejected.empty and (
        "notes" not in rejected or rejected["notes"].astype(str).str.strip().eq("").any()
    ):
        raise ValueError("Rejected rows need an exclusion reason in notes")
    return approved


def rate(successes: int, total: int) -> dict:
    if not total:
        return {"numerator": successes, "denominator": 0, "rate": None, "wilson95": None}
    p, z = successes / total, 1.96
    center = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return {
        "numerator": successes,
        "denominator": total,
        "rate": p,
        "wilson95": [max(0, center - half), min(1, center + half)],
    }


def verify_artifacts(record: dict, kind: str, paths: dict[str, Path]) -> None:
    if record.get("kind") != kind or record.get("schema_version") != 1:
        raise ValueError("Wrong experiment kind or run schema")
    for key, path in paths.items():
        if record.get(key) != digest(path):
            raise ValueError(f"Experiment artifact changed: {key}")


def classification_metrics(rows: pd.DataFrame) -> dict:
    known = rows.loc[~rows["label"].eq("cannot_tell")]
    built = known.loc[known["label"].eq("built")]
    absent = known.loc[known["label"].eq("not_visible")]
    return {
        "count": len(rows),
        "cannot_tell": int(rows["label"].eq("cannot_tell").sum()),
        "detection_on_built": rate(
            int(built["change_class"].eq("construction_detected").sum()), len(built)
        ),
        "no_change_on_built": rate(int(built["change_class"].eq("no_change").sum()), len(built)),
        "no_change_on_not_visible": rate(
            int(absent["change_class"].eq("no_change").sum()), len(absent)
        ),
        "inconclusive_on_known": rate(
            int(
                known["change_class"]
                .isin(["insufficient_data", "partial_construction", "vegetation_cleared"])
                .sum()
            ),
            len(known),
        ),
    }
