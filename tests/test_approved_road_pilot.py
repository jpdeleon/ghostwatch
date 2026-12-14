"""Pilot approvals remain pinned to reviewed pixels and frozen sample IDs."""

import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import approved_road_pilot as pilot  # noqa: E402


@pytest.fixture
def accepted(tmp_path, monkeypatch):
    monkeypatch.setattr(pilot, "ROOT", tmp_path)
    sample = tmp_path / "data/experiments/new_roads/sample.csv"
    sample.parent.mkdir(parents=True)
    sample.write_text("synthetic frozen sample")
    manifest = sample.with_suffix(".manifest.json")
    manifest.write_text("synthetic frozen manifest")
    image = tmp_path / "imagery.png"
    image.write_bytes(b"checksum fixture; not a real imagery observation")
    sha = pilot.digest(image)
    row = {
        "category": "new_roads",
        "contractId": "synthetic",
        "split": "evaluation",
        "latitude": 14.0,
        "longitude": 121.0,
        "startDate": "2020-06-01",
        "completionDate": "2021-06-01",
    }
    pair = {
        "within_windows": True,
        "before": {"image": image.name, "image_sha256": sha},
        "after": {"image": image.name, "image_sha256": sha},
    }
    packet = {
        "frozen_samples": {
            "new_roads": {
                "sample_sha256": pilot.digest(sample),
                "manifest_sha256": pilot.digest(manifest),
            }
        },
        "projects": [{**row, "sample": deepcopy(row), "imagery": pair}],
    }
    decision = {
        "kind": "recorded_user_review_decision",
        "reviewer_name": "test reviewer",
        "projects": [
            {
                **row,
                "images_sha": sha + "|" + sha,
                "eligibility_status": "approved",
                "label": "cannot_tell",
            }
        ],
    }
    return decision, packet, [row], tmp_path


def test_acceptance_preserves_frozen_split_and_unknown_label(accepted):
    rows = pilot.accepted_roads(*accepted)
    assert rows[0]["label"] == "cannot_tell" and rows[0]["split"] == "evaluation"


@pytest.mark.parametrize("change", ["missing_name", "unfrozen", "duplicate", "changed_pixels"])
def test_pilot_rejects_incomplete_or_stale_approvals(accepted, change):
    decision, packet, rows, root = deepcopy(accepted)
    if change == "missing_name":
        decision["reviewer_name"] = ""
    elif change == "unfrozen":
        decision["projects"][0]["contractId"] = "other"
    elif change == "duplicate":
        decision["projects"].append(decision["projects"][0])
    else:
        (root / "imagery.png").write_bytes(b"pixels changed after approval")
    with pytest.raises(ValueError):
        pilot.accepted_roads(decision, packet, rows, root)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("latitude", 15.0),
        ("longitude", 122.0),
        ("startDate", "2019-06-01"),
        ("completionDate", "2022-06-01"),
        ("split", "calibration"),
    ],
)
def test_pilot_rejects_stale_packet_metadata_with_matching_images(accepted, field, value):
    decision, packet, rows, root = deepcopy(accepted)
    packet["projects"][0]["sample"][field] = value
    with pytest.raises(ValueError, match="Packet project differs"):
        pilot.accepted_roads(decision, packet, rows, root)


@pytest.mark.parametrize("field", ["sample_sha256", "manifest_sha256"])
@pytest.mark.parametrize("change", ["mismatch", "missing", "changed_file"])
def test_pilot_rejects_stale_frozen_hashes_with_matching_images(accepted, field, change):
    decision, packet, rows, root = deepcopy(accepted)
    hashes = packet["frozen_samples"]["new_roads"]
    if change == "mismatch":
        hashes[field] = "0" * 64
    elif change == "missing":
        del hashes[field]
    else:
        filename = "sample.csv" if field == "sample_sha256" else "sample.manifest.json"
        (root / "data/experiments/new_roads" / filename).write_text("changed frozen input")
    with pytest.raises(ValueError, match="Packet frozen sample or manifest checksum differs"):
        pilot.accepted_roads(decision, packet, rows, root)


@pytest.mark.parametrize("change", ["missing_sample", "missing_project", "duplicate", "split"])
def test_pilot_rejects_ambiguous_packet_projects(accepted, change):
    decision, packet, rows, root = deepcopy(accepted)
    project = packet["projects"][0]
    if change == "missing_sample":
        del project["sample"]
    elif change == "missing_project":
        packet["projects"] = []
    elif change == "duplicate":
        packet["projects"].append(deepcopy(project))
    else:
        project["split"] = "calibration"
    with pytest.raises(ValueError):
        pilot.accepted_roads(decision, packet, rows, root)
