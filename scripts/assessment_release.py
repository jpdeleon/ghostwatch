"""Validate reviewed release bundles; experiment reports alone never publish tiers."""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

import pandas as pd
from category_candidates import bridge_groups, completed_geocoded, new_roads
from experiment_common import digest
from pydantic import BaseModel, ConfigDict, Field

Text = Annotated[str, Field(min_length=1)]
SHA256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Tier = Literal["VERIFIED", "NOT_VISIBLE", "PARTIAL", "INCONCLUSIVE", "UNVERIFIED"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Artifact(Model):
    path: Text
    sha256: SHA256


class Review(Model):
    reviewer: Text
    reviewed_at: date
    notes: Text


class Criterion(Model):
    metric: Text
    operator: Literal[">=", "<="]
    threshold: Annotated[float, Field(ge=0, le=1)]
    minimum_denominator: Annotated[int, Field(ge=1)]


class Decision(Review):
    status: Literal["approved"]
    coverage_review: Text
    errors_review: Text
    abstentions_review: Text
    uncertainty_review: Text
    criteria: Annotated[list[Criterion], Field(min_length=1)]


class Observation(Review):
    contractId: Text
    tier: Tier
    eligible: bool
    assessable: bool
    absence_review: Review | None = None


class Release(Model):
    schema_version: Literal[1]
    kind: Literal["assessment_release"]
    release_id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$")]
    category: Literal["new_roads", "bridges"]
    source_sha256: SHA256
    method: Text
    parameters: dict[str, Any]
    artifacts: dict[str, Artifact]
    decision: Decision
    projects: Annotated[list[Observation], Field(min_length=1)]


@dataclass
class ValidatedRelease:
    category: str
    observations: dict[str, dict]
    provenance: dict


def artifact_paths(path: Path, release: Release) -> dict[str, Path]:
    required = {"review", "manifest", "predictions", "run", "evaluation"}
    if release.category == "bridges":
        required.add("geometry")
    if set(release.artifacts) != required:
        raise ValueError("Release must link exactly the required experiment artifacts")
    base = path.resolve().parent
    paths = {}
    for name, ref in release.artifacts.items():
        target = (base / ref.path).resolve()
        if Path(ref.path).is_absolute() or not target.is_relative_to(base) or not target.is_file():
            raise ValueError("Artifact paths must name files inside the release bundle")
        if digest(target) != ref.sha256:
            raise ValueError(f"Release artifact changed: {name}")
        paths[name] = target
    return paths


def criteria_pass(decision: Decision, report: dict) -> None:
    seen = set()
    for criterion in decision.criteria:
        if criterion.metric in seen:
            raise ValueError("Duplicate acceptance criterion")
        seen.add(criterion.metric)
        value = report
        for key in criterion.metric.split("."):
            if not isinstance(value, dict) or key not in value:
                raise ValueError("Acceptance criterion references an unknown held-out metric")
            value = value[key]
        if not isinstance(value, dict) or not {"denominator", "rate"}.issubset(value):
            raise ValueError("Acceptance criteria must reference held-out rate metrics")
        measured = value["rate"]
        if (
            value["denominator"] < criterion.minimum_denominator
            or measured is None
            or not math.isfinite(measured)
        ):
            raise ValueError("Acceptance criterion has insufficient evaluation evidence")
        passes = (
            measured >= criterion.threshold
            if criterion.operator == ">="
            else measured <= criterion.threshold
        )
        if not passes:
            raise ValueError(f"Release acceptance criterion failed: {criterion.metric}")


def load_release(path: Path, parquet: Path) -> ValidatedRelease:
    release = Release.model_validate_json(path.read_text())
    for review in [
        release.decision,
        *release.projects,
        *[p.absence_review for p in release.projects if p.absence_review],
    ]:
        if review.reviewed_at > date.today():
            raise ValueError("Release review dates cannot be in the future")
    if release.source_sha256 != digest(parquet):
        raise ValueError("Release source snapshot is stale")
    paths = artifact_paths(path, release)
    record = json.loads(paths["run"].read_text())
    if date.fromisoformat(record["as_of"]) > date.today():
        raise ValueError("Release imagery as-of date cannot be in the future")
    frozen = json.loads(paths["manifest"].read_text())
    if any(item.get("parquet_sha256") != release.source_sha256 for item in [record, frozen]):
        raise ValueError("Experiment and release source snapshots differ")
    expected_method = {"new_roads": "dated-road-point-v1", "bridges": "dated-bridge-corridors-v1"}
    if (
        release.method != expected_method[release.category]
        or record.get("method") != release.method
    ):
        raise ValueError("Wrong category or unsupported assessment method")
    parameter_keys = {
        "as_of",
        "reducer",
        "classifier_thresholds",
        "scale_m",
        "window_days",
        "clear_scl_classes",
        "minimum_clear_fraction",
    }
    parameter_keys |= (
        {"buffer_m"}
        if release.category == "new_roads"
        else {
            "max_geometry_offset_m",
            "max_approach_gap_m",
            "water_width_gate_applied",
        }
    )
    if set(release.parameters) != parameter_keys or any(
        release.parameters[key] != record.get(key) for key in parameter_keys
    ):
        raise ValueError("Release parameters must match the complete effective run configuration")
    json.dumps(release.parameters, allow_nan=False)
    code = record.get("code_sha256", {})
    if not code or any(
        len(value) != 64 or any(c not in "0123456789abcdef" for c in value)
        for value in code.values()
    ):
        raise ValueError("Run must record code checksum provenance")
    if release.category == "new_roads":
        from new_road_experiment import evaluate, reviewed

        report = evaluate(paths["review"], paths["manifest"], paths["predictions"], paths["run"])
    else:
        from bridge_experiment import evaluate, reviewed
        from bridge_geometry import verified_geometries

        report = evaluate(
            paths["review"],
            paths["manifest"],
            paths["geometry"],
            paths["predictions"],
            paths["run"],
        )
    if report != json.loads(paths["evaluation"].read_text()):
        raise ValueError("Held-out report does not reproduce from its linked artifacts")
    criteria_pass(release.decision, report)
    approved = reviewed(paths["review"], paths["manifest"])
    source = completed_geocoded(pd.read_parquet(parquet))
    pool = (
        new_roads(source)
        if release.category == "new_roads"
        else bridge_groups(source)["Remaining new-bridge candidates"]
    )
    pool = pool.assign(contractId=pool["contractId"].astype(str))
    if pool["contractId"].duplicated().any() or not set(approved["contractId"]).issubset(
        pool["contractId"]
    ):
        raise ValueError("Reviewed projects are not uniquely eligible in the release category")
    if release.category == "bridges":
        geometry_rows = approved.drop(columns=["latitude", "longitude"], errors="ignore").merge(
            pool[["contractId", "latitude", "longitude"]],
            on="contractId",
            validate="1:1",
        )
        verified_geometries(paths["geometry"], geometry_rows, record["max_geometry_offset_m"])
    labels = approved.set_index("contractId")
    predictions = pd.read_csv(
        paths["predictions"], dtype={"contractId": str}, keep_default_na=False
    )
    predictions = predictions.set_index("contractId")
    observations = {}
    for project in release.projects:
        pid, tier = project.contractId, project.tier
        if pid in observations or pid not in labels.index:
            raise ValueError("Release IDs must be unique approved experiment projects")
        if not project.eligible or project.assessable != (tier != "UNVERIFIED"):
            raise ValueError("Release eligibility/assessability disagrees with its tier")
        label, prediction = labels.loc[pid], predictions.loc[pid]
        prefix = "" if release.category == "new_roads" else "crossing_"
        change_class = prediction["change_class" if not prefix else "crossing_class"]
        if change_class == "insufficient_data" and tier != "UNVERIFIED":
            raise ValueError("Unassessable crossing/road evidence must stay context")
        if tier == "VERIFIED" and (
            change_class != "construction_detected" or label["label"] != "built"
        ):
            raise ValueError(
                "Construction-visible tiers need crossing/road evidence and a built label"
            )
        if tier == "NOT_VISIBLE" and (
            change_class != "no_change"
            or label["label"] != "not_visible"
            or project.absence_review is None
        ):
            raise ValueError(
                "NOT_VISIBLE needs independent absence review, label and no-change evidence"
            )
        if tier == "PARTIAL" and change_class not in {"partial_construction", "vegetation_cleared"}:
            raise ValueError("Partial tier needs partial crossing/road evidence")
        deltas = {}
        for band in ["ndbi", "ndvi", "bsi", "ndwi"]:
            value = prediction.get(prefix + band + "_d", "")
            if (
                project.assessable
                and (band != "ndwi" or release.category == "bridges")
                and value == ""
            ):
                raise ValueError("Assessed release observations need complete index deltas")
            if value != "" and not math.isfinite(float(value)):
                raise ValueError("Release prediction deltas must be finite")
            deltas[band + "_d"] = float(value) if value != "" else None
        observations[pid] = {
            "tier": tier,
            "change_class": change_class,
            **deltas,
            "assessment": {
                "release_id": release.release_id,
                "category": release.category,
                "method": release.method,
                "as_of": record["as_of"],
                "before_source": label["before_source"],
                "after_source": label["after_source"],
                "reviewed_at": project.reviewed_at.isoformat(),
            },
        }
    return ValidatedRelease(
        release.category,
        observations,
        {
            "release_id": release.release_id,
            "category": release.category,
            "sha256": digest(path),
            "source_sha256": release.source_sha256,
            "method": release.method,
            "parameters": release.parameters,
            "decision": release.decision.model_dump(mode="json"),
            "artifact_sha256": {name: ref.sha256 for name, ref in release.artifacts.items()},
            "project_count": len(observations),
        },
    )


def load_releases(paths: list[Path], parquet: Path) -> list[ValidatedRelease]:
    releases, categories, ids, release_ids = [], set(), set(), set()
    for path in paths:
        release = load_release(path, parquet)
        if (
            release.category in categories
            or ids.intersection(release.observations)
            or release.provenance["release_id"] in release_ids
        ):
            raise ValueError("Duplicate release categories or project IDs")
        release_ids.add(release.provenance["release_id"])
        categories.add(release.category)
        ids.update(release.observations)
        releases.append(release)
    return releases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("schema")
    validate = commands.add_parser("validate")
    validate.add_argument("release", type=Path)
    validate.add_argument("--parquet", type=Path, required=True)
    args = parser.parse_args()
    result = (
        Release.model_json_schema()
        if args.command == "schema"
        else load_release(args.release, args.parquet).provenance
    )
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
