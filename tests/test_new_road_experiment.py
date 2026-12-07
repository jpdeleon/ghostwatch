"""Offline experiment contracts: reproducibility, independent labels and held-out metrics."""

import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import new_road_experiment as exp  # noqa: E402
import road_imagery as imagery  # noqa: E402


def fixture_files(tmp_path):
    review = tmp_path / "review.csv"
    manifest = tmp_path / "sample.manifest.json"
    predictions = tmp_path / "predictions.csv"
    run = tmp_path / "predictions.run.json"
    df = pd.DataFrame(
        {
            "contractId": ["001", "002", "003", "004", "005"],
            "split": ["evaluation"] * 4 + ["tuning"],
            "label": ["built", "built", "not_visible", "cannot_tell", "built"],
            "review_status": ["approved"] * 5,
            "before_source": ["independent-before-date"] * 5,
            "after_source": ["independent-after-date"] * 5,
            "reviewer": ["reviewer"] * 5,
            "region": ["A", "A", "B", "B", "B"],
            "notes": [""] * 5,
        }
    )
    df.to_csv(review, index=False)
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "new_roads",
                "projects": df[["contractId", "split"]].to_dict("records"),
            }
        )
    )
    pd.DataFrame(
        {
            "contractId": df["contractId"],
            "change_class": [
                "construction_detected",
                "no_change",
                "no_change",
                "insufficient_data",
                "construction_detected",
            ],
        }
    ).to_csv(predictions, index=False)
    record = {
        key: exp.digest(path)
        for key, path in [
            ("review_sha256", review),
            ("manifest_sha256", manifest),
            ("predictions_sha256", predictions),
        ]
    }
    record.update(schema_version=1, kind="new_roads")
    run.write_text(json.dumps(record))
    return review, manifest, predictions, run


def test_metrics_use_only_heldout_known_labels_and_do_not_approve_publication(tmp_path):
    report = exp.evaluate(*fixture_files(tmp_path))
    assert report["evaluation_count"] == 4
    assert report["cannot_tell"] == 1
    assert report["detection_on_built"]["rate"] == 0.5
    assert report["detection_on_built"]["denominator"] == 2
    assert report["no_change_on_built"]["numerator"] == 1
    assert report["no_change_on_not_visible"]["rate"] == 1
    assert report["publication_ready"] is False
    assert exp.rate(0, 0)["rate"] is None
    low, high = exp.rate(1, 2)["wilson95"]
    assert 0 < low < 0.5 < high < 1


@pytest.mark.parametrize(
    "change", ["split", "missing", "pending", "source", "whitespace", "reviewer", "columns"]
)
def test_review_rejects_changed_splits_missing_ids_and_incomplete_labels(tmp_path, change):
    review, manifest, _, _ = fixture_files(tmp_path)
    df = exp.read_csv(review)
    if change == "split":
        df.loc[0, "split"] = "tuning"
    elif change == "missing":
        df = df.iloc[1:]
    elif change == "pending":
        df.loc[0, "review_status"] = "pending"
    elif change == "source":
        df.loc[0, "before_source"] = ""
    elif change == "whitespace":
        df.loc[0, "after_source"] = "  \t "
    elif change == "reviewer":
        df.loc[0, "reviewer"] = "  "
    else:
        df = df.drop(columns="reviewer")
    df.to_csv(review, index=False)
    with pytest.raises(ValueError):
        exp.reviewed(review, manifest)


def test_evaluation_rejects_modified_predictions(tmp_path):
    files = fixture_files(tmp_path)
    files[2].write_text(files[2].read_text().replace("no_change", "construction_detected"))
    with pytest.raises(ValueError, match="artifact changed"):
        exp.evaluate(*files)


def test_rejected_rows_require_reasons_and_remain_in_report_counts(tmp_path):
    review, manifest, predictions, run = fixture_files(tmp_path)
    df = exp.read_csv(review)
    df.loc[0, "review_status"] = "rejected"
    df.loc[0, "notes"] = "   "
    df.to_csv(review, index=False)
    with pytest.raises(ValueError, match="exclusion reason"):
        exp.reviewed(review, manifest)
    df.loc[0, "notes"] = "Existing alignment, not a new road"
    df.to_csv(review, index=False)
    pred = exp.read_csv(predictions).iloc[1:]
    pred.to_csv(predictions, index=False)
    record = json.loads(run.read_text())
    record.update(review_sha256=exp.digest(review), predictions_sha256=exp.digest(predictions))
    run.write_text(json.dumps(record))
    report = exp.evaluate(review, manifest, predictions, run)
    assert report["sample_count"] == 5
    assert report["rejected_count"] == 1
    assert report["review_counts_by_split"] == {
        "evaluation": {"approved": 3, "rejected": 1},
        "tuning": {"approved": 1, "rejected": 0},
    }
    assert {"region": "A", "split": "evaluation", "review_status": "rejected", "count": 1} in (
        report["regional_counts"]
    )
    assert report["evaluation_label_counts"] == {"built": 1, "not_visible": 1, "cannot_tell": 1}
    assert report["detection_on_built"]["denominator"] == 1
    assert report["evaluation_class_counts"]["construction_detected"] == 0
    assert sum(report["evaluation_class_counts"].values()) == 3


def test_preparation_is_deterministic_balanced_and_does_not_overwrite(tmp_path, monkeypatch):
    parquet = tmp_path / "source.parquet"
    parquet.write_text("fixture source checksum")
    source = pd.DataFrame(
        {
            "contractId": [f"{i:03d}" for i in range(20)],
            "description": ["Construction of bypass road"] * 20,
            "latitude": [14] * 20,
            "longitude": [121] * 20,
            "infraYear": [2020] * 20,
            "startDate": ["2020-01-01"] * 20,
            "completionDate": ["2021-01-01"] * 20,
            "location": [{"region": "A"}] * 18 + [{"region": "B"}] * 2,
        }
    )
    monkeypatch.setattr(exp, "candidates", lambda _: source.copy())
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    a = exp.prepare(parquet, first, 10, 42)
    b = exp.prepare(parquet, second, 10, 42)
    assert first.read_bytes() == second.read_bytes()
    assert a["contractId"].tolist() == b["contractId"].tolist()
    assert len(a) == 10 and set(a["region"]) == {"A", "B"}
    assert int(a["split"].eq("evaluation").sum()) == 3
    assert a["review_status"].eq("pending").all() and a["label"].eq("").all()
    with pytest.raises(ValueError, match="overwrite"):
        exp.prepare(parquet, first, 10, 42)


def test_date_windows_never_overlap_construction_or_use_future_imagery():
    before, after = imagery.windows("2020-06-01", "2021-06-01", date(2026, 12, 7))
    assert before[1] == date(2020, 6, 1)
    assert after[0] == date(2021, 6, 2)
    assert (before[1] - before[0]).days == (after[1] - after[0]).days == 365
    assert imagery.windows("2016-01-01", "2017-01-01", date(2026, 12, 7)) is None
    assert imagery.windows("2026-01-01", "2026-06-01", date(2026, 12, 7)) is None
    assert imagery.windows("2021-06-01", "2020-06-01", date(2026, 12, 7)) is None
    assert imagery.windows(None, None, date(2026, 12, 7)) is None
    assert imagery.windows("0001-01-01", "2020-01-01", date(2026, 12, 7)) is None
    assert imagery.windows("2020-01-01", "9999-12-31", date(2026, 12, 7)) is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"valid_pixels": 1},
        {"valid_pixels": float("nan")},
        {"ndbi": float("nan")},
        {"ndvi": float("inf")},
        {"bsi": None},
    ],
)
def test_poor_clear_coverage_abstains_instead_of_reporting_no_change(monkeypatch, overrides):
    row = SimpleNamespace(
        contractId="001",
        startDate="2020-06-01",
        completionDate="2021-06-01",
        longitude=121,
        latitude=14,
    )
    ee = SimpleNamespace(
        Geometry=SimpleNamespace(Point=lambda _: SimpleNamespace(buffer=lambda _: "geometry"))
    )
    monkeypatch.setattr(
        imagery,
        "measure",
        lambda *args: {
            "ndbi": 0.1,
            "ndvi": 0.1,
            "bsi": 0.1,
            "valid_pixels": 2000,
            **overrides,
        },
    )
    result = imagery.assess(ee, row, date(2026, 12, 7), 500, "mean")
    assert result["change_class"] == "insufficient_data"
    assert result["reason"] == "insufficient_clear_pixel_coverage"


def test_completed_runner_records_provenance_and_complete_ids(tmp_path, monkeypatch):
    import calibrate_classifier

    review, manifest, _, _ = fixture_files(tmp_path)
    parquet = tmp_path / "source.parquet"
    parquet.write_text("fixture parquet")
    frozen = json.loads(manifest.read_text())
    frozen["parquet_sha256"] = exp.digest(parquet)
    manifest.write_text(json.dumps(frozen))
    source = pd.DataFrame({"contractId": ["001", "002", "003", "004", "005"]})
    monkeypatch.setattr(exp, "candidates", lambda _: source.copy())
    monkeypatch.setattr(calibrate_classifier, "init_gee", lambda: object())
    monkeypatch.setattr(
        imagery,
        "assess",
        lambda ee, row, *args: {
            "contractId": row.contractId,
            "change_class": "insufficient_data",
        },
    )
    out = tmp_path / "run.csv"
    exp.run(parquet, review, manifest, out, 500, "mean", date(2026, 12, 7))
    record = json.loads(out.with_suffix(".run.json").read_text())
    assert record["predictions_sha256"] == exp.digest(out)
    assert record["scale_m"] == 20 and record["window_days"] == 365
    assert record["collection"] == imagery.COLLECTION
    assert record["completed_at_utc"].endswith("+00:00")
    for name, filename in [
        ("calibration", "calibrate_classifier.py"),
        ("candidate_selection", "category_candidates.py"),
    ]:
        assert record["code_sha256"][name] == exp.digest(Path(exp.__file__).with_name(filename))
    assert len(exp.read_csv(out)) == 5
    assert (
        exp.evaluate(review, manifest, out, out.with_suffix(".run.json"))["inconclusive_on_known"][
            "rate"
        ]
        == 1
    )


def test_clear_before_after_signal_is_classified_in_the_right_direction(monkeypatch):
    row = SimpleNamespace(
        contractId="001",
        startDate="2020-06-01",
        completionDate="2021-06-01",
        longitude=121,
        latitude=14,
    )
    ee = SimpleNamespace(
        Geometry=SimpleNamespace(Point=lambda _: SimpleNamespace(buffer=lambda _: "geometry"))
    )
    values = iter(
        [
            {"ndbi": 0.0, "ndvi": 0.6, "bsi": -0.1, "valid_pixels": 2000},
            {"ndbi": 0.3, "ndvi": 0.0, "bsi": 0.2, "valid_pixels": 2000},
        ]
    )
    monkeypatch.setattr(imagery, "measure", lambda *args: next(values))
    result = imagery.assess(
        ee, row, date(2026, 12, 7), 500, "mean", {"ndbi": 0.1, "ndvi": 0.1, "bsi": 0.1}
    )
    assert result["change_class"] == "construction_detected"
    assert result["ndbi_d"] == 0.3 and result["ndvi_d"] == -0.6
    assert result["before_end_exclusive"] == "2020-06-01"
    assert result["after_start"] == "2021-06-02"


def test_empty_collection_reports_no_imagery(monkeypatch):
    row = SimpleNamespace(
        contractId="001",
        startDate="2020-06-01",
        completionDate="2021-06-01",
        longitude=121,
        latitude=14,
    )
    ee = SimpleNamespace(
        Geometry=SimpleNamespace(Point=lambda _: SimpleNamespace(buffer=lambda _: "geometry"))
    )
    monkeypatch.setattr(imagery, "measure", lambda *args: {})
    result = imagery.assess(ee, row, date(2026, 12, 7), 500, "mean")
    assert (result["change_class"], result["reason"]) == ("insufficient_data", "no_imagery")


def test_failed_run_keeps_partial_results_without_run_manifest(tmp_path, monkeypatch):
    import calibrate_classifier

    review, manifest, _, _ = fixture_files(tmp_path)
    parquet = tmp_path / "source.parquet"
    parquet.write_text("fixture parquet")
    frozen = json.loads(manifest.read_text())
    frozen["parquet_sha256"] = exp.digest(parquet)
    manifest.write_text(json.dumps(frozen))
    source = pd.DataFrame({"contractId": ["001", "002", "003", "004", "005"]})
    monkeypatch.setattr(exp, "candidates", lambda _: source.copy())
    monkeypatch.setattr(calibrate_classifier, "init_gee", lambda: object())

    def flaky(ee, row, *args):
        if row.contractId == "003":
            raise RuntimeError("Earth Engine unavailable")
        return {"contractId": row.contractId, "change_class": "no_change"}

    monkeypatch.setattr(imagery, "assess", flaky)
    out = tmp_path / "run.csv"
    with pytest.raises(RuntimeError):
        exp.run(parquet, review, manifest, out, 500, "mean", date(2026, 12, 7))
    assert exp.read_csv(out.with_suffix(".partial.csv"))["contractId"].tolist() == ["001", "002"]
    assert not out.exists() and not out.with_suffix(".run.json").exists()


@pytest.mark.parametrize("threshold", [0, -0.1, float("nan"), float("inf")])
def test_invalid_thresholds_fail_before_earth_engine_access(tmp_path, monkeypatch, threshold):
    import calibrate_classifier

    from ghostwatch.config import get_settings

    review, manifest, _, _ = fixture_files(tmp_path)
    parquet = tmp_path / "source.parquet"
    parquet.write_text("fixture parquet")
    frozen = json.loads(manifest.read_text())
    frozen["parquet_sha256"] = exp.digest(parquet)
    manifest.write_text(json.dumps(frozen))
    source = pd.DataFrame({"contractId": ["001", "002", "003", "004", "005"]})
    monkeypatch.setattr(exp, "candidates", lambda _: source.copy())
    monkeypatch.setattr(get_settings(), "ndbi_change_threshold", threshold)

    def unexpected_access():
        pytest.fail("Invalid thresholds must be rejected before Earth Engine initialization")

    monkeypatch.setattr(calibrate_classifier, "init_gee", unexpected_access)
    with pytest.raises(ValueError, match="finite and positive"):
        exp.run(parquet, review, manifest, tmp_path / "run.csv", 500, "mean", date(2026, 12, 7))
