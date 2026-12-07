"""Exercise the public CLI with explicitly synthetic imagery, never measured results."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd

from tests.test_bridge_experiment import feature

ROOT = Path(__file__).resolve().parents[1]


def test_bridge_cli_prepare_review_run_evaluate(tmp_path):
    transcript = ["OFFLINE DEMONSTRATION: synthetic contracts, labels, geometry and imagery."]

    def cli(*args, shim=None, success=True):
        command = [sys.executable]
        command += ["-c", shim] if shim else ["scripts/bridge_experiment.py"]
        command += list(map(str, args))
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        transcript.append("$ python scripts/bridge_experiment.py " + " ".join(map(str, args)))
        transcript.append(result.stdout + result.stderr)
        assert (result.returncode == 0) == success, result.stdout + result.stderr
        return result

    source = tmp_path / "source.parquet"
    pd.DataFrame(
        {
            "contractId": [f"{i:03d}" for i in range(12)],
            "description": [
                "Construction of new " + kind for kind in ["bridge", "flyover", "interchange"] * 4
            ],
            "componentCategories": ["Bridges, Roads"] * 12,
            "status": ["Completed"] * 12,
            "latitude": [14.0] * 12,
            "longitude": [121.0] * 12,
            "location": [{"region": region} for region in ["A", "B"] * 6],
            "infraYear": [2020] * 12,
            "startDate": ["2020-06-01"] * 12,
            "completionDate": ["2021-06-01"] * 12,
        }
    ).to_parquet(source)
    sample = tmp_path / "sample.csv"
    cli("prepare", "--parquet", source, "--sample", 12, "--seed", 42, "--out", sample)
    manifest = sample.with_suffix(".manifest.json")
    geometry = sample.with_suffix(".geometry.geojson")
    df = pd.read_csv(sample, dtype={"contractId": str}, keep_default_na=False)
    assert df.split.value_counts().to_dict() == {"tuning": 8, "evaluation": 4}
    assert set(df.loc[df.split.eq("evaluation"), "crossing_type_hint"]) == {
        "unverified",
        "flyover",
        "interchange",
    }
    transcript.append(
        "Prepared frozen split:\n" + pd.crosstab(df.crossing_type_hint, df.split).to_string()
    )
    cli("prepare", "--parquet", source, "--sample", 12, "--out", sample, success=False)

    # Stand in for independent human review; retain frozen IDs and splits.
    df["review_status"] = "approved"
    df["label"] = "built"
    df["crossing_type"] = df.crossing_type_hint.replace({"unverified": "water"})
    df["channel_width_m"] = [
        (20 if i % 2 else 45) if kind == "water" else "" for i, kind in enumerate(df.crossing_type)
    ]
    for column in ["before_source", "after_source", "reviewer", "channel_width_source"]:
        df[column] = "SYNTHETIC offline fixture; no independent measurement"
    df.loc[df.index[-1], ["review_status", "label", "notes"]] = [
        "rejected",
        "",
        "Synthetic exclusion example",
    ]
    review = tmp_path / "reviewed.csv"
    df.to_csv(review, index=False)
    approved = df.loc[df.review_status.eq("approved")]
    geometry.write_text(
        json.dumps(
            {"type": "FeatureCollection", "features": [feature(pid) for pid in approved.contractId]}
        )
    )
    before = {"ndbi": 0.0, "ndvi": 0.6, "bsi": 0.0, "ndwi": 0.5, "clear_fraction": 1}
    changed = {"ndbi": 0.4, "ndvi": 0.0, "bsi": 0.4, "ndwi": 0.0, "clear_fraction": 1}
    measurements = []
    expected = {}
    for i, row in enumerate(approved.itertuples()):
        crossing_before = {**before, "clear_fraction": 0.01} if i % 3 == 2 else before
        crossing_after = before if i % 3 == 1 else changed
        measurements.extend([crossing_before, crossing_after, before, changed, before, changed])
        expected[row.contractId] = ["construction_detected", "no_change", "insufficient_data"][
            i % 3
        ]
    measurement_file = tmp_path / "synthetic-measurements.json"
    measurement_file.write_text(json.dumps(measurements))
    # Substitute only service initialization and measured pixels. Actual date-window,
    # geometry, classification, persistence, checksums and evaluation code runs.
    shim = (
        "import sys,runpy,json;sys.path.insert(0,'scripts');"
        "import calibrate_classifier,bridge_imagery;"
        "calibrate_classifier.init_gee=lambda: object();"
        f"values=iter(json.load(open({str(measurement_file)!r})));"
        "bridge_imagery.measure=lambda *args: next(values);"
        "runpy.run_path('scripts/bridge_experiment.py',run_name='__main__')"
    )
    predictions = tmp_path / "predictions.csv"
    cli(
        "run",
        "--parquet",
        source,
        "--review",
        review,
        "--manifest",
        manifest,
        "--geometry",
        geometry,
        "--as-of",
        "2026-12-07",
        "--out",
        predictions,
        shim=shim,
    )
    pred = pd.read_csv(predictions, dtype={"contractId": str})
    assert pred.set_index("contractId").crossing_class.to_dict() == expected
    assert pred.approach_a_class.eq("construction_detected").all()
    assert pred.before_start.eq("2019-06-02").all()
    assert pred.after_start.eq("2021-06-02").all()
    transcript.append(
        "Persisted component predictions:\n"
        + pred[["contractId", "crossing_class", "approach_a_class", "approach_b_class"]].to_string(
            index=False
        )
    )
    evaluation = tmp_path / "evaluation.json"
    evaluate_args = [
        "evaluate",
        "--review",
        review,
        "--manifest",
        manifest,
        "--geometry",
        geometry,
        "--predictions",
        predictions,
        "--run",
        predictions.with_suffix(".run.json"),
    ]
    cli(*evaluate_args, "--out", evaluation)
    report = json.loads(evaluation.read_text())
    heldout = approved.loc[approved.split.eq("evaluation")]
    assert report["overall"]["count"] == len(heldout)
    assert report["overall"]["detection_on_built"]["numerator"] == sum(
        expected[pid] == "construction_detected" for pid in heldout.contractId
    )
    assert report["publication_ready"] is False
    assert report["water_width_hypothesis"]["gate_applied"] is False
    assert report["rejected_count"] == 1
    transcript.append("Held-out evaluation report:\n" + evaluation.read_text())
    # Editing a prediction after certification must fail at the public CLI.
    original = predictions.read_bytes()
    predictions.write_bytes(original + b"\n")
    result = cli(*evaluate_args, "--out", tmp_path / "tampered.json", success=False)
    assert "Experiment artifact changed: predictions_sha256" in result.stderr
    assert not (tmp_path / "tampered.json").exists()
    predictions.write_bytes(original)
    evidence = os.environ.get("BRIDGE_TEST_EVIDENCE_DIR")
    if evidence:
        destination = Path(evidence)
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "offline-cli-transcript.txt").write_text("\n\n".join(transcript))
        for path in [
            sample,
            manifest,
            review,
            geometry,
            predictions,
            predictions.with_suffix(".run.json"),
            evaluation,
        ]:
            shutil.copyfile(path, destination / path.name)
