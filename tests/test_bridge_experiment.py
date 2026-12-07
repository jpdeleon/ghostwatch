"""Offline bridge experiment checks; fixtures are synthetic, never published measurements."""

import copy
import hashlib
import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import bridge_experiment as exp  # noqa: E402
import bridge_geometry as geometry  # noqa: E402
import bridge_imagery as imagery  # noqa: E402
import new_road_experiment as road  # noqa: E402


def polygon(left, right, bottom=-0.0001, top=0.0001):
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [121 + left, 14 + bottom],
                [121 + right, 14 + bottom],
                [121 + right, 14 + top],
                [121 + left, 14 + top],
                [121 + left, 14 + bottom],
            ]
        ],
    }


def feature(pid):
    return {
        "type": "Feature",
        "properties": {
            "contractId": pid,
            "verified_contractId": pid,
            "geometry_review_status": "approved",
            "geometry_source": "synthetic geometry for offline tests",
            "geometry_reviewer": "test reviewer",
            "geometry_date": date.today().isoformat(),
        },
        "geometry": {
            "type": "GeometryCollection",
            "geometries": [
                polygon(-0.0002, 0.0002),
                polygon(-0.0005, -0.00021),
                polygon(0.00021, 0.0005),
            ],
        },
    }


@pytest.fixture
def files(tmp_path):
    review, manifest, geo, parquet = [
        tmp_path / name
        for name in [
            "review.csv",
            "sample.manifest.json",
            "geometry.geojson",
            "source.parquet",
        ]
    ]
    df = pd.DataFrame(
        {
            "contractId": ["001", "002", "003", "004", "005", "006"],
            "region": ["A", "B", "A", "B", "A", "B"],
            "split": ["evaluation"] * 4 + ["tuning", "evaluation"],
            "review_status": ["approved"] * 5 + ["rejected"],
            "label": ["built", "built", "not_visible", "cannot_tell", "built", ""],
            "crossing_type": ["water", "water", "flyover", "interchange", "water", ""],
            "channel_width_m": [20, 45, "", "", 15, ""],
            "channel_width_source": ["synthetic measured width"] * 6,
            "before_source": ["independent dated before imagery"] * 6,
            "after_source": ["independent dated after imagery"] * 6,
            "reviewer": ["test reviewer"] * 6,
            "notes": [""] * 5 + ["Existing crossing; outside new-construction scope"],
            "latitude": [14.0] * 6,
            "longitude": [121.0] * 6,
            "startDate": ["2020-06-01"] * 6,
            "completionDate": ["2021-06-01"] * 6,
        }
    )
    df.to_csv(review, index=False)
    parquet.write_text("synthetic source snapshot")
    exp.write_json(
        manifest,
        {
            "schema_version": 1,
            "kind": "bridges",
            "parquet_sha256": exp.digest(parquet),
            "projects": df[["contractId", "split"]].to_dict("records"),
        },
    )
    exp.write_json(
        geo,
        {
            "type": "FeatureCollection",
            "features": [feature(pid) for pid in df["contractId"].iloc[:5]],
        },
    )
    return SimpleNamespace(
        review=review,
        manifest=manifest,
        geometry=geo,
        parquet=parquet,
        source=df,
        out=tmp_path / "predictions.csv",
    )


def mock_run(files, monkeypatch, fail_at=None):
    import calibrate_classifier

    monkeypatch.setattr(exp, "candidates", lambda _: files.source.copy())
    monkeypatch.setattr(calibrate_classifier, "init_gee", lambda: object())
    classes = {
        "001": "construction_detected",
        "002": "no_change",
        "003": "no_change",
        "004": "insufficient_data",
        "005": "no_change",
    }

    def assess(ee, row, *args):
        if row.contractId == fail_at:
            raise RuntimeError("Earth Engine unavailable")
        # Deliberately changing approaches cannot resolve the crossing.
        return {
            "contractId": row.contractId,
            "crossing_class": classes[row.contractId],
            "approach_a_class": "construction_detected",
            "approach_b_class": "construction_detected",
        }

    monkeypatch.setattr(imagery, "assess", assess)
    exp.run(files.parquet, files.review, files.manifest, files.geometry, files.out, date.today())


def report(files):
    return exp.evaluate(
        files.review, files.manifest, files.geometry, files.out, files.out.with_suffix(".run.json")
    )


def test_heldout_metrics_keep_width_groups_types_and_exclusions_separate(files, monkeypatch):
    mock_run(files, monkeypatch)
    result = report(files)
    assert result["publication_ready"] is False
    assert result["sample_count"] == 6 and result["rejected_count"] == 1
    assert result["overall"]["count"] == 4
    assert result["overall"]["detection_on_built"]["rate"] == 0.5
    assert result["overall"]["no_change_on_built"]["denominator"] == 2
    assert result["overall"]["abstention"]["rate"] == 0.25
    assert result["overall"]["approach_change_with_unresolved_crossing"] == 3
    groups = result["water_width_hypothesis"]["groups"]
    assert groups["below_30m"]["detection_on_built"]["rate"] == 1
    assert groups["below_30m"]["count"] == 1  # excludes the tuning example
    assert groups["at_least_30m"]["no_change_on_built"]["rate"] == 1
    assert result["by_crossing_type"]["flyover"]["count"] == 1
    assert result["by_crossing_type"]["interchange"]["cannot_tell"] == 1
    run = json.loads(files.out.with_suffix(".run.json").read_text())
    assert run["geometry_sha256"] == exp.digest(files.geometry)
    assert run["water_width_gate_applied"] is False
    assert run["classifier_thresholds"] == imagery.DEFAULT_THRESHOLDS
    assert "experiment_common.py" in run["code_sha256"]


@pytest.mark.parametrize("artifact", ["review", "manifest", "geometry", "out"])
def test_tampered_artifacts_fail_evaluation(files, monkeypatch, artifact):
    mock_run(files, monkeypatch)
    path = getattr(files, artifact)
    path.write_text(path.read_text() + "\n")
    with pytest.raises(ValueError, match="artifact changed"):
        report(files)


def test_missing_prediction_fails_even_with_updated_checksum(files, monkeypatch):
    mock_run(files, monkeypatch)
    exp.read_csv(files.out).iloc[1:].to_csv(files.out, index=False)
    run_path = files.out.with_suffix(".run.json")
    record = json.loads(run_path.read_text())
    record["predictions_sha256"] = exp.digest(files.out)
    exp.write_json(run_path, record)
    with pytest.raises(ValueError, match="cover exactly"):
        report(files)


def test_cross_kind_run_record_is_rejected(files, monkeypatch):
    mock_run(files, monkeypatch)
    run_path = files.out.with_suffix(".run.json")
    record = json.loads(run_path.read_text())
    record["kind"] = "new_roads"
    exp.write_json(run_path, record)
    with pytest.raises(ValueError, match="kind"):
        report(files)


def test_service_failures_keep_partial_results_without_completed_manifest(files, monkeypatch):
    with pytest.raises(RuntimeError, match="Earth Engine"):
        mock_run(files, monkeypatch, fail_at="003")
    assert not files.out.exists() and not files.out.with_suffix(".run.json").exists()
    assert exp.read_csv(files.out.with_suffix(".partial.csv"))["contractId"].tolist() == [
        "001",
        "002",
    ]


@pytest.mark.parametrize("kind", ["new_roads", "bridges"])
def test_cross_kind_review_artifacts_are_rejected(files, kind):
    data = json.loads(files.manifest.read_text())
    data["kind"] = kind
    exp.write_json(files.manifest, data)
    validate = road.reviewed if kind == "bridges" else exp.reviewed
    with pytest.raises(ValueError, match="kind"):
        validate(files.review, files.manifest)


@pytest.mark.parametrize("change", ["split", "type", "width", "road_width", "source"])
def test_incomplete_or_changed_reviews_fail(files, change):
    df = exp.read_csv(files.review)
    if change == "split":
        df.loc[0, "split"] = "tuning"
    elif change == "type":
        df.loc[0, "crossing_type"] = "unverified"
    elif change == "width":
        df.loc[0, "channel_width_m"] = ""
    elif change == "road_width":
        df.loc[2, "channel_width_m"] = "30"
    else:
        df.loc[0, "before_source"] = "  "
    df.to_csv(files.review, index=False)
    with pytest.raises(ValueError):
        exp.reviewed(files.review, files.manifest)


@pytest.mark.parametrize(
    "change",
    [
        "offset",
        "nan",
        "invalid",
        "duplicate",
        "missing",
        "provenance",
        "wrong_id",
        "overlap",
        "distant_approach",
    ],
)
def test_invalid_geometry_fails_before_service_access(files, monkeypatch, change):
    data = json.loads(files.geometry.read_text())
    first = data["features"][0]
    parts = first["geometry"]["geometries"]
    if change == "offset":
        for part in parts:
            for point in part["coordinates"][0]:
                point[0] += 0.02
    elif change == "nan":
        parts[0]["coordinates"][0][1][0] = float("nan")
    elif change == "invalid":
        points = parts[0]["coordinates"][0]
        points[1], points[2] = points[2], points[1]  # self intersection
    elif change == "duplicate":
        data["features"].append(copy.deepcopy(first))
    elif change == "missing":
        data["features"].pop()
    elif change == "provenance":
        first["properties"]["geometry_reviewer"] = ""
    elif change == "wrong_id":
        first["properties"]["verified_contractId"] = "unrelated"
    elif change == "overlap":
        parts[1] = copy.deepcopy(parts[0])
    else:
        parts[1] = polygon(-0.005, -0.004)
    files.geometry.write_text(json.dumps(data))
    import calibrate_classifier

    monkeypatch.setattr(exp, "candidates", lambda _: files.source.copy())
    monkeypatch.setattr(
        calibrate_classifier, "init_gee", lambda: pytest.fail("Unexpected EE access")
    )
    with pytest.raises(ValueError):
        exp.run(
            files.parquet, files.review, files.manifest, files.geometry, files.out, date.today()
        )


def test_source_point_and_dates_override_edited_review_metadata(files, monkeypatch):
    import calibrate_classifier

    df = exp.read_csv(files.review)
    df["longitude"] = 122  # would make the valid geometry appear offset
    df["startDate"] = "2099-01-01"
    df.to_csv(files.review, index=False)
    monkeypatch.setattr(exp, "candidates", lambda _: files.source.copy())
    monkeypatch.setattr(calibrate_classifier, "init_gee", lambda: object())

    def assess(ee, row, *args):
        assert row.longitude == 121 and row.startDate == "2020-06-01"
        return {
            "contractId": row.contractId,
            **{role + "_class": "no_change" for role in geometry.ROLES},
        }

    monkeypatch.setattr(imagery, "assess", assess)
    exp.run(files.parquet, files.review, files.manifest, files.geometry, files.out, date.today())


@pytest.mark.parametrize("crossing_type", ["water", "flyover", "interchange"])
def test_approach_change_cannot_resolve_cloudy_crossing(crossing_type, monkeypatch):
    parts = feature("001")["geometry"]["geometries"]
    shapes = dict(zip(geometry.ROLES, parts, strict=True))
    before = {"ndbi": 0.0, "ndvi": 0.6, "bsi": 0.0, "ndwi": 0.5, "clear_fraction": 1}
    after = {"ndbi": 0.4, "ndvi": 0.0, "bsi": 0.4, "ndwi": 0.0, "clear_fraction": 1}
    results = iter([{**before, "clear_fraction": 0.01}, after, before, after, before, after])
    monkeypatch.setattr(imagery, "measure", lambda *args: next(results))
    row = SimpleNamespace(
        contractId="001",
        crossing_type=crossing_type,
        startDate="2020-06-01",
        completionDate="2021-06-01",
    )
    result = imagery.assess(
        object(), row, shapes, date.today(), "mean", imagery.DEFAULT_THRESHOLDS, 0.25
    )
    assert result["crossing_class"] == "insufficient_data"
    assert result["approach_a_class"] == result["approach_b_class"] == "construction_detected"


def test_water_requires_ndwi_drop_but_road_crossings_do_not():
    before = {"ndbi": 0.0, "ndvi": 0.6, "bsi": 0.0, "ndwi": 0.5, "clear_fraction": 1}
    after = {**before, "ndbi": 0.3}
    for kind, expected in [("water", "partial_construction"), ("flyover", "construction_detected")]:
        assert (
            imagery.evidence(before, after, kind, imagery.DEFAULT_THRESHOLDS, 0.25)["class"]
            == expected
        )
    after["ndwi"] = 0.0
    assert (
        imagery.evidence(before, after, "water", imagery.DEFAULT_THRESHOLDS, 0.25)["class"]
        == "construction_detected"
    )
    assert (
        imagery.evidence({}, after, "water", imagery.DEFAULT_THRESHOLDS, 0.25)["reason"]
        == "no_imagery"
    )
    after["ndwi"] = float("nan")
    assert (
        imagery.evidence(before, after, "water", imagery.DEFAULT_THRESHOLDS, 0.25)["class"]
        == "insufficient_data"
    )


def test_unavailable_date_windows_abstain_before_imagery_access(monkeypatch):
    monkeypatch.setattr(imagery, "measure", lambda *args: pytest.fail("Unexpected imagery access"))
    row = SimpleNamespace(
        contractId="001", crossing_type="water", startDate="invalid", completionDate="2026-12-01"
    )
    shapes = dict(zip(geometry.ROLES, feature("001")["geometry"]["geometries"], strict=True))
    result = imagery.assess(
        object(), row, shapes, date.today(), "mean", imagery.DEFAULT_THRESHOLDS, 0.25
    )
    assert all(result[role + "_class"] == "insufficient_data" for role in geometry.ROLES)


@pytest.mark.parametrize("change", ["threshold", "as_of", "source"])
def test_invalid_run_inputs_fail_before_service_access(files, monkeypatch, change):
    import calibrate_classifier

    monkeypatch.setattr(
        calibrate_classifier, "init_gee", lambda: pytest.fail("Unexpected EE access")
    )
    options = {}
    if change == "threshold":
        options["thresholds"] = {**imagery.DEFAULT_THRESHOLDS, "ndwi": float("nan")}
    elif change == "as_of":
        options["as_of"] = date(9999, 1, 1)
    else:
        files.parquet.write_text("changed source")
    options.setdefault("as_of", date.today())
    with pytest.raises(ValueError):
        exp.run(files.parquet, files.review, files.manifest, files.geometry, files.out, **options)


def test_preparation_is_deterministic_and_includes_mixed_contracts(tmp_path):
    parquet = tmp_path / "source.parquet"
    source = pd.DataFrame(
        {
            "contractId": [f"{i:03d}" for i in range(12)],
            "description": ["Construction of new bridge"] * 6 + ["Construction of new flyover"] * 6,
            "componentCategories": ["Bridges, Roads"] * 12,
            "status": ["Completed"] * 12,
            "latitude": [14.0] * 12,
            "longitude": [121.0] * 12,
            "location": [{"region": "A"}] * 6 + [{"region": "B"}] * 6,
            "infraYear": [2020] * 12,
            "startDate": ["2020-06-01"] * 12,
            "completionDate": ["2021-06-01"] * 12,
        }
    )
    source.to_parquet(parquet)
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    df = exp.prepare(parquet, first, 10, 42)
    source.sample(frac=1, random_state=7).to_parquet(parquet)
    exp.prepare(parquet, second, 10, 42)
    assert first.read_bytes() == second.read_bytes()
    assert set(df["region"]) == {"A", "B"} and df["split"].eq("evaluation").sum() == 3
    assert df["review_status"].eq("pending").all() and df["label"].eq("").all()
    assert df["channel_width_m"].eq("").all() and df["crossing_type"].eq("").all()
    with pytest.raises(ValueError, match="unused"):
        exp.prepare(parquet, first, 10, 42)
    with pytest.raises(ValueError, match="Not enough"):
        exp.prepare(parquet, tmp_path / "too_many.csv", 100, 42)


def test_split_stratifies_hints_and_regions_with_independent_ordering():
    df = pd.DataFrame(
        {
            "contractId": [f"{i:03d}" for i in range(100)],
            "crossing_type_hint": ["flyover"] * 12 + ["interchange"] * 13 + ["unverified"] * 75,
            "region": ["A", "B", "C", "D", "E"] * 20,
        }
    )
    split = exp.split_sample(df, 30, 42)
    assert split.eq("evaluation").sum() == 30
    assert split.eq("tuning").sum() == 70
    assert df.loc[split.eq("evaluation")].groupby("crossing_type_hint").size().to_dict() == {
        "flyover": 4,
        "interchange": 4,
        "unverified": 22,
    }
    assert set(df.loc[split.eq("evaluation"), "region"]) == set(df["region"])
    differs_from_selection_order = False
    for _, rows in df.groupby(["crossing_type_hint", "region"]):
        selected = set(rows.index[split.loc[rows.index].eq("evaluation")])
        independent = rows["contractId"].map(
            lambda pid: hashlib.sha256(f"42:split:{pid}".encode()).hexdigest()
        )
        selection = rows["contractId"].map(
            lambda pid: hashlib.sha256(f"42:{pid}".encode()).hexdigest()
        )
        assert selected == set(independent.sort_values().head(len(selected)).index)
        differs_from_selection_order |= selected != set(
            selection.sort_values().head(len(selected)).index
        )
    assert differs_from_selection_order
    shuffled = df.sample(frac=1, random_state=7)
    pd.testing.assert_series_equal(split, exp.split_sample(shuffled, 30, 42).sort_index())


@pytest.mark.parametrize("held_out", [1, 3, 7])
def test_split_handles_rare_hints_and_small_budgets(held_out):
    df = pd.DataFrame(
        {
            "contractId": [str(i) for i in range(8)],
            "crossing_type_hint": ["flyover", "interchange"] + ["unverified"] * 6,
            "region": ["A"] * 8,
        }
    )
    split = exp.split_sample(df, held_out, 42)
    evaluation = df.loc[split.eq("evaluation")]
    assert len(evaluation) == held_out
    if held_out >= 3:
        assert set(evaluation["crossing_type_hint"]) == set(df["crossing_type_hint"])


def test_committed_sample_split_and_artifacts_are_consistent():
    sample = Path(__file__).resolve().parent.parent / "data/experiments/bridges/sample.csv"
    df = exp.read_csv(sample)
    manifest = json.loads(sample.with_suffix(".manifest.json").read_text())
    template = json.loads(sample.with_suffix(".geometry.geojson").read_text())
    assert len(df) == manifest["count"] == 100
    assert manifest["review_sheet_sha256"] == exp.digest(sample)
    assert manifest["projects"] == df[["contractId", "split"]].to_dict("records")
    assert [f["properties"]["contractId"] for f in template["features"]] == list(df["contractId"])
    assert all(f["geometry"] is None for f in template["features"])
    assert df["review_status"].eq("pending").all()
    assert df[["label", "crossing_type", "channel_width_m"]].eq("").all().all()
    assert df["split"].value_counts().to_dict() == {"tuning": 70, "evaluation": 30}
    for split in ["evaluation", "tuning"]:
        assert set(df.loc[df["split"].eq(split), "crossing_type_hint"]) == {
            "flyover",
            "interchange",
            "unverified",
        }
    pd.testing.assert_series_equal(df["split"], exp.split_sample(df, 30, manifest["seed"]))
