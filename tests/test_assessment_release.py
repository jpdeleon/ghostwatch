"""Release and preview contracts using synthetic test bundles, never public data."""

import copy
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assessment_preview as preview  # noqa: E402
import assessment_release as release  # noqa: E402
import bake_projects as bake  # noqa: E402
import bridge_experiment as bridge  # noqa: E402
import new_road_experiment as road  # noqa: E402

from tests.test_bridge_experiment import feature  # noqa: E402


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def bundle(root, category, parquet=None):
    root.mkdir(parents=True)
    if parquet is None:
        parquet = root / "source.parquet"
        records = []
        for kind, prefix, description in [
            ("Roads", "r", "Construction of bypass road"),
            ("Bridges, Roads", "b", "Construction of new bridge"),
            ("Flood Control and Drainage", "f", "Construction of flood control"),
            ("Roads", "x", "Rehabilitation of existing road"),
        ]:
            for i in range(6 if prefix in {"r", "b"} else 1):
                records.append(
                    {
                        "contractId": f"{prefix}{i:03d}",
                        "description": description,
                        "componentCategories": kind,
                        "status": "Completed",
                        "contractor": "TEST ONLY",
                        "budget": 100.0,
                        "location": {"region": "A", "province": "B"},
                        "latitude": 14.0,
                        "longitude": 121.0,
                        "infraYear": 2020,
                        "startDate": "2020-06-01",
                        "completionDate": "2021-06-01",
                    }
                )
        pd.DataFrame(records).to_parquet(parquet)
    module = road if category == "new_roads" else bridge
    sample = root / "sample.csv"
    module.prepare(parquet, sample, 6, 42)
    df = (
        module.read_csv(sample)
        if module is road
        else release.pd.read_csv(sample, dtype={"contractId": str}, keep_default_na=False)
    )
    df["review_status"] = "approved"
    df["label"] = "built"
    for column in ["before_source", "after_source", "reviewer"]:
        df[column] = "SYNTHETIC test evidence, not imagery results"
    held_out = df.index[df["split"].eq("evaluation")].tolist()
    absent = df.loc[held_out[-1], "contractId"]
    df.loc[held_out[-1], "label"] = "not_visible"
    unassessable = df.loc[df["split"].eq("tuning"), "contractId"].iloc[0]
    if category == "bridges":
        df["crossing_type"] = "water"
        df["channel_width_m"] = "20"
        df["channel_width_source"] = "SYNTHETIC width"
    review = root / "review.csv"
    df.to_csv(review, index=False)
    manifest = sample.with_suffix(".manifest.json")
    geometry = root / "geometry.geojson"
    if category == "bridges":
        write_json(
            geometry,
            {"type": "FeatureCollection", "features": [feature(pid) for pid in df.contractId]},
        )
    predictions = root / "predictions.csv"
    rows = []
    for pid in df.contractId:
        classification = (
            "no_change"
            if pid == absent
            else "insufficient_data"
            if pid == unassessable
            else "construction_detected"
        )
        row = {"contractId": pid}
        prefix = "" if category == "new_roads" else "crossing_"
        row["change_class" if not prefix else "crossing_class"] = classification
        row.update(
            {
                prefix + band + "_d": 0.0 if pid == absent else 0.3
                for band in ["ndbi", "ndvi", "bsi", "ndwi"]
            }
        )
        if category == "bridges":
            row.update(
                approach_a_class="construction_detected", approach_b_class="construction_detected"
            )
        rows.append(row)
    pd.DataFrame(rows).to_csv(predictions, index=False)
    parameters = {
        "as_of": "2026-12-07",
        "reducer": "mean",
        "classifier_thresholds": {"ndbi": 0.1, "ndvi": 0.15, "bsi": 0.1},
        "scale_m": 20,
        "window_days": 365,
        "clear_scl_classes": [4, 5, 6],
        "minimum_clear_fraction": 0.25,
    }
    parameters.update(
        {"buffer_m": 500}
        if category == "new_roads"
        else {
            "max_geometry_offset_m": 300,
            "max_approach_gap_m": 60,
            "water_width_gate_applied": False,
        }
    )
    method = "dated-road-point-v1" if category == "new_roads" else "dated-bridge-corridors-v1"
    run = root / "predictions.run.json"
    run_record = {
        "schema_version": 1,
        "kind": category,
        "method": method,
        **parameters,
        "parquet_sha256": release.digest(parquet),
        "review_sha256": release.digest(review),
        "manifest_sha256": release.digest(manifest),
        "predictions_sha256": release.digest(predictions),
        "code_sha256": {"synthetic_test_code": "a" * 64},
    }
    if category == "bridges":
        run_record["geometry_sha256"] = release.digest(geometry)
    write_json(run, run_record)
    report = (
        road.evaluate(review, manifest, predictions, run)
        if category == "new_roads"
        else bridge.evaluate(review, manifest, geometry, predictions, run)
    )
    evaluation = root / "evaluation.json"
    write_json(evaluation, report)
    decision = {
        "reviewer": "SYNTHETIC reviewer",
        "reviewed_at": date.today().isoformat(),
        "notes": "SYNTHETIC approval for offline testing only",
        "status": "approved",
        "coverage_review": "SYNTHETIC coverage reviewed",
        "errors_review": "SYNTHETIC errors reviewed",
        "abstentions_review": "SYNTHETIC abstentions reviewed",
        "uncertainty_review": "SYNTHETIC uncertainty reviewed",
        "criteria": [
            {
                "metric": ("overall." if category == "bridges" else "") + "detection_on_built",
                "operator": ">=",
                "threshold": 1.0,
                "minimum_denominator": 1,
            }
        ],
    }
    paths = {
        "review": review,
        "manifest": manifest,
        "predictions": predictions,
        "run": run,
        "evaluation": evaluation,
    }
    if category == "bridges":
        paths["geometry"] = geometry
    document = {
        "schema_version": 1,
        "kind": "assessment_release",
        "release_id": "test-" + category,
        "category": category,
        "source_sha256": release.digest(parquet),
        "method": method,
        "parameters": parameters,
        "decision": decision,
        "artifacts": {
            name: {"path": path.name, "sha256": release.digest(path)}
            for name, path in paths.items()
        },
        "projects": [
            {
                "contractId": pid,
                "tier": (
                    "NOT_VISIBLE"
                    if pid == absent
                    else "UNVERIFIED"
                    if pid == unassessable
                    else "VERIFIED"
                ),
                "eligible": True,
                "assessable": pid != unassessable,
                **{key: decision[key] for key in ["reviewer", "reviewed_at", "notes"]},
                **(
                    {
                        "absence_review": {
                            key: decision[key] for key in ["reviewer", "reviewed_at", "notes"]
                        }
                    }
                    if pid == absent
                    else {}
                ),
            }
            for pid in df.contractId
        ],
    }
    path = root / "release.json"
    write_json(path, document)
    return path, parquet, document


@pytest.mark.parametrize("category", ["new_roads", "bridges"])
def test_reviewed_release_applies_direct_tiers_and_retains_context(tmp_path, category):
    path, parquet, document = bundle(tmp_path / "bundle", category)
    accepted = release.load_release(path, parquet)
    frame = bake.build_frame(
        {"f000": {"change_class": "construction_detected", "ndbi_d": 0.4, "ndvi_d": -0.4}},
        [accepted],
        parquet,
    )
    rows = frame.set_index("id")
    for project in document["projects"]:
        row = rows.loc[project["contractId"]]
        assert row.verification_status == project["tier"]
        assert pd.isna(row.absence_score)  # never use flood cutoffs for release tiers
    assert rows.loc["f000", "verification_status"] == "VERIFIED"
    assert rows.loc["x000", "verification_status"] == "UNVERIFIED"  # unrelated road is context
    if category == "new_roads":
        assert rows.loc["b000", "verification_status"] == "UNVERIFIED"
        assert int(frame.project_type.eq("ROAD").sum()) == 7
    features = bake.build_geojson(frame)["data"]["features"]
    assert any(
        row["properties"].get("assessment", {}).get("release_id")
        == accepted.provenance["release_id"]
        for row in features
    )
    stats = bake.build_overview(frame, {})["data"]
    chart = bake.build_charts(frame)["data"]
    assert sum(item["value"] for item in chart["tier_dist"]) == stats["assessed_count"]
    assert stats["not_visible_count"] == 1


@pytest.mark.parametrize(
    "change",
    [
        "category",
        "duplicate",
        "unknown",
        "stale",
        "tier",
        "evidence",
        "criteria",
        "denominator",
        "decision",
        "absence",
        "parameters",
        "unassessable",
        "outside",
        "report",
    ],
)
def test_invalid_release_is_rejected(tmp_path, change):
    path, parquet, doc = bundle(tmp_path / "bundle", "new_roads")
    if change == "category":
        doc["category"] = "bridges"
    elif change == "duplicate":
        doc["projects"].append(copy.deepcopy(doc["projects"][0]))
    elif change == "unknown":
        doc["projects"][0]["contractId"] = "unknown"
    elif change == "stale":
        doc["source_sha256"] = "0" * 64
    elif change == "tier":
        doc["projects"][0]["tier"] = "FRAUD"
    elif change == "evidence":
        (path.parent / doc["artifacts"]["review"]["path"]).write_text("tampered")
    elif change == "criteria":
        doc["decision"]["criteria"][0]["operator"] = "<="
        doc["decision"]["criteria"][0]["threshold"] = 0.0
    elif change == "denominator":
        doc["decision"]["criteria"][0]["minimum_denominator"] = 999
    elif change == "decision":
        del doc["decision"]["uncertainty_review"]
    elif change == "absence":
        next(p for p in doc["projects"] if p["tier"] == "NOT_VISIBLE").pop("absence_review")
    elif change == "parameters":
        doc["parameters"]["buffer_m"] = 999
    elif change == "unassessable":
        project = next(p for p in doc["projects"] if p["tier"] == "UNVERIFIED")
        project.update(tier="VERIFIED", assessable=True)
    elif change == "outside":
        doc["artifacts"]["review"]["path"] = "../review.csv"
    else:
        evaluation = path.parent / doc["artifacts"]["evaluation"]["path"]
        value = json.loads(evaluation.read_text())
        value["detection_on_built"]["rate"] = 0.123
        write_json(evaluation, value)
        doc["artifacts"]["evaluation"]["sha256"] = release.digest(evaluation)
    write_json(path, doc)
    with pytest.raises(ValueError):
        release.load_release(path, parquet)


def test_multiple_releases_and_duplicate_category_rejection(tmp_path):
    roads, parquet, _ = bundle(tmp_path / "roads", "new_roads")
    bridges, _, _ = bundle(tmp_path / "bridges", "bridges", parquet)
    accepted = release.load_releases([roads, bridges], parquet)
    frame = bake.build_frame({}, accepted, parquet)
    assert set(frame.project_type) == {"ROAD", "BRIDGE", "FLOOD_CONTROL"}
    assert int(frame.verification_status.eq("NOT_VISIBLE").sum()) == 2
    with pytest.raises(ValueError, match="Duplicate release"):
        release.load_releases([roads, roads], parquet)


def test_no_release_defaults_and_empty_data(tmp_path):
    _, parquet, _ = bundle(tmp_path / "bundle", "new_roads")
    frame = bake.build_frame({}, parquet=parquet)
    assert set(frame.project_type) == {"FLOOD_CONTROL", "BRIDGE", "ROAD"}
    assert frame.verification_status.eq("UNVERIFIED").all()
    assert "assessment" not in frame
    empty = tmp_path / "empty.parquet"
    pd.read_parquet(parquet).iloc[:0].to_parquet(empty)
    empty_frame = bake.build_frame({}, parquet=empty)
    assert bake.build_geojson(empty_frame)["data"]["features"] == []
    assert bake.build_overview(empty_frame, {})["data"]["total_projects"] == 0
    assert bake.build_charts(empty_frame)["data"]["tier_dist"] == []


def make_dataset(path, frame, releases=None):
    path.mkdir()
    data = {
        "highlights.json": bake.build_geojson(
            frame[frame.verification_status.isin(bake.HIGHLIGHT_TIERS)]
        ),
        "context.json": bake.build_geojson(
            frame[~frame.verification_status.isin(bake.HIGHLIGHT_TIERS)]
        ),
        "overview.json": bake.build_overview(frame, {}),
        "charts.json": bake.build_charts(frame),
    }
    hashes = {name: bake.write_json(path / name, value) for name, value in data.items()}
    bake.write_json(
        path / "manifest.json",
        {
            "sha256": hashes,
            "map_files": {"highlights.json": [], "context.json": []},
            "assessment_releases": [r.provenance for r in releases or []],
            **{
                key: data["overview.json"]["data"][key]
                for key in [
                    "total_projects",
                    "with_coordinates",
                    "assessed_count",
                    "not_visible_count",
                ]
            },
        },
    )


def test_preview_promotion_preserves_assets_and_rolls_back_exactly(tmp_path):
    path, parquet, _ = bundle(tmp_path / "bundle", "new_roads")
    accepted = [release.load_release(path, parquet)]
    target, staged = tmp_path / "public-data", tmp_path / "preview"
    make_dataset(target, bake.build_frame({}, parquet=parquet))
    (target / "cases.json").write_text("original cases")
    (target / "tiles").mkdir()
    (target / "tiles/image.png").write_bytes(b"test image bytes")
    before = preview.tree_hashes(target)
    make_dataset(staged, bake.build_frame({}, accepted, parquet), accepted)
    report = preview.make_preview(staged, target)
    assert report["added_ids"] == []
    assert report["after"]["tiers"]["NOT_VISIBLE"] == 1
    bake.write_json(staged / "preview.json", report)
    backup = tmp_path / "backup"
    preview.promote(staged, target, backup, release.digest(staged / "preview.json"))
    assert (target / "cases.json").read_text() == "original cases"
    assert (target / "tiles/image.png").read_bytes() == b"test image bytes"
    assert preview.hashes(target) == preview.hashes(staged)
    assert preview.tree_hashes(backup) == before
    preview.rollback(target, backup, tmp_path / "archive")
    assert preview.tree_hashes(target) == before


@pytest.mark.parametrize("change", ["preview", "target", "checksum"])
def test_promotion_rejects_unreviewed_or_changed_inputs_without_touching_target(tmp_path, change):
    path, parquet, _ = bundle(tmp_path / "bundle", "new_roads")
    accepted = [release.load_release(path, parquet)]
    target, staged = tmp_path / "public-data", tmp_path / "preview"
    make_dataset(target, bake.build_frame({}, parquet=parquet))
    make_dataset(staged, bake.build_frame({}, accepted, parquet), accepted)
    bake.write_json(staged / "preview.json", preview.make_preview(staged, target))
    checksum = release.digest(staged / "preview.json")
    if change == "checksum":
        checksum = "0" * 64
    else:
        directory = staged if change == "preview" else target
        (directory / "charts.json").write_text("changed dataset")
    before = preview.tree_hashes(target)
    with pytest.raises(ValueError):
        preview.promote(staged, target, tmp_path / "backup", checksum)
    assert preview.tree_hashes(target) == before


def test_cli_validates_bakes_previews_promotes_and_rolls_back(tmp_path):
    root = Path(__file__).resolve().parents[1]

    def cli(script, *args, success=True):
        result = subprocess.run(
            [sys.executable, str(root / "scripts" / script), *map(str, args)],
            cwd=root,
            text=True,
            capture_output=True,
        )
        assert (result.returncode == 0) == success, result.stdout + result.stderr
        return result

    roads, parquet, _ = bundle(tmp_path / "roads", "new_roads")
    bridges, _, _ = bundle(tmp_path / "bridges", "bridges", parquet)
    target, staged, backup = tmp_path / "target", tmp_path / "preview", tmp_path / "backup"
    cli("assessment_release.py", "validate", roads, "--parquet", parquet)
    cli("bake_projects.py", "--parquet", parquet, "--out", target, "--allow-unclassified")
    original = preview.tree_hashes(target)
    cli(
        "bake_projects.py",
        "--parquet",
        parquet,
        "--out",
        staged,
        "--preview-against",
        target,
        "--release",
        roads,
        "--release",
        bridges,
    )
    report = json.loads((staged / "preview.json").read_text())
    assert report["after"]["mapped"] == 14 and report["before"]["mapped"] == 14
    assert report["after"]["tiers"]["NOT_VISIBLE"] == 2
    manifest = json.loads((staged / "manifest.json").read_text())
    overview = json.loads((staged / "overview.json").read_text())["data"]
    assert manifest["total_projects"] == overview["total_projects"] == 14
    assert manifest["assessed_count"] == overview["assessed_count"] == 10
    assert len(manifest["assessment_releases"]) == 2
    assert preview.tree_hashes(target) == original
    cli(
        "bake_projects.py", "--parquet", parquet, "--out", target, "--release", roads, success=False
    )
    cli(
        "assessment_preview.py",
        "promote",
        "--preview",
        staged,
        "--target",
        target,
        "--backup",
        backup,
        "--preview-sha256",
        release.digest(staged / "preview.json"),
    )
    cli(
        "assessment_preview.py",
        "rollback",
        "--target",
        target,
        "--backup",
        backup,
        "--archive",
        tmp_path / "archive",
    )
    assert preview.tree_hashes(target) == original


def test_rollback_refuses_to_discard_later_changes(tmp_path):
    path, parquet, _ = bundle(tmp_path / "bundle", "new_roads")
    accepted = [release.load_release(path, parquet)]
    target, staged, backup = tmp_path / "target", tmp_path / "preview", tmp_path / "backup"
    make_dataset(target, bake.build_frame({}, parquet=parquet))
    make_dataset(staged, bake.build_frame({}, accepted, parquet), accepted)
    bake.write_json(staged / "preview.json", preview.make_preview(staged, target))
    preview.promote(staged, target, backup, release.digest(staged / "preview.json"))
    (target / "cases.json").write_text("later real work")
    before = preview.tree_hashes(target)
    with pytest.raises(ValueError, match="Current dataset changed"):
        preview.rollback(target, backup, tmp_path / "archive")
    assert preview.tree_hashes(target) == before


def test_release_preview_cannot_silently_remove_existing_flood_tiers(tmp_path):
    path, parquet, _ = bundle(tmp_path / "bundle", "new_roads")
    target, staged = tmp_path / "target", tmp_path / "preview"
    classification = {
        "f000": {"change_class": "construction_detected", "ndbi_d": 0.3, "ndvi_d": -0.3}
    }
    frame = bake.build_frame(classification, parquet=parquet)
    make_dataset(target, frame)
    before = preview.tree_hashes(target)
    result = subprocess.run(
        [
            sys.executable,
            str(Path(bake.__file__)),
            "--parquet",
            str(parquet),
            "--release",
            str(path),
            "--out",
            str(staged),
            "--preview-against",
            str(target),
        ],
        text=True,
        capture_output=True,
    )
    assert result.returncode != 0 and "Existing assessments would be lost" in result.stderr
    assert not staged.exists()
    assert preview.tree_hashes(target) == before


def test_source_classification_never_applies_flood_tiers_to_new_classes(tmp_path):
    _, parquet, _ = bundle(tmp_path / "bundle", "new_roads")
    source = pd.read_parquet(parquet)
    additions = []
    for pid, component in [
        ("building", "Buildings and Facilities"),
        ("water", "Water Provision and Storage"),
        ("sewerage", "Septage and Sewerage Plants"),
    ]:
        row = source.iloc[0].to_dict()
        row.update(contractId=pid, componentCategories=component)
        additions.append(row)
    pd.concat([source, pd.DataFrame(additions)], ignore_index=True).to_parquet(parquet)
    classification = {
        pid: {"change_class": "construction_detected", "ndbi_d": 0.4, "ndvi_d": -0.4}
        for pid in ["f000", "r000", "building", "water", "sewerage"]
    }
    frame = bake.build_frame(classification, parquet=parquet).set_index("id")
    assert frame.loc["f000", "verification_status"] == "VERIFIED"
    assert set(frame.loc[["r000", "building", "water", "sewerage"], "verification_status"]) == {
        "UNVERIFIED"
    }
    assert frame.loc[["r000", "building", "water", "sewerage"], "absence_score"].isna().all()
